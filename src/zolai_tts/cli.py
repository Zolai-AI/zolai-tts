"""Unified CLI for Zolai-TTS management and tools.

This CLI orchestrates existing modules; it does not duplicate synthesis logic.
It must not persist secrets, and it stores runtime state outside the git repo.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import platform
import shutil
import subprocess
import sys
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from zolai_tts import __version__, runtime

GEMINI_KEY_NAMES = ("ZOLAI_TTS_GEMINI_API_KEY", "GEMINI_API_KEY")
OPENROUTER_KEY_NAMES = ("ZOLAI_TTS_OPENROUTER_API_KEY", "OPENROUTER_API_KEY")


def _print(text: str = "", *, err: bool = False) -> None:
    stream = sys.stderr if err else sys.stdout
    print(text, file=stream)


def _mask_present(name: str) -> str:
    value = os.getenv(name)
    if not value:
        return f"{name}: missing"
    # Never reveal value; show only minimal non-sensitive metadata.
    return f"{name}: present ({len(value)} chars)"


def _run_module(module: str, args: list[str]) -> int:
    cmd = [sys.executable, "-m", module, *args]
    return subprocess.call(cmd)


# (intentionally no helper for external tool version reporting; doctor uses shutil.which)


def _doctor_report() -> dict[str, Any]:
    report: dict[str, Any] = {
        "version": __version__,
        "python": sys.version.split()[0],
        "platform": platform.platform(),
        "cwd": os.getcwd(),
        "state_dir": str(runtime.state_dir()),
        "env_keys": {
            **{name: bool(os.getenv(name)) for name in GEMINI_KEY_NAMES},
            **{name: bool(os.getenv(name)) for name in OPENROUTER_KEY_NAMES},
        },
        "tools": {
            "uv": shutil.which("uv") is not None,
            "ruff": shutil.which("ruff") is not None,
            "mypy": shutil.which("mypy") is not None,
            "pytest": shutil.which("pytest") is not None,
            "git": shutil.which("git") is not None,
            "xdg-open": shutil.which("xdg-open") is not None,
            "bun": shutil.which("bun") is not None,
            "node": shutil.which("node") is not None,
        },
        "web": {
            "dir": str(runtime.web_dir()),
            "package_json": (runtime.web_dir() / "package.json").is_file(),
            "node_modules": (runtime.web_dir() / "node_modules").is_dir(),
            "dist": runtime.web_dist_index().is_file(),
        },
        "services": {
            "api": runtime.ui_status(),
            "web": runtime.web_status(),
        },
        "modules": {},
        "gpu": {"torch_installed": False, "cuda_available": False, "device_count": 0},
    }

    for mod in (
        "fastapi",
        "uvicorn",
        "google.genai",
        "piper",
        "openai",
        "litellm",
        "pydantic_ai",
        "torch",
        "transformers",
    ):
        try:
            __import__(mod)
            report["modules"][mod] = True
        except Exception:
            report["modules"][mod] = False

    try:
        import torch

        report["gpu"]["torch_installed"] = True
        cuda = bool(torch.cuda.is_available())
        report["gpu"]["cuda_available"] = cuda
        report["gpu"]["device_count"] = int(torch.cuda.device_count()) if cuda else 0
    except Exception:
        pass

    if shutil.which("git"):
        try:
            proc = subprocess.run(
                ["git", "status", "--porcelain"],
                check=False,
                capture_output=True,
                text=True,
                timeout=10,
            )
            if proc.returncode == 0:
                dirty = [line for line in proc.stdout.splitlines() if line.strip()]
                report["git"] = {"dirty": bool(dirty), "changes": len(dirty)}
        except (OSError, subprocess.SubprocessError):
            report["git"] = {"dirty": None, "changes": None}

    # Piper requires a dedicated Python 3.12 venv (piper-tts is not
    # compatible with Python >= 3.13).
    piper_py = runtime.piper_python()
    piper_ver = runtime.piper_python_version(piper_py)
    piper_tts_ok = False
    if piper_py:
        try:
            proc = subprocess.run(
                [str(piper_py), "-c", "import piper; print(getattr(piper, '__version__', 'ok'))"],
                capture_output=True,
                text=True,
                check=False,
                timeout=15,
            )
            piper_tts_ok = proc.returncode == 0
        except Exception:
            piper_tts_ok = False
    report["piper"] = {
        "system_python312": shutil.which("python3.12"),
        "venv_dir": str(runtime.piper_venv_dir()),
        "venv_python": str(piper_py) if piper_py else None,
        "venv_python_version": piper_ver,
        "piper_tts_installed": piper_tts_ok,
        "current_python_supported": sys.version_info[:2] < (3, 13),
        "ready": bool(piper_py and piper_tts_ok),
    }

    # MMS needs torch + transformers. They live in their own venv (.venv-mms312)
    # so the ~1 GB stack never lands in the studio venv; setup mms builds it.
    mms_py = runtime.mms_python()
    mms_torch = runtime.mms_torch_version(mms_py) if mms_py else None
    in_process = False
    try:
        import torch  # noqa: F401
        import transformers  # noqa: F401

        in_process = True
    except Exception:  # noqa: BLE001 - availability probe
        in_process = False
    mms_ok = in_process or runtime.mms_packages_installed(mms_py)
    report["mms"] = {
        "venv_dir": str(runtime.mms_venv_dir()),
        "venv_python": str(mms_py) if mms_py else None,
        "venv_python_version": runtime.mms_python_version(mms_py),
        "torch_version": mms_torch,
        "in_current_python": in_process,
        "ready": bool(mms_ok),
    }
    return report


def _open_repository() -> Any | None:
    """Open the studio database, reporting failure without a driver traceback.

    A connection error is re-raised by the driver with the connection details in
    its own message. ``Database`` masks the URL it prints, but the chained cause
    still reaches stderr, so the CLI stops at the masked message.
    """
    from .db import Repository, get_database

    try:
        return Repository(get_database())
    except (RuntimeError, OSError) as exc:
        _print(f"database unavailable: {exc}")
        return None


def cmd_db(args: argparse.Namespace) -> int:
    """Studio data-layer maintenance. Secrets are never printed."""
    action = getattr(args, "db_action", "status")
    repo = _open_repository()
    if repo is None:
        return 1

    if action == "status":
        info = repo.db.info()
        _print(f"dialect: {info['dialect']}")
        _print(f"url:     {info['url']}")
        for name, count in sorted(repo.counts().items()):
            _print(f"  {name:15} {count}")
        return 0

    if action == "reclassify-tiers":
        result = repo.reclassify_tiers()
        _print(f"models updated: {result['models_updated']}")
        _print(f"usage rows updated: {result['usage_updated']}")
        return 0

    if action == "repair-costs":
        result = repo.repair_unpriced_costs()
        _print(f"usage rows un-set to unknown: {result['usage_events']}")
        _print(f"run rows un-set to unknown: {result['runs']}")
        _print("Paid calls with no published price are recorded as unknown, not free.")
        return 0

    if action == "storage":
        from .storage import build_storage

        for key, value in _flatten(build_storage().info()).items():
            _print(f"{key}: {value}")
        return 0

    if action == "storage-copy":
        from .paths import objects_dir
        from .storage import build_storage, copy_local_to_r2

        hub = build_storage("r2")
        root = Path(args.root) if args.root else objects_dir()
        count = copy_local_to_r2(hub, root)
        _print(f"uploaded {count} object(s) to bucket {hub.r2.bucket}")
        return 0

    if action == "migrate":
        return _migrate_legacy_store(repo, Path(args.store) if args.store else None, args.dry_run)

    _print(f"Unknown db action: {action}")
    return 2


def _flatten(info: dict[str, object]) -> dict[str, object]:
    out: dict[str, object] = {}
    for key, value in info.items():
        if isinstance(value, dict):
            for inner, inner_value in value.items():
                out[f"{key}.{inner}"] = inner_value
        else:
            out[key] = value
    return out


def _migrate_legacy_store(repo: object, root: Path | None, dry_run: bool) -> int:
    """Import the pre-database JSON sidecars (runs/, recordings/) into SQLModel."""
    import json

    from .paths import store_dir

    root = root or store_dir()
    runs = 0
    recordings = 0
    for folder, kind in (("runs", "run"), ("recordings", "recording")):
        for path in sorted((root / folder).glob("*.json")):
            try:
                payload = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError) as exc:
                _print(f"skip {path.name}: {exc}")
                continue
            if not isinstance(payload, dict) or not payload.get("id"):
                continue
            if dry_run:
                _print(f"would import {kind}: {path.name}")
            else:
                if kind == "run":
                    repo.record_run(payload)  # type: ignore[attr-defined]
                    runs += 1
                else:
                    repo.record_recording(payload)  # type: ignore[attr-defined]
                    recordings += 1
    _print(
        f"dry run: {runs or recordings or 0} file(s) would import"
        if dry_run
        else f"imported {runs} run(s), {recordings} recording(s)"
    )
    return 0


def cmd_doctor(args: argparse.Namespace) -> int:
    report = _doctor_report()
    if args.json:
        _print(json.dumps(report, indent=2, sort_keys=True))
        return 0

    _print(f"zolai-tts {report['version']}")
    _print(f"Python: {report['python']}  Platform: {report['platform']}")
    _print(f"State dir: {report['state_dir']}")
    _print("Env keys (presence only):")
    for name in (*GEMINI_KEY_NAMES, *OPENROUTER_KEY_NAMES):
        _print(f"  - {_mask_present(name)}")
    _print("Tools:")
    for name, ok in report["tools"].items():
        _print(f"  - {name}: {'yes' if ok else 'no'}")
    web = report["web"]
    _print(
        "Web frontend: "
        f"dir={web['dir']} pkg={web['package_json']} "
        f"deps={web['node_modules']} built_dist={web['dist']}"
    )
    for svc in ("api", "web"):
        status = report["services"][svc]
        if status.get("running"):
            _print(f"Service {svc}: running (pid={status['pid']} url={status['url']})")
        else:
            _print(f"Service {svc}: stopped ({status.get('reason', 'no-state')})")
    _print("Optional modules:")
    for name, ok in report["modules"].items():
        _print(f"  - {name}: {'installed' if ok else 'missing'}")
    gpu = report["gpu"]
    _print(
        "GPU: "
        f"torch={gpu['torch_installed']} "
        f"cuda_available={gpu['cuda_available']} "
        f"devices={gpu['device_count']}"
    )
    if "git" in report:
        git = report["git"]
        _print(f"Git dirty: {git['dirty']} (changes={git['changes']})")
    piper = report.get("piper", {})
    piper_status = "ready" if piper.get("ready") else "not ready"
    _print(f"Piper (local ONNX, Python 3.12): {piper_status}")
    _print(f"  system python3.12: {piper.get('system_python312') or 'missing'}")
    _print(f"  venv: {piper.get('venv_dir')}")
    _print(
        f"  venv python: {piper.get('venv_python') or 'missing'} "
        f"({piper.get('venv_python_version') or 'n/a'})"
    )
    _print(f"  piper-tts installed: {'yes' if piper.get('piper_tts_installed') else 'no'}")
    if not piper.get("ready"):
        _print("  setup: zolai-tts setup piper  (or ./menu.sh -> Setup)")
    mms = report.get("mms", {})
    _print(f"MMS (local VITS, torch): {'ready' if mms.get('ready') else 'not ready'}")
    _print(f"  venv: {mms.get('venv_dir')}")
    _print(
        f"  venv python: {mms.get('venv_python') or 'missing'} "
        f"({mms.get('venv_python_version') or 'n/a'})"
    )
    _print(f"  torch: {mms.get('torch_version') or 'not installed'}")
    _print(f"  in studio python: {'yes' if mms.get('in_current_python') else 'no'}")
    if not mms.get("ready"):
        _print("  setup: zolai-tts setup mms  (downloads ~1 GB, CPU-only torch)")
    _print("Tip: use `uv run --extra dev ...` for lint/test/typecheck commands.")
    return 0


def cmd_ui(args: argparse.Namespace) -> int:
    """Lifecycle for managed services: ``api`` (FastAPI) or ``web`` (Vite dev)."""
    service = getattr(args, "service", "api") or "api"
    action = args.ui_action
    default_port = runtime.DEFAULT_PORT if service == "api" else runtime.WEB_DEV_PORT
    if action == "start":
        if service == "api":
            res = runtime.start_ui(
                host=args.host, port=args.port or default_port, share=args.share, config=args.config
            )
        else:
            res = runtime.start_web(port=args.port or default_port)
        _print(json.dumps(res, indent=2, sort_keys=True))
        return 0 if res.get("ok") else 2
    if action == "stop":
        res = runtime.stop_ui() if service == "api" else runtime.stop_web()
        _print(json.dumps(res, indent=2, sort_keys=True))
        return 0 if res.get("ok") else 2
    if action == "restart":
        if service == "api":
            res = runtime.restart_ui(
                host=args.host, port=args.port or default_port, share=args.share, config=args.config
            )
        else:
            res = runtime.restart_service("web", port=args.port or default_port)
        _print(json.dumps(res, indent=2, sort_keys=True))
        return 0 if res.get("ok") else 2
    if action == "status":
        res = runtime.ui_status() if service == "api" else runtime.web_status()
        _print(json.dumps(res, indent=2, sort_keys=True))
        return 0
    if action == "logs":
        state = runtime.service_status(service)
        path = state.get("log_path") or str(runtime.log_path(service))
        _print(runtime.tail_log(path, lines=args.lines))
        return 0
    if action == "open":
        state = runtime.service_status(service)
        url = state.get("url")
        if not url:
            _print(f"{service} is not running. Start it with: zolai-tts {service} start", err=True)
            return 2
        _print(url)
        if args.launch:
            opener = shutil.which("xdg-open")
            if not opener:
                _print("xdg-open not found; URL printed above.", err=True)
                return 2
            subprocess.Popen([opener, url], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return 0
    _print(f"Unknown ui action: {action}", err=True)
    return 2


def cmd_web_build(args: argparse.Namespace) -> int:
    """Build the React frontend (``web/dist``), served by the API at :7860."""
    web = runtime.web_dir()
    if not web.is_dir():
        _print(f"Frontend not found at {web}", err=True)
        return 2
    runner = shutil.which("bun") or shutil.which("npm")
    if not runner:
        _print("Neither bun nor npm found on PATH — cannot build the frontend.", err=True)
        return 2
    base = Path(runner).name
    cmd = [base, "install"] if not (web / "node_modules").is_dir() else None
    if cmd:
        _print(f"==> {' '.join(cmd)} (in {web})")
        rc = subprocess.call(cmd, cwd=str(web))
        if rc != 0:
            return rc
    cmd = [base, "run", "build"]
    _print(f"==> {' '.join(cmd)} (in {web})")
    rc = subprocess.call(cmd, cwd=str(web))
    if rc != 0:
        return rc
    index = runtime.web_dist_index()
    if index.is_file():
        _print(
            f"Built. Start the API to serve it: zolai-tts ui start → "
            f"{runtime.DEFAULT_HOST}:{runtime.DEFAULT_PORT}"
        )
    else:
        _print(f"Build finished but {index} missing — check vite config.", err=True)
        return 1
    return 0


def _setup_python(args: argparse.Namespace) -> int:
    uv = shutil.which("uv")
    if not uv:
        _print("uv not found. Install uv first: https://docs.astral.sh/uv/", err=True)
        return 2
    # The studio's server deps live in the `ui` extra (FastAPI/uvicorn/sqlmodel);
    # `storage` + `postgres` are optional and auto-detected at runtime.
    cmd = [uv, "sync", "--extra", "dev", "--extra", "ui"]
    if getattr(args, "no_dev", False):
        cmd = [uv, "sync", "--extra", "ui"]
    _print(f"Running: {' '.join(cmd)}")
    proc = subprocess.run(cmd, cwd=runtime.repo_root(), check=False)
    return 0 if proc.returncode == 0 else proc.returncode


def _setup_web(args: argparse.Namespace) -> int:
    web = runtime.web_dir()
    if not web.is_dir():
        _print(f"Frontend not found at {web}", err=True)
        return 2
    runner = shutil.which("bun") or shutil.which("npm")
    if not runner:
        _print("Neither bun nor npm found. Install bun: https://bun.sh/", err=True)
        return 2
    cmd = [runner, "install"]
    _print(f"Running: {' '.join(cmd)} (cwd={web})")
    proc = subprocess.run(cmd, cwd=web, check=False)
    if proc.returncode != 0:
        return proc.returncode
    if not getattr(args, "no_build", False):
        build_cmd = [runner, "run", "build"]
        _print(f"Running: {' '.join(build_cmd)} (cwd={web})")
        proc = subprocess.run(build_cmd, cwd=web, check=False)
        return 0 if proc.returncode == 0 else proc.returncode
    return 0


def _find_python312() -> str | None:
    configured = os.getenv("ZOLAI_TTS_PIPER_BOOTSTRAP_PYTHON")
    candidates: list[str] = []
    if configured:
        candidates.append(configured)
    candidates.extend(["python3.12", "python3.12.exe"])
    # Common pyenv / system locations
    for name in ("python3.12",):
        found = shutil.which(name)
        if found and found not in candidates:
            candidates.append(found)
    for candidate in candidates:
        path = Path(candidate)
        resolved = str(path) if path.exists() and path.is_file() else shutil.which(candidate) or ""
        if not resolved:
            continue
        try:
            proc = subprocess.run(
                [resolved, "-c", "import sys; print(sys.version_info[:2] == (3, 12))"],
                capture_output=True,
                text=True,
                check=False,
                timeout=10,
            )
        except Exception:
            continue
        if proc.returncode == 0 and proc.stdout.strip() == "True":
            return resolved
    return None


def _setup_piper(args: argparse.Namespace) -> int:
    venv_dir = runtime.piper_venv_dir()
    requested_python = getattr(args, "python", None) or os.getenv(
        "ZOLAI_TTS_PIPER_BOOTSTRAP_PYTHON"
    )
    py312 = requested_python or _find_python312()
    if not py312:
        _print("Python 3.12 not found. Piper TTS (piper-tts) requires Python 3.12.", err=True)
        _print("Install Python 3.12, then rerun: zolai-tts setup piper", err=True)
        _print("Examples:", err=True)
        _print("  Ubuntu/Debian: sudo apt install python3.12 python3.12-venv", err=True)
        _print("  pyenv: pyenv install 3.12 && pyenv local 3.12", err=True)
        return 2

    if venv_dir.exists() and not getattr(args, "force", False):
        py = runtime.piper_python()
        ver = runtime.piper_python_version(py)
        _print(f"Piper venv exists: {venv_dir} (python {ver or 'unknown'})")
    else:
        if venv_dir.exists() and getattr(args, "force", False):
            _print(f"Removing existing Piper venv: {venv_dir}")
            shutil.rmtree(venv_dir)
        _print(f"Creating Piper venv with {py312}: {venv_dir}")
        proc = subprocess.run([py312, "-m", "venv", str(venv_dir)], check=False)
        if proc.returncode != 0:
            _print("Failed to create Piper venv.", err=True)
            return proc.returncode

    py = runtime.piper_python()
    if not py:
        _print(f"Piper venv python not found in {venv_dir}", err=True)
        return 2

    _print(f"Upgrading pip in {venv_dir}...")
    subprocess.run([str(py), "-m", "pip", "install", "--upgrade", "pip"], check=False)

    # Piper-tts is CPU-only ONNX. Install onnxruntime explicitly so we never
    # accidentally pick up onnxruntime-gpu (which pulls CUDA and wastes ~500MB+
    # on a CPU device). onnxruntime and onnxruntime-gpu are mutually exclusive,
    # so this replaces a GPU build if one was previously installed.
    packages = ["piper-tts", "onnxruntime"]
    _print(f"Installing Piper packages: {' '.join(packages)}  (CPU onnxruntime forced)")
    proc = subprocess.run([str(py), "-m", "pip", "install", *packages], check=False)
    if proc.returncode != 0:
        _print("Failed to install piper-tts / onnxruntime.", err=True)
        return proc.returncode

    # Verify
    check = subprocess.run(
        [str(py), "-c", "import piper; print('piper-ok')"],
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )
    if check.returncode != 0:
        _print("Piper install verification failed.", err=True)
        if check.stderr:
            _print(check.stderr.strip(), err=True)
        return 2
    _print(f"Piper ready: {py}")
    _print("Voices: place .onnx/.onnx.json in voices/piper/ or set ZOLAI_TTS_VOICES_DIR.")
    return 0


MMS_CPU_INDEX = "https://download.pytorch.org/whl/cpu"
MMS_PACKAGES = ("transformers", "accelerate", "sentencepiece")


def _ensure_venv(venv_dir: Path, py312: str, label: str, force: bool) -> int:
    """Create (or reuse) a venv. Returns 0 to continue, non-zero to abort."""
    if venv_dir.exists() and not force:
        _print(f"{label} venv exists: {venv_dir}")
        return 0
    if venv_dir.exists() and force:
        _print(f"Removing existing {label} venv: {venv_dir}")
        shutil.rmtree(venv_dir)
    _print(f"Creating {label} venv with {py312}: {venv_dir}")
    return subprocess.run([py312, "-m", "venv", str(venv_dir)], check=False).returncode


def _setup_mms(args: argparse.Namespace) -> int:
    """Create the dedicated MMS venv and install torch + transformers (CPU)."""
    venv_dir = runtime.mms_venv_dir()
    requested = getattr(args, "python", None) or os.getenv("ZOLAI_TTS_MMS_BOOTSTRAP_PYTHON")
    bootstrap = requested or _find_python312()
    if not bootstrap:
        _print("Python 3.12 not found; the MMS stack is built against it.", err=True)
        _print("Install Python 3.12, then rerun: zolai-tts setup mms", err=True)
        _print(
            "Or point at any 3.10-3.13 interpreter: zolai-tts setup mms --python <path>",
            err=True,
        )
        return 2

    force = bool(getattr(args, "force", False))
    rc = _ensure_venv(venv_dir, bootstrap, "MMS", force)
    if rc != 0:
        _print("Failed to create MMS venv.", err=True)
        return rc

    py = runtime.mms_python()
    if not py:
        _print(f"MMS venv python not found in {venv_dir}", err=True)
        return 2

    _print(f"Upgrading pip in {venv_dir}...")
    subprocess.run([str(py), "-m", "pip", "install", "--upgrade", "pip"], check=False)

    # torch is ~200 MB (CPU) vs several GB with CUDA bundles; CPU is the default
    # here and ZOLAI_TTS_MMS_CUDA=1 opts into the accelerator build.
    cuda = os.getenv("ZOLAI_TTS_MMS_CUDA", "").strip().lower() in ("1", "true", "yes")
    torch_cmd = [str(py), "-m", "pip", "install"]
    if cuda:
        _print("Installing torch (default/CUDA-enabled build)...")
        torch_cmd.append("torch")
    else:
        _print(f"Installing torch from the CPU-only index ({MMS_CPU_INDEX})...")
        torch_cmd.extend(["--index-url", MMS_CPU_INDEX, "torch"])
    if subprocess.run(torch_cmd, check=False).returncode != 0:
        _print(
            "Failed to install torch. Retry with ZOLAI_TTS_MMS_CUDA=1 for a GPU build.",
            err=True,
        )
        return 1

    _print(f"Installing MMS packages: {' '.join(MMS_PACKAGES)}")
    install = subprocess.run([str(py), "-m", "pip", "install", *MMS_PACKAGES], check=False)
    if install.returncode != 0:
        _print("Failed to install the transformers stack.", err=True)
        return 1

    verify = "import torch, transformers; print(torch.__version__, transformers.__version__)"
    check = subprocess.run(
        [str(py), "-c", verify],
        capture_output=True,
        text=True,
        check=False,
        timeout=300,
    )
    if check.returncode != 0:
        _print("MMS install verification failed.", err=True)
        if check.stderr:
            _print(check.stderr.strip(), err=True)
        return 2
    versions = check.stdout.strip()
    _print(f"MMS ready: {py} (torch/transformers {versions})")
    _print("Models download to the Hugging Face cache on first synthesis.")
    _print("Default model: facebook/mms-tts-ctd (Tedim/Zolai).")
    return 0


def _setup_core(args: argparse.Namespace) -> int:
    """Wire the studio to zolai-core: registry tables in the shared store +
    connectivity report. Missing core is a warning, never a hard failure."""
    from .core_client import CoreClient, CoreError, sync_provider_overrides
    from .registry import default_registry_db, ensure_tables, registry_summary

    client = CoreClient()
    try:
        health = client.health()
        _print(f"core reachable: {client.base_url} (version: {health.get('version', 'n/a')})")
    except CoreError as exc:
        _print(f"core not reachable: {exc}")
        _print(
            "  (fine — start zolai-core or set ZOLAI_API_BASE; registry writes use the shared DB)"
        )
        health = None

    db_path = default_registry_db()
    if not db_path:
        _print("no shared SQLite store resolvable — set ZOLAI_DB_PATH for direct registry writes")
    else:
        ensure_tables(db_path)
        summary = registry_summary(db_path)
        voices = summary.get("voices", {})
        gens = summary.get("generations", {})
        _print(
            f"registry tables ready: {db_path} "
            f"(voices={voices.get('total', 0)}, generations={gens.get('total', 0)})"
        )

    try:
        overrides = sync_provider_overrides(client)
        if overrides:
            _print(
                f"provider settings: {len(overrides)} override(s) available "
                "(run: zolai-tts core sync)"
            )
        else:
            _print("provider settings: none pulled (core offline or no matching rows)")
    except CoreError:
        pass
    return 0


def _setup_env(args: argparse.Namespace) -> int:
    return cmd_env(
        argparse.Namespace(env_action="init", path=".env", force=getattr(args, "force", False))
    )


def _setup_db(_args: argparse.Namespace) -> int:
    repo = _open_repository()
    if repo is None:
        return 2
    try:
        repo.init()
        repo.migrate()
    finally:
        repo.close()
    try:
        from .db.checks import assert_core_data_compat

        assert_core_data_compat(Path(repo.database.path))
    except Exception as exc:
        _print(f"db compatibility check failed: {exc}", err=True)
        return 2
    _print("DB ready (init + migrate + compatibility check).")
    return 0


_SETUP_TARGETS = ("all", "python", "web", "piper", "mms", "env", "db", "core")


def cmd_setup(args: argparse.Namespace) -> int:
    target = getattr(args, "setup_target", "all") or "all"
    if target not in _SETUP_TARGETS:
        _print(
            f"Unknown setup target: {target}. Choose from: {', '.join(_SETUP_TARGETS)}", err=True
        )
        return 2

    if target == "env":
        return _setup_env(args)
    if target == "python":
        return _setup_python(args)
    if target == "web":
        return _setup_web(args)
    if target == "piper":
        return _setup_piper(args)
    if target == "mms":
        return _setup_mms(args)
    if target == "db":
        return _setup_db(args)
    if target == "core":
        return _setup_core(args)

    # all
    steps = [
        ("env", _setup_env),
        ("python", _setup_python),
        ("web", _setup_web),
        ("piper", _setup_piper),
        ("db", _setup_db),
        ("core", _setup_core),
    ]
    # `mms` is deliberately NOT in `all`: it pulls the ~1 GB torch/transformers
    # stack. Opt in with `zolai-tts setup mms`.
    if os.getenv("ZOLAI_TTS_SETUP_MMS", "").strip().lower() in ("1", "true", "yes"):
        steps.insert(4, ("mms", _setup_mms))
    failures: list[str] = []
    for name, fn in steps:
        _print(f"\n=== setup: {name} ===")
        try:
            rc = fn(args)
        except Exception as exc:
            _print(f"setup {name} failed: {exc}", err=True)
            rc = 2
        if rc != 0:
            failures.append(name)
            _print(f"setup {name}: FAILED (exit {rc})", err=True)
        else:
            _print(f"setup {name}: ok")
    if failures:
        _print(f"\nSetup incomplete. Failed: {', '.join(failures)}", err=True)
        _print("Re-run individual targets, e.g. `zolai-tts setup piper`.", err=True)
        return 1
    _print("\nSetup complete.")
    return 0


def cmd_up(args: argparse.Namespace) -> int:
    """Start both servers: API (FastAPI :7860) then the Vite dev server (:5174)."""
    api = runtime.start_ui(host=args.host, port=args.port, share=args.share, config=None)
    web = runtime.start_web(port=args.web_port)
    _print(json.dumps({"api": api, "web": web}, indent=2, sort_keys=True))

    api_ok = bool(api.get("ok")) or api.get("error") == "already-running"
    api_url = (api.get("status") or {}).get("url") or f"http://{args.host}:{args.port}"
    web_url = (web.get("status") or {}).get("url")
    if api_ok:
        _print(f"API  {api_url} (health: /api/health)")
    else:
        _print(f"API  not started: {api.get('error', 'unknown')}", err=True)
    if web.get("ok"):
        _print(f"Web  {web_url} (Vite dev, proxies /api to the API)")
    else:
        _print(f"Web  not started: {web.get('error', 'unknown')}", err=True)
    return 0 if api_ok else 2


def cmd_down(_args: argparse.Namespace) -> int:
    """Stop both managed servers (web first, then API)."""
    web = runtime.stop_web()
    api = runtime.stop_ui()
    _print(json.dumps({"api": api, "web": web}, indent=2, sort_keys=True))
    return 0 if web.get("ok") and api.get("ok") else 2


def cmd_both_status(_args: argparse.Namespace) -> int:
    api = runtime.ui_status()
    web = runtime.web_status()
    _print(json.dumps({"api": api, "web": web}, indent=2, sort_keys=True))
    dist = "built" if web.get("dist_ready") else "not built"
    for name, status in (("api", api), ("web", web)):
        if status.get("running"):
            _print(f"{name}: running → {status['url']}")
        else:
            _print(f"{name}: stopped ({status.get('reason', 'no-state')})")
    _print(
        f"web/dist: {dist}"
        + ("  (API serves the app on one port)" if web.get("dist_ready") else "")
    )
    return 0


def cmd_prepare(args: argparse.Namespace) -> int:
    return _run_module("zolai_tts.data.preprocess", list(args.args))


def cmd_synth(args: argparse.Namespace) -> int:
    return _run_module("zolai_tts.inference.synthesize", list(args.args))


def cmd_ui_cmd(args: argparse.Namespace) -> int:
    return _run_module("zolai_tts.server", list(args.args))


def cmd_test(args: argparse.Namespace) -> int:
    cmd = [sys.executable, "-m", "pytest", *args.args]
    return subprocess.call(cmd)


def cmd_lint(args: argparse.Namespace) -> int:
    cmd = [sys.executable, "-m", "ruff", "check", "src", "tests", *args.args]
    return subprocess.call(cmd)


def cmd_typecheck(args: argparse.Namespace) -> int:
    cmd = [sys.executable, "-m", "mypy", "src", *args.args]
    return subprocess.call(cmd)


def cmd_check(args: argparse.Namespace) -> int:
    steps = [
        ("ruff", [sys.executable, "-m", "ruff", "check", "src", "tests"]),
        ("mypy", [sys.executable, "-m", "mypy", "src"]),
        ("pytest", [sys.executable, "-m", "pytest"]),
    ]
    for name, cmd in steps:
        _print(f"==> {name}")
        rc = subprocess.call(cmd)
        if rc != 0:
            _print(f"{name} failed with exit code {rc}", err=True)
            return rc
    _print("All checks passed.")
    return 0


def cmd_gemini_smoke(args: argparse.Namespace) -> int:
    key_name = next((n for n in GEMINI_KEY_NAMES if os.getenv(n)), None)
    if not key_name:
        _print(
            "No Gemini API key in environment. Set ZOLAI_TTS_GEMINI_API_KEY or GEMINI_API_KEY.",
            err=True,
        )
        return 2
    _print(f"Gemini key detected: {key_name} (present, value redacted)")
    if not args.live:
        _print("Dry smoke only. Re-run with --live to perform a real API request (uses quota).")
        return 0

    try:
        from zolai_tts.providers.gemini import build_interaction_request
    except Exception as exc:
        _print(f"Gemini provider unavailable: {exc}", err=True)
        return 2

    req = build_interaction_request(
        "Pasian", voice=args.voice, language=args.language, model=args.model
    )
    _print(f"Live smoke request prepared for model={req['model']}; sending...")
    try:
        from zolai_tts.providers import gemini as gemini_mod

        client = gemini_mod._client()  # noqa: SLF001 - intentional opt-in smoke path
        interaction = client.interactions.create(**req)
        audio = getattr(interaction, "output_audio", None)
        data = getattr(audio, "data", None) if audio else None
        size = len(data) if isinstance(data, (str, bytes, bytearray)) else 0
        _print(f"Live smoke ok. output_audio present={bool(data)} encoded_size={size}")
        return 0
    except Exception as exc:
        msg = str(exc)
        for name in GEMINI_KEY_NAMES:
            val = os.getenv(name)
            if val:
                msg = msg.replace(val, f"<{name}:redacted>")
        _print(f"Live smoke failed: {msg}", err=True)
        return 1


def cmd_env(args: argparse.Namespace) -> int:
    action = args.env_action
    root = Path.cwd()
    template = root / ".env.example"
    target = Path(args.path)
    if not target.is_absolute():
        target = root / target

    if action == "show":
        _print(f"template={template} exists={template.exists()}")
        _print(f"target={target} exists={target.exists()}")
        if template.exists():
            _print("Template keys:")
            for line in template.read_text(encoding="utf-8").splitlines():
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key = line.split("=", 1)[0].strip()
                if key:
                    present = bool(os.getenv(key))
                    _print(f"  - {key}: {'present' if present else 'missing'}")
        _print(
            "No secret values are printed. Edit the target file locally and keep it uncommitted."
        )
        return 0

    if action == "init":
        if not template.exists():
            _print(f"Missing template: {template}", err=True)
            return 2
        if target.exists() and not args.force:
            _print(
                f"Refusing to overwrite existing {target}. Use --force to overwrite.",
                err=True,
            )
            return 2
        target.write_text(template.read_text(encoding="utf-8"), encoding="utf-8")
        with contextlib.suppress(OSError):
            os.chmod(target, 0o600)
        _print(f"Generated {target} from .env.example")
        _print("Next: edit the file, fill placeholders, keep it local (never commit real secrets).")
        _print("Keys are read from environment at runtime; export/source as needed in your shell.")
        return 0

    _print(f"Unknown env action: {action}", err=True)
    return 2


def cmd_openrouter_smoke(args: argparse.Namespace) -> int:
    key_name = next((n for n in OPENROUTER_KEY_NAMES if os.getenv(n)), None)
    if not key_name:
        _print(
            "No OpenRouter API key in environment. "
            "Set ZOLAI_TTS_OPENROUTER_API_KEY or OPENROUTER_API_KEY.",
            err=True,
        )
        return 2
    _print(f"OpenRouter key detected: {key_name} (present, value redacted)")
    try:
        from zolai_tts.providers.openrouter import build_openrouter_request
    except Exception as exc:
        _print(f"OpenRouter provider unavailable: {exc}", err=True)
        return 2

    req = build_openrouter_request(
        "Hello from Zolai-TTS smoke test.",
        voice=args.voice,
        language=args.language,
        model=args.model,
        base_url=args.base_url,
        response_format=args.response_format,
    )
    _print(json.dumps({"mode": "dry-run", "request": req}, indent=2, sort_keys=True))
    if not args.live:
        _print(
            "Dry smoke only. Re-run with --live to perform a real API request (uses quota/credits)."
        )
        return 0

    try:
        from pathlib import Path

        from zolai_tts.ai_sdk.config import resolve_audio_config
        from zolai_tts.ai_sdk.openai_compat import synthesize_speech
        from zolai_tts.ai_sdk.types import AudioRequest

        config = resolve_audio_config(
            provider="openrouter",
            cli={
                "model": args.model,
                "base_url": args.base_url,
                "voice": args.voice,
                "language": args.language,
                "response_format": args.response_format,
            },
        )
        out = Path(args.out)
        result = synthesize_speech(
            AudioRequest(
                text="Hello from Zolai-TTS smoke test.",
                voice=args.voice,
                out_path=out,
                config=config,
            )
        )
        _print(f"Live smoke ok. out_path={result.out_path} bytes={out.stat().st_size}")
        return 0
    except Exception as exc:
        msg = str(exc)
        for name in OPENROUTER_KEY_NAMES:
            val = os.getenv(name)
            if val:
                msg = msg.replace(val, f"<{name}:redacted>")
        _print(f"Live smoke failed: {msg}", err=True)
        return 1


def _ui_ns(action: str, service: str = "api", **overrides: Any) -> argparse.Namespace:
    ns = argparse.Namespace(
        ui_action=action,
        service=service,
        host=runtime.DEFAULT_HOST,
        port=runtime.DEFAULT_PORT if service == "api" else runtime.WEB_DEV_PORT,
        share=False,
        config=None,
        lines=40,
        launch=False,
    )
    for key, value in overrides.items():
        setattr(ns, key, value)
    return ns


def cmd_core(args: argparse.Namespace) -> int:
    """zolai-core integration: status / sync / voices / providers / register / publish / init."""
    from .core_client import CoreAuthError, CoreClient, CoreError, sync_provider_overrides
    from .registry import (
        RegistryError,
        default_registry_db,
        ensure_tables,
        publish_manifest,
        register_voice,
        registry_summary,
    )

    action = getattr(args, "core_action", "status")
    client = CoreClient(base_url=getattr(args, "base_url", None) or None)

    if action == "status":
        try:
            status = client.status()
        except CoreError as exc:
            _print(f"core error: {exc}", err=True)
            return 2
        _print(f"base url: {status['base_url']}")
        _print(f"api key: {'set' if status['key_present'] else 'not set'}")
        if status["reachable"]:
            health = status.get("health") or {}
            _print(f"core: reachable (version: {health.get('version', 'n/a')})")
        else:
            _print(f"core: unreachable ({status.get('health_error')})")
        registry = status["registry"]
        _print(
            "tts registry (API): "
            + (
                f"ok ({registry['count']} voices)"
                if registry["ok"]
                else f"error: {registry['error']}"
            )
        )
        providers = status["providers"]
        _print(
            "ai providers: "
            + (
                f"ok ({providers['count']} rows)"
                if providers["ok"]
                else f"error: {providers['error']}"
            )
        )
        db_path = default_registry_db()
        if db_path:
            try:
                summary = registry_summary(db_path)
                _print(f"local registry store: {db_path}")
                if summary.get("ok"):
                    _print(
                        f"  voices: {summary['voices']['total']} "
                        f"({summary['voices']['verified']} verified) "
                        f"| generations: {summary['generations']['total']} "
                        f"({summary['generations']['batches']} batches)"
                    )
                else:
                    _print(f"  {summary.get('error')}")
            except (RegistryError, OSError) as exc:
                _print(f"local registry store: {db_path} ({exc})", err=True)
        else:
            _print("local registry store: none (set ZOLAI_DB_PATH to a core-migrated SQLite file)")
        return 0

    if action == "sync":
        try:
            overrides = sync_provider_overrides(client)
        except CoreError as exc:
            _print(f"core error: {exc}", err=True)
            return 2
        _print(f"synced {len(overrides)} provider override(s) from {client.base_url}")
        for name, entry in sorted(overrides.items()):
            _print(f"  {name}: " + ", ".join(f"{k}={v}" for k, v in entry.items()))
        return 0

    if action == "voices":
        try:
            payload = client.list_voices()
        except CoreAuthError as exc:
            _print(f"auth: {exc}", err=True)
            return 2
        except CoreError as exc:
            _print(f"core error: {exc}", err=True)
            return 2
        for voice in payload.get("voices") or []:
            _print(
                f"{voice.get('voice_key'):24s} {voice.get('provider'):12s} "
                f"{voice.get('provider_voice_id'):24s} legal={voice.get('legal_status')} "
                f"publishable={voice.get('publishable')}"
            )
        _print(f"({payload.get('count', 0)} voices)")
        return 0

    if action == "providers":
        try:
            payload = client.list_ai_providers()
        except CoreError as exc:
            _print(f"core error: {exc}", err=True)
            return 2
        for row in payload.get("items") or []:
            _print(
                f"{row.get('catalog_id'):16s} {row.get('name'):20s} "
                f"{'active' if row.get('is_active') else 'idle':7s} "
                f"tier={row.get('tier')} model={row.get('selected_model') or '-'} "
                f"key={'set' if (row.get('secret') or {}).get('configured') else 'unset'}"
            )
        _print(f"({payload.get('count', 0)} providers)")
        return 0

    if action == "init":
        db_path = args.db_path or default_registry_db()
        if not db_path:
            _print(
                "No registry store resolved (set ZOLAI_DB_PATH or run the studio once).",
                err=True,
            )
            return 2
        ensure_tables(db_path)
        _print(f"Registry tables ready: {db_path}")
        return 0

    if action == "register":
        db_path = default_registry_db()
        if not db_path:
            _print("No registry store resolved (set ZOLAI_DB_PATH).", err=True)
            return 2
        try:
            row = register_voice(
                db_path,
                voice_key=args.voice_key,
                provider=args.provider,
                provider_voice_id=args.provider_voice_id,
                style_default=args.style,
                legal_status=args.legal_status,
                legal_notes=args.legal_notes or None,
            )
        except (RegistryError, ValueError) as exc:
            _print(f"register failed: {exc}", err=True)
            return 2
        verb = "registered" if row.get("created") else "updated"
        _print(
            f"voice {args.voice_key!r} {verb} in {db_path} "
            f"(legal_status={row.get('legal_status')})"
        )
        return 0

    if action == "publish":
        db_path = default_registry_db()
        if not db_path:
            _print("No registry store resolved (set ZOLAI_DB_PATH).", err=True)
            return 2
        path = Path(args.manifest)
        if not path.is_file():
            _print(f"manifest not found: {path}", err=True)
            return 2
        try:
            manifest = json.loads(path.read_text(encoding="utf-8"))
            result = publish_manifest(
                db_path, manifest, provider_voice_id=getattr(args, "provider_voice_id", None)
            )
        except (RegistryError, ValueError, OSError) as exc:
            _print(f"publish failed: {exc}", err=True)
            return 2
        _print(
            f"published batch {result['batch_id']!r} (voice {result['voice_key']!r}): "
            f"+{result['items']['inserted']} insert, {result['items']['updated']} update"
            + (f", {result['items']['errors']} skipped" if result["items"]["errors"] else "")
        )
        _print(f"legal_status={result['legal_status']} publishable={result['publishable']}")
        return 0

    _print(f"Unknown core action: {action}", err=True)
    return 2


def _menu_actions() -> list[tuple[str, str, Callable[[], int]]]:
    return [
        (
            "Doctor / environment check",
            "doctor",
            lambda: cmd_doctor(argparse.Namespace(json=False)),
        ),
        (
            "Setup all (env+python+web+piper+db)",
            "setup all",
            lambda: cmd_setup(
                argparse.Namespace(
                    setup_target="all", force=False, python=None, no_dev=False, no_build=False
                )
            ),
        ),
        (
            "Setup Python deps (uv sync)",
            "setup python",
            lambda: cmd_setup(
                argparse.Namespace(
                    setup_target="python", force=False, python=None, no_dev=False, no_build=False
                )
            ),
        ),
        (
            "Setup web frontend (bun install+build)",
            "setup web",
            lambda: cmd_setup(
                argparse.Namespace(
                    setup_target="web", force=False, python=None, no_dev=False, no_build=False
                )
            ),
        ),
        (
            "Setup Piper TTS (Python 3.12 venv)",
            "setup piper",
            lambda: cmd_setup(
                argparse.Namespace(
                    setup_target="piper", force=False, python=None, no_dev=False, no_build=False
                )
            ),
        ),
        (
            "Setup MMS (torch + transformers venv, ~1 GB)",
            "setup mms",
            lambda: cmd_setup(
                argparse.Namespace(
                    setup_target="mms", force=False, python=None, no_dev=False, no_build=False
                )
            ),
        ),
        (
            "Setup DB (init+migrate+compat)",
            "setup db",
            lambda: cmd_setup(
                argparse.Namespace(
                    setup_target="db", force=False, python=None, no_dev=False, no_build=False
                )
            ),
        ),
        (
            "zolai-core status (connectivity + registry + providers)",
            "core status",
            lambda: cmd_core(
                argparse.Namespace(
                    core_action="status", base_url=None, db_path=None, voice_key=None,
                    provider=None, provider_voice_id=None, style=None,
                    legal_status=None, legal_notes=None, manifest=None,
                )
            ),
        ),
        (
            "zolai-core sync (pull provider settings)",
            "core sync",
            lambda: cmd_core(argparse.Namespace(core_action="sync", base_url=None)),
        ),
        (
            "Setup core link (registry tables + connectivity)",
            "setup core",
            lambda: cmd_setup(
                argparse.Namespace(
                    setup_target="core", force=False, python=None, no_dev=False, no_build=False
                )
            ),
        ),
        (
            "Generate .env from .env.example",
            "env init",
            lambda: cmd_env(argparse.Namespace(env_action="init", path=".env", force=False)),
        ),
        (
            "Show env template/status",
            "env show",
            lambda: cmd_env(argparse.Namespace(env_action="show", path=".env", force=False)),
        ),
        (
            "Studio database status",
            "db status",
            lambda: cmd_db(argparse.Namespace(db_action="status")),
        ),
        (
            "Re-derive free/paid tiers (tiers change often)",
            "db reclassify-tiers",
            lambda: cmd_db(argparse.Namespace(db_action="reclassify-tiers")),
        ),
        (
            "Object storage status (local + R2)",
            "db storage",
            lambda: cmd_db(argparse.Namespace(db_action="storage")),
        ),
        ("Servers status (API + Web)", "status", lambda: cmd_both_status(argparse.Namespace())),
        (
            "Run both (API :7860 + Web dev :5174)",
            "up",
            lambda: cmd_up(
                argparse.Namespace(
                    host=runtime.DEFAULT_HOST,
                    port=runtime.DEFAULT_PORT,
                    web_port=runtime.WEB_DEV_PORT,
                    share=False,
                )
            ),
        ),
        ("Stop both", "down", lambda: cmd_down(argparse.Namespace())),
        ("API status (FastAPI :7860)", "ui status", lambda: cmd_ui(_ui_ns("status"))),
        ("API start (FastAPI :7860)", "ui start", lambda: cmd_ui(_ui_ns("start"))),
        ("API stop", "ui stop", lambda: cmd_ui(_ui_ns("stop"))),
        ("API restart", "ui restart", lambda: cmd_ui(_ui_ns("restart"))),
        ("API logs (tail 40)", "ui logs", lambda: cmd_ui(_ui_ns("logs"))),
        ("Web UI status (Vite dev :5174)", "web status", lambda: cmd_ui(_ui_ns("status", "web"))),
        (
            "Web UI dev start (:5174, proxies API)",
            "web start",
            lambda: cmd_ui(_ui_ns("start", "web")),
        ),
        ("Web UI dev stop", "web stop", lambda: cmd_ui(_ui_ns("stop", "web"))),
        ("Web UI dev restart", "web restart", lambda: cmd_ui(_ui_ns("restart", "web"))),
        ("Web UI dev logs (tail 40)", "web logs", lambda: cmd_ui(_ui_ns("logs", "web"))),
        (
            "Web UI build (bun run build → dist)",
            "web build",
            lambda: cmd_web_build(argparse.Namespace()),
        ),
        (
            "Open app (API URL, or dev if running)",
            "open",
            lambda: _cmd_open_app(),
        ),
        ("Run checks (ruff+mypy+pytest)", "check", lambda: cmd_check(argparse.Namespace())),
        ("Run tests (pytest)", "test", lambda: cmd_test(argparse.Namespace(args=[]))),
        ("Run lint (ruff)", "lint", lambda: cmd_lint(argparse.Namespace(args=[]))),
        ("Run typecheck (mypy)", "typecheck", lambda: cmd_typecheck(argparse.Namespace(args=[]))),
        (
            "Prepare --help",
            "prepare --help",
            lambda: cmd_prepare(argparse.Namespace(args=["--help"])),
        ),
        (
            "Synth --help",
            "synth --help",
            lambda: cmd_synth(argparse.Namespace(args=["--help"])),
        ),
        (
            "Server foreground (--help)",
            "ui-app --help",
            lambda: cmd_ui_cmd(argparse.Namespace(args=["--help"])),
        ),
        (
            "Gemini smoke (env-only, no live call)",
            "gemini-smoke",
            lambda: cmd_gemini_smoke(
                argparse.Namespace(live=False, voice="Kore", language="zolai", model=None)
            ),
        ),
        (
            "OpenRouter smoke (env-only, no live call)",
            "openrouter-smoke",
            lambda: cmd_openrouter_smoke(
                argparse.Namespace(
                    live=False,
                    voice="alloy",
                    language="en",
                    model=None,
                    base_url=None,
                    response_format="mp3",
                    out="/tmp/opencode/zolai-tts-openrouter-smoke.mp3",
                )
            ),
        ),
        ("Exit", "exit", lambda: 0),
    ]


def _cmd_open_app() -> int:
    """Print (and optionally launch) the most appropriate app URL."""
    web = runtime.web_status()
    api = runtime.ui_status()
    if web.get("running"):
        return cmd_ui(_ui_ns("open", "web", launch=True))
    if api.get("running"):
        return cmd_ui(_ui_ns("open", "api", launch=True))
    _print("No server running. Start one: Web UI dev start (5174) or API start (7860).", err=True)
    return 2


def cmd_menu(_args: argparse.Namespace) -> int:
    actions = _menu_actions()
    _print("Zolai-TTS menu")
    for i, (label, _, _) in enumerate(actions, start=1):
        _print(f"  {i}. {label}")
    _print("Select an item number, or empty to exit:")
    try:
        choice = input("> ").strip()
    except EOFError:
        return 0
    if not choice:
        return 0
    if not choice.isdigit():
        _print("Invalid selection.", err=True)
        return 2
    idx = int(choice) - 1
    if idx < 0 or idx >= len(actions):
        _print("Selection out of range.", err=True)
        return 2
    label, _, fn = actions[idx]
    if label == "Exit":
        return 0
    return int(fn())


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="zolai-tts",
        description="Zolai-TTS management CLI: UI lifecycle, checks, and common tools.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="command")

    menu = sub.add_parser("menu", help="Interactive menu")
    menu.set_defaults(func=cmd_menu)

    ui = sub.add_parser("ui", help="Manage the API server process (FastAPI + built web app)")
    ui_sub = ui.add_subparsers(dest="ui_action", required=True)

    def _ui_common(p: argparse.ArgumentParser) -> None:
        p.add_argument("--host", default=runtime.DEFAULT_HOST)
        p.add_argument("--port", type=int, default=runtime.DEFAULT_PORT)
        p.add_argument("--share", action="store_true", help="Bind 0.0.0.0 (off by default).")
        p.add_argument("--config", default=None, help="Optional config path (compat flag).")

    p_start = ui_sub.add_parser("start", help="Start the API server in background")
    _ui_common(p_start)
    ui_sub.add_parser("stop", help="Stop the background API server")
    p_restart = ui_sub.add_parser("restart", help="Restart the background API server")
    _ui_common(p_restart)
    ui_sub.add_parser("status", help="Show API server status")
    p_logs = ui_sub.add_parser("logs", help="Tail API server logs")
    p_logs.add_argument("--lines", type=int, default=40)
    p_open = ui_sub.add_parser("open", help="Print API URL; optionally launch browser")
    p_open.add_argument("--launch", action="store_true", help="Open with xdg-open if available.")
    ui.set_defaults(func=cmd_ui, service="api")

    web = sub.add_parser("web", help="Manage the React dev server (Vite) and frontend build")
    web_sub = web.add_subparsers(dest="ui_action", required=True)

    def _web_common(p: argparse.ArgumentParser) -> None:
        p.add_argument("--host", default=runtime.DEFAULT_HOST)
        p.add_argument("--port", type=int, default=runtime.WEB_DEV_PORT)
        p.add_argument("--share", action="store_true", help="(unused for web dev)")
        p.add_argument("--config", default=None, help="(unused for web dev)")

    p_wstart = web_sub.add_parser("start", help="Start Vite dev server (:5174, proxies /api)")
    _web_common(p_wstart)
    web_sub.add_parser("stop", help="Stop the Vite dev server")
    p_wrestart = web_sub.add_parser("restart", help="Restart the Vite dev server")
    _web_common(p_wrestart)
    web_sub.add_parser("status", help="Show dev server + build status")
    p_wlogs = web_sub.add_parser("logs", help="Tail Vite dev logs")
    p_wlogs.add_argument("--lines", type=int, default=40)
    p_wopen = web_sub.add_parser("open", help="Print dev URL; optionally launch browser")
    p_wopen.add_argument("--launch", action="store_true")
    p_wbuild = web_sub.add_parser("build", help="Build web/dist (served by the API server)")
    p_wbuild.set_defaults(func=cmd_web_build)
    web.set_defaults(func=cmd_ui, service="web")

    doctor = sub.add_parser("doctor", help="Show environment and tool diagnostics")
    doctor.add_argument("--json", action="store_true")
    doctor.set_defaults(func=cmd_doctor)

    setup = sub.add_parser(
        "setup",
        help="Set up project components (python, web, piper, mms, env, db, all)",
    )
    setup.add_argument(
        "setup_target",
        nargs="?",
        default="all",
        choices=["all", "python", "web", "piper", "mms", "env", "db", "core"],
        help="Component to set up (default: all; mms is opt-in, it is ~1 GB)",
    )
    setup.add_argument(
        "--force",
        action="store_true",
        help="Recreate/overwrite generated artifacts where supported",
    )
    setup.add_argument(
        "--python",
        dest="python",
        default=None,
        help="Python 3.12 executable for Piper setup (default: auto-detect python3.12)",
    )
    setup.add_argument("--no-dev", action="store_true", help="Python setup: skip dev extras")
    setup.add_argument("--no-build", action="store_true", help="Web setup: skip bun run build")
    setup.set_defaults(func=cmd_setup)

    env_cmd = sub.add_parser("env", help="Generate or inspect local .env from .env.example")
    env_sub = env_cmd.add_subparsers(dest="env_action", required=True)
    env_init = env_sub.add_parser(
        "init", help="Generate .env from .env.example (placeholders only)"
    )
    env_init.add_argument("--path", default=".env", help="Target env file path (default: .env)")
    env_init.add_argument("--force", action="store_true", help="Overwrite target if it exists")
    env_init.set_defaults(func=cmd_env)
    env_show = env_sub.add_parser("show", help="Show .env.example and target status (no values)")
    env_show.add_argument("--path", default=".env", help="Target env file path (default: .env)")
    env_show.set_defaults(func=cmd_env)

    db_cmd = sub.add_parser("db", help="Studio database: status, migrations, tier refresh")
    db_sub = db_cmd.add_subparsers(dest="db_action", required=True)
    db_sub.add_parser("status", help="Dialect, masked URL and row counts").set_defaults(func=cmd_db)
    db_reclass = db_sub.add_parser(
        "reclassify-tiers", help="Re-derive free/paid from official signals (tiers change often)"
    )
    db_reclass.set_defaults(func=cmd_db)
    db_repair = db_sub.add_parser(
        "repair-costs",
        help="Record paid calls that had no published price as unknown instead of $0",
    )
    db_repair.set_defaults(func=cmd_db)
    db_migrate = db_sub.add_parser(
        "migrate", help="Import legacy JSON run/recording sidecars into the database"
    )
    db_migrate.add_argument(
        "--store", default=None, help="Legacy store root (default: env store dir)"
    )
    db_migrate.add_argument("--dry-run", action="store_true")
    db_migrate.set_defaults(func=cmd_db)
    db_storage = db_sub.add_parser("storage", help="Object storage status (local + R2)")
    db_storage.set_defaults(func=cmd_db)
    db_copy = db_sub.add_parser("storage-copy", help="Upload local objects to R2")
    db_copy.add_argument("--root", default=None, help="Local object root (default: store/objects)")
    db_copy.set_defaults(func=cmd_db)

    core_cmd = sub.add_parser(
        "core",
        help="zolai-core integration: status, sync, voices, providers, register, publish, init",
    )
    core_sub = core_cmd.add_subparsers(dest="core_action", required=True)
    core_parent = argparse.ArgumentParser(add_help=False)
    core_parent.add_argument(
        "--base-url", default=None, help="Override ZOLAI_API_BASE for this call"
    )
    core_sub.add_parser(
        "status", parents=[core_parent], help="Connectivity, registry and provider-settings status"
    ).set_defaults(func=cmd_core)
    core_sub.add_parser(
        "sync", parents=[core_parent], help="Pull provider settings (base_url/model/tier) from core"
    ).set_defaults(func=cmd_core)
    core_sub.add_parser(
        "voices", parents=[core_parent], help="List core TTS registry voices"
    ).set_defaults(func=cmd_core)
    core_sub.add_parser(
        "providers", parents=[core_parent], help="List core ai-provider rows (masked)"
    ).set_defaults(func=cmd_core)
    core_init = core_sub.add_parser(
        "init",
        parents=[core_parent],
        help="Create tts_voices/tts_generations in the shared store",
    )
    core_init.add_argument(
        "--db-path", default=None, help="SQLite file (default: resolve from env/store)"
    )
    core_init.set_defaults(func=cmd_core)
    core_register = core_sub.add_parser(
        "register", parents=[core_parent], help="Register/update a voice in the registry"
    )
    core_register.add_argument("voice_key")
    core_register.add_argument("--provider", required=True)
    core_register.add_argument("--provider-voice-id", required=True)
    core_register.add_argument("--style", default=None)
    core_register.add_argument("--legal-status", default="unverified")
    core_register.add_argument("--legal-notes", default=None)
    core_register.set_defaults(func=cmd_core)
    core_publish = core_sub.add_parser(
        "publish", parents=[core_parent], help="Publish a batch manifest to the registry"
    )
    core_publish.add_argument("manifest", help="Path to a batch manifest JSON")
    core_publish.add_argument("--provider-voice-id", default=None)
    core_publish.set_defaults(func=cmd_core)

    check = sub.add_parser("check", help="Run ruff, mypy, pytest")
    check.set_defaults(func=cmd_check)

    up = sub.add_parser("up", help="Run both servers (API + Vite dev)")
    up.add_argument("--host", default=runtime.DEFAULT_HOST)
    up.add_argument("--port", type=int, default=runtime.DEFAULT_PORT)
    up.add_argument("--web-port", type=int, default=runtime.WEB_DEV_PORT)
    up.add_argument("--share", action="store_true", help="Bind API on 0.0.0.0 as well.")
    up.set_defaults(func=cmd_up)

    down = sub.add_parser("down", help="Stop both managed servers")
    down.set_defaults(func=cmd_down)

    both = sub.add_parser("status", help="Show API + Web server status")
    both.set_defaults(func=cmd_both_status)

    test = sub.add_parser("test", help="Run pytest (passes extra args through)")
    test.add_argument("args", nargs=argparse.REMAINDER)
    test.set_defaults(func=cmd_test)

    lint = sub.add_parser("lint", help="Run ruff check (passes extra args through)")
    lint.add_argument("args", nargs=argparse.REMAINDER)
    lint.set_defaults(func=cmd_lint)

    typecheck = sub.add_parser("typecheck", help="Run mypy src (passes extra args through)")
    typecheck.add_argument("args", nargs=argparse.REMAINDER)
    typecheck.set_defaults(func=cmd_typecheck)

    prep = sub.add_parser("prepare", help="Passthrough to zolai_tts.data.preprocess")
    prep.add_argument("args", nargs=argparse.REMAINDER)
    prep.set_defaults(func=cmd_prepare)

    synth = sub.add_parser("synth", help="Passthrough to zolai_tts.inference.synthesize")
    synth.add_argument("args", nargs=argparse.REMAINDER)
    synth.set_defaults(func=cmd_synth)

    ui_cmd = sub.add_parser("ui-app", help="Passthrough to zolai_tts.server (foreground)")
    ui_cmd.add_argument("args", nargs=argparse.REMAINDER)
    ui_cmd.set_defaults(func=cmd_ui_cmd)

    smoke = sub.add_parser("gemini-smoke", help="Check Gemini key presence; optional live request")
    smoke.add_argument(
        "--live", action="store_true", help="Perform a real API request (uses quota)."
    )
    smoke.add_argument("--voice", default="Kore")
    smoke.add_argument("--language", default="zolai", choices=["ctd", "zolai", "zomi", "en"])
    smoke.add_argument("--model", default=None, help="Optional Gemini model override")
    smoke.set_defaults(func=cmd_gemini_smoke)

    or_smoke = sub.add_parser(
        "openrouter-smoke", help="Check OpenRouter key presence; optional live request"
    )
    or_smoke.add_argument(
        "--live", action="store_true", help="Perform a real API request (uses quota/credits)."
    )
    or_smoke.add_argument("--voice", default="alloy")
    or_smoke.add_argument("--language", default="en", choices=["ctd", "zolai", "zomi", "en"])
    or_smoke.add_argument("--model", default=None, help="Optional OpenRouter model id")
    or_smoke.add_argument("--base-url", default=None, help="Optional OpenAI-compatible base URL")
    or_smoke.add_argument("--response-format", default="mp3")
    or_smoke.add_argument("--out", default="/tmp/opencode/zolai-tts-openrouter-smoke.mp3")
    or_smoke.set_defaults(func=cmd_openrouter_smoke)

    # Batch TTS (dry-run default; --live opt-in) — see zolai_tts.batch.
    from zolai_tts.batch import add_batch_parser

    add_batch_parser(sub)

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    # Pick up provider keys/config from the project .env before dispatching
    # (no-op without a .env; exported vars are never overridden).
    from zolai_tts.env import ensure_loaded

    ensure_loaded()

    parser = build_parser()
    argv = list(argv) if argv is not None else sys.argv[1:]
    if not argv:
        return cmd_menu(argparse.Namespace())
    # Allow `zolai-tts --help` as normal; argparse handles it.
    args = parser.parse_args(argv)
    func = getattr(args, "func", None)
    if func is None:
        parser.print_help()
        return 2
    # Normalize REMAINDER args: they may include leading '--'
    for attr in ("args",):
        if hasattr(args, attr) and isinstance(getattr(args, attr), list):
            val = getattr(args, attr)
            if val and val[0] == "--":
                setattr(args, attr, val[1:])
    return int(func(args))


if __name__ == "__main__":
    raise SystemExit(main())
