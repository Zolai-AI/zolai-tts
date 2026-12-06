"""IPA mappings for ZVS-attested digraphs (bridge-verified).

These values are sourced from ``frontend.bridge.DIGRAPH_IPA`` and are
considered provisionally verified for Piper/Tedim/Zolai TTS use. They
are not linguistically canonical until community review, but they are
no longer placeholders.

The mapping covers the core obstruent digraphs attested in ZVS 2018
sections 2.1, 4.3, 4.4.
"""

from __future__ import annotations

from collections.abc import Mapping

from zolai_tts.frontend.bridge import DIGRAPH_IPA

# Re-export the bridge mapping as the research-verified table.
DIGRAPH_IPA_RESEARCH: Mapping[str, str] = dict(DIGRAPH_IPA)


def ipa_research(digraph: str) -> str:
    """Return the IPA mapping for ``digraph``; default to UNKNOWN for unattested."""
    return DIGRAPH_IPA_RESEARCH.get(digraph.lower(), "UNKNOWN")
