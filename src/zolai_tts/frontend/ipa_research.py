"""IPA mappings for ZVS-attested digraphs (research scaffold).

The research table is UNKNOWN-by-default: no literal IPA symbols are
asserted here until a linguist verifies them. Values are not sourced from
``frontend.bridge.DIGRAPH_IPA`` (which holds provisionally verified IPA
for synthesis); this module intentionally keeps every attested digraph at
``UNKNOWN`` pending community review.

The mapping covers the core obstruent digraphs attested in ZVS 2018
sections 2.1, 4.3, 4.4.
"""

from __future__ import annotations

from collections.abc import Mapping

#: Sentinel for digraphs whose IPA value has not been linguistically verified.
UNKNOWN = "UNKNOWN"

#: Attested ZVS digraphs, each mapped to UNKNOWN until verified.
#: Keys mirror ``frontend.g2p.DIGRAPHS`` (th, kh, gh, ng, ch, ph, bh).
DIGRAPH_IPA_RESEARCH: Mapping[str, str] = {
    digraph: UNKNOWN
    for digraph in ("th", "kh", "gh", "ng", "ch", "ph", "bh")
}


def ipa_research(digraph: str) -> str:
    """Return the IPA mapping for ``digraph``; default to UNKNOWN for unattested."""
    return DIGRAPH_IPA_RESEARCH.get(digraph.lower(), UNKNOWN)
