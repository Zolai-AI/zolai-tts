"""Synthesis CLI with canonical providers: ``piper``, ``gemini``, ``openrouter``, ``mms``."""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from zolai_tts.ai_sdk.config import resolve_audio_config
from zolai_tts.inference.base import ProviderError, get_provider

# Registration side effects only; neither module imports an SDK at module scope.
from zolai_tts.providers import gemini, mms, openrouter, piper  # noqa: F401


def load_config(path: Path | None) -> dict[str, Any]:
    """Load a small YAML config safely; ignore unknown keys at call sites."""
    if path is None:
        return {}
    import yaml

    data = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    if not isinstance(data, dict):
        raise ValueError(f"Config must be a mapping: {path}")
    return data


def _plan(
    *,
    provider: str,
    voice: str | None,
    language: str,
    text: str,
    out: str | None,
    model: str | None = None,
    base_url: str | None = None,
    response_format: str | None = None,
) -> dict[str, Any]:
    config = resolve_audio_config(
        provider=provider,
        cli={
            "model": model,
            "base_url": base_url,
            "voice": voice,
            "language": language,
            "response_format": response_format,
        },
    )
    return {
        "provider": provider,
        "voice": voice,
        "language": language,
        "text": text,
        "out": out,
        "model": config.model,
        "base_url": config.base_url,
        "response_format": config.response_format,
        "config": config.redacted(),
        "mode": "dry-run",
    }


def main(argv: Sequence[str] | None = None) -> int:
    """Console-script entry point for ``zolai-tts-synth``."""
    # Make provider keys / model overrides from the project .env visible to
    # env readers (exported vars win; see zolai_tts/env.py).
    from zolai_tts.env import ensure_loaded

    ensure_loaded()

    parser = argparse.ArgumentParser(
        prog="zolai-tts-synth",
        description="Synthesize speech through a registered TTS provider.",
    )
    parser.add_argument("--text")
    parser.add_argument("--text-file", type=Path)
    parser.add_argument("--provider", choices=("piper", "gemini", "openrouter", "mms"))
    parser.add_argument("--voice")
    parser.add_argument("--language", choices=("ctd", "zolai", "zomi", "en"))
    parser.add_argument(
        "--model",
        help="Provider model id (e.g. gemini-2.5-flash-preview-tts, openai/gpt-4o-mini-tts)",
    )
    parser.add_argument("--base-url", help="Optional OpenAI-compatible base URL override")
    parser.add_argument(
        "--response-format",
        help="Optional audio format (provider/model dependent, e.g. wav, mp3)",
    )
    parser.add_argument("--out")
    parser.add_argument("--config", type=Path)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument(
        "--bridge",
        choices=("auto", "on", "off", "respell"),
        default="auto",
        help=(
            "English-voice Zolai bridge: on/off/auto for Piper IPA phoneme blocks; "
            "respell for hosted providers (English-style respelling). "
            "auto = bridge only when a Zolai language meets an English voice."
        ),
    )
    parser.add_argument(
        "--tone",
        choices=("off", "stress"),
        default="off",
        help="Approximate analysis tone marks with stress (crude; off by default).",
    )
    args = parser.parse_args(argv)

    try:
        config = load_config(args.config)
        if args.text is not None and args.text_file is not None:
            raise ValueError("Use only one of --text or --text-file")
        provider = args.provider or config.get("provider") or "piper"
        if provider not in ("piper", "gemini", "openrouter", "mms"):
            raise ValueError(
                f"Unknown provider {provider!r}. "
                "Available providers: gemini, mms, openrouter, piper"
            )
        language = args.language or config.get("language") or "ctd"
        voice = args.voice or config.get("voice")
        model = args.model or config.get("model")
        base_url = args.base_url or config.get("base_url")
        response_format = args.response_format or config.get("response_format")
        out = args.out or config.get("out")
        if args.text_file is not None:
            text = args.text_file.read_text(encoding="utf-8")
        else:
            text = args.text if args.text is not None else config.get("text")

        if args.dry_run:
            plan = _plan(
                provider=provider,
                voice=voice,
                language=language,
                text=text or "",
                out=out,
                model=model,
                base_url=base_url,
                response_format=response_format,
            )
            plan["bridge"] = args.bridge
            plan["tone"] = args.tone
            if provider == "gemini":
                plan["request"] = gemini.build_interaction_request(
                    text or "",
                    voice=voice or "",
                    language=language,
                    model=model,
                )
            if provider == "openrouter":
                plan["request"] = openrouter.build_openrouter_request(
                    text or "",
                    voice=voice or "",
                    language=language,
                    model=model,
                    base_url=base_url,
                    response_format=response_format,
                )
            print(json.dumps(plan, ensure_ascii=False, sort_keys=True))
            return 0

        if not text:
            raise ValueError("Text is required: pass --text, --text-file or config text")
        if not voice:
            raise ValueError("A real voice is required: pass --voice or config voice")
        if not out:
            raise ValueError("Output path is required: pass --out or config out")
        provider_options: dict[str, Any] = {"language": language}
        if provider == "piper":
            provider_options["bridge_mode"] = "off" if args.bridge == "respell" else args.bridge
            provider_options["tone"] = args.tone
        if provider == "gemini" and model:
            provider_options["model"] = model
        if provider == "openrouter":
            if model:
                provider_options["model"] = model
            if base_url:
                provider_options["base_url"] = base_url
            if response_format:
                provider_options["response_format"] = response_format
        selected = get_provider(provider, **provider_options)
        request_text = text
        if provider in ("gemini", "openrouter", "mms") and args.bridge == "respell":
            from zolai_tts.frontend.bridge import ZOLAI_LANGUAGE_CODES, respell

            if language in ZOLAI_LANGUAGE_CODES:
                request_text = respell(text)
        result = selected.synthesize(request_text, voice, Path(out))
        print(
            json.dumps(
                {
                    "provider": result.provider,
                    "voice": result.voice,
                    "out_path": str(result.out_path),
                    "metadata": result.metadata,
                },
                ensure_ascii=False,
                sort_keys=True,
            )
        )
        return 0
    except (OSError, ValueError, ProviderError) as exc:
        print(f"zolai-tts-synth: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
