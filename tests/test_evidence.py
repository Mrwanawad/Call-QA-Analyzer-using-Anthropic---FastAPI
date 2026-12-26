from app.evidence import excerpt_in_transcript, find_span

TRANSCRIPT = (
    "Agent: Records department, what do you need?\n"
    "Caller: Hi, I'm calling to request my medical records.\n"
    "Agent: Nah, we have your name, that's enough.  I'll fax it over today."
)


def test_verbatim_quote_is_verified():
    assert excerpt_in_transcript("Nah, we have your name, that's enough.", TRANSCRIPT)


def test_tolerates_case_whitespace_curly_quotes_and_speaker_label():
    assert excerpt_in_transcript("Agent: nah, we have your name, that’s   enough", TRANSCRIPT)


def test_ellipsis_joined_fragments_must_each_appear_in_order():
    assert excerpt_in_transcript("what do you need? ... I'll fax it over today", TRANSCRIPT)
    assert not excerpt_in_transcript("I'll fax it over today ... what do you need?", TRANSCRIPT)


def test_paraphrase_or_invented_quote_is_rejected():
    assert not excerpt_in_transcript("We don't need to verify your identity.", TRANSCRIPT)
    assert not excerpt_in_transcript("", TRANSCRIPT)
    assert not excerpt_in_transcript("...", TRANSCRIPT)


def test_find_span_points_at_original_text():
    start, end = find_span("that's enough. I'll fax", TRANSCRIPT)
    assert TRANSCRIPT[start:end] == "that's enough.  I'll fax"
    assert find_span("not in the call", TRANSCRIPT) is None
