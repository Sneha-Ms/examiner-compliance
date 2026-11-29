"""Output validator: 11 headings in order, tags, citations, forbidden wording, Human Review YES."""

from examiner.agent import response as r

ALLOWED = {"POL-REM-005 v1.3 §4"}


def _valid():
    sections = {h: ["[FACT] something."] for h in r.HEADINGS}
    sections["Recommended Compliance Follow-Up:"] = ["[RECOMMENDATION] Escalate EXC-10025 [POL-REM-005 v1.3 §4]."]
    sections["Highest-Risk Exceptions:"] = ["[MODEL OUTPUT] 1. EXC-10025: risk score 67.6, High band."]
    return r.render(sections)


def test_render_has_the_11_headings_in_order():
    text = _valid()
    assert [h for h, _ in r.parse_sections(text)] == r.HEADINGS
    assert len(r.HEADINGS) == 11
    assert "Human Review Required: YES" in text
    assert r.validate_response(text, ALLOWED) == []


def test_missing_or_reordered_heading_is_rejected():
    text = _valid()
    assert r.validate_response(text.replace("Evidence Summary:", "Evidence:"), ALLOWED)
    lines = text.split("\n\n")
    lines[1], lines[2] = lines[2], lines[1]
    assert r.validate_response("\n\n".join(lines), ALLOWED)
    assert r.validate_response("Intro text\n\n" + text, ALLOWED)


def test_untagged_bullet_or_loose_text_is_rejected():
    assert r.validate_response(_valid().replace("- [FACT] something.", "- something.", 1), ALLOWED)
    assert r.validate_response(_valid().replace("- [FACT] something.", "free text", 1), ALLOWED)


def test_human_review_must_be_yes():
    text = _valid().replace("Human Review Required: YES", "Human Review Required: NO")
    assert any("not YES" in p for p in r.validate_response(text, ALLOWED))
    fixed = r.set_human_review(text, ["[FACT] reviewer needed."])
    assert r.validate_response(fixed, ALLOWED) == [] and "Human Review Required: YES" in fixed


def test_forbidden_wording_and_bad_citations():
    text = _valid().replace("[FACT] something.", "[FACT] We have closed ISS-301.", 1)
    assert any("forbidden" in p for p in r.validate_response(text, ALLOWED))
    text = _valid().replace("[POL-REM-005 v1.3 §4]", "[POL-REM-005 v1.3 §9]")
    assert any("not in the retrieved" in p for p in r.validate_response(text, ALLOWED))


def test_ids_cannot_be_invented_or_dropped():
    text = _valid()
    assert r.validate_response(text, ALLOWED, known_ids={"EXC-10025", "POL-REM-005"}) == []
    assert r.validate_response(text, ALLOWED, known_ids={"POL-REM-005"})             # EXC-10025 unknown
    assert r.validate_response(text, ALLOWED, required_ids={"EXC-10025", "ISS-301"})  # ISS-301 dropped


def test_email_is_rejected():
    text = _valid().replace("[FACT] something.", "[FACT] mail a.b@bank.example", 1)
    assert any("email" in p for p in r.validate_response(text, ALLOWED))


def test_section_text():
    assert r.section_text(_valid(), "Highest-Risk Exceptions:").startswith("- [MODEL OUTPUT] 1. EXC-10025")
