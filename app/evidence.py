"""Check that a quoted excerpt really appears in the transcript.

Used by the API (each flag gets `excerpt_verified`) and by the eval (hallucinated-quote rate).
Matching ignores case, runs of whitespace, curly vs straight quotes, dash variants and a
trailing ellipsis/punctuation, because models reformat those. Anything else must match exactly.
"""

from __future__ import annotations

import re

_TRANSLATE = str.maketrans(
    {
        "‘": "'",
        "’": "'",
        "“": '"',
        "”": '"',
        "–": "-",
        "—": "-",
        "…": "...",
    }
)
_WS = re.compile(r"\s+")
_SPEAKER = re.compile(r"^(agent|caller)\s*:\s*", re.IGNORECASE)


def normalize(text: str) -> str:
    text = text.translate(_TRANSLATE).lower()
    return _WS.sub(" ", text).strip()


def excerpt_in_transcript(excerpt: str, transcript: str) -> bool:
    """True if every fragment of the excerpt (split on '...') appears in the transcript, in order."""
    norm_transcript = normalize(transcript)
    norm_excerpt = normalize(excerpt).strip(" \"'")
    if not norm_excerpt:
        return False

    # Models often join two quotes with "..." - each part must be verbatim and in order.
    fragments = [f.strip(" \"'.,;:!?-") for f in norm_excerpt.split("...")]
    fragments = [_SPEAKER.sub("", f) for f in fragments if f.strip(" \"'.,;:!?-")]
    if not fragments:
        return False

    position = 0
    for fragment in fragments:
        found = norm_transcript.find(fragment, position)
        if found == -1:
            return False
        position = found + len(fragment)
    return True


def find_span(excerpt: str, transcript: str) -> tuple[int, int] | None:
    """Best-effort character span of the first excerpt fragment in the ORIGINAL transcript (for UI highlighting)."""
    norm_excerpt = normalize(excerpt).strip(" \"'")
    first = _SPEAKER.sub("", norm_excerpt.split("...")[0].strip(" \"'.,;:!?-"))
    if not first:
        return None
    # Build a regex that tolerates whitespace/quote differences against the original text.
    parts = [re.escape(word) for word in first.split(" ")]
    pattern = r"\s+".join(parts)
    pattern = pattern.replace("'", "['‘’]").replace('"', '["“”]')
    match = re.search(pattern, transcript, flags=re.IGNORECASE)
    return (match.start(), match.end()) if match else None
