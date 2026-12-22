"""Step 11 on Project 3: the reviewer's note on the live triage of the
Close scan page, line by line (the brief's section 6).

Stage 1, the note: the section under the triage and its box; the refusals
and the cleaning on the page; the saved note with its line; the sign-off
record (reviewer_note, signed_note_sha256, notes_replaced); a note clears
nothing; the note in the DRAFT and the FINAL PDF, once; read only after
sign-off; a new result has no note.

No test reaches the network or needs a key: a fake client plays the model.
"""

import hashlib

from src import lineage
from src.review_note import (
    NOTE_EMPTY_REFUSAL, NOTE_HEADING, NOTE_LIMIT, NOTE_MEANS, NOTE_NAME_REFUSAL,
    NOTE_SIGNED_REFUSAL, clean_note,
)
from src.signoff import when_text
from streamlit_app.lib.figure_box import figure_box_html
from streamlit_app.lib.note_box import note_html
from tests import step9_fakes as fakes
from tests.test_pipeline import (  # noqa: F401  (fixtures and helpers)
    _extract_pdf_text, _signoff_section, downloads,
)
from tests.test_step9 import (  # noqa: F401  (the stand-in key fixture)
    ROOT, SEEDED, TEXT, _live, _live_markdown, _stand_in_key_accepted,
)

# The shared parts, the same bytes in all five projects (section 2)
SHARED = {
    "src/review_note.py":
        "0928d09a595311a625f48fc05a2d217dd31486831ff66c8c566b5b3bc86c9629",
    "tests/test_review_note.py":
        "b2fc1e7fbb597ed82eae8f2a0832a380c01b65b1d9751b9a15de385ed2485a3d",
    "src/lineage.py":
        "b3af93b4a8d261c982bc81f8d18db9fda561811609c445af54d0a0d94958f599",
    "streamlit_app/lib/note_box.py":
        "667b6f5cab32e1dcac8d3ca1a060ffefc20744d3d30ea4c0309c4154fffd67b7",
}
NOTE = ("The Marketing Spend jump is the June trade-show campaign the CMO approved "
        "in May. P&L impact is one-off.")
HEADING = "#### " + NOTE_HEADING
REFUSALS = (NOTE_NAME_REFUSAL, NOTE_EMPTY_REFUSAL, NOTE_SIGNED_REFUSAL)
NOTE_BOX, NOTE_BUTTON = "cs_note_text", "cs_add_note"
EMPTY_SECTION = [("markdown", HEADING), ("markdown", NOTE_MEANS),
                 ("text_area", "Note"), ("button", "Add note")]


def _triage(at):
    at.button(key="run_triage").click().run()
    assert not at.exception, at.exception
    return at


def _name(at, name):
    at.text_input(key="cs_reviewer").input(name).run()


def _add(at, text, name=None):
    """Writes the note (set_value, so a note over the limit still reaches the
    page) and presses Add note."""
    if name is not None:
        _name(at, name)
    at.text_area(key=NOTE_BOX).set_value(text).run()
    at.button(key=NOTE_BUTTON).click().run()
    assert not at.exception, at.exception


def _sign(at, name=None):
    if name is not None:
        _name(at, name)
    at.text_input(key="cs_sign").input("SIGN").run()
    at.button(key="cs_signoff").click().run()
    assert not at.exception, at.exception


def _note_section(at):
    """The Reviewer's note section in "Run it yourself", from its heading to
    the CSV download, as (element type, text) pairs."""
    found, inside = [], False
    for node in at.tabs[1].children.values():
        value = getattr(node, "value", None)
        if node.type == "markdown" and value == HEADING:
            inside = True
        elif inside and (node.type == "download_button" or (
                node.type == "markdown" and (value == "---" or value.startswith("#### ")))):
            break
        if inside:
            found.append((node.type, node.label if node.type in (
                "text_area", "button") else value))
    return found


def _note_refusals(at):
    return [w.value for w in at.tabs[1].warning if w.value in REFUSALS]


def _squeezed(text):
    return "".join(text.split())


def _row(at, n=0):
    return at.session_state["scan_audit"][n]


class Test11Shared:
    def test_line1_the_shared_files_are_the_series_bytes(self):
        for rel, sha in SHARED.items():
            assert hashlib.sha256((ROOT / rel).read_bytes()).hexdigest() == sha, rel


class Test11Stage1TheNote:
    def test_the_section_sits_between_the_box_and_signoff(self, monkeypatch):
        at, _ = _live(fakes.reply([fakes.text_block(SEEDED)]), monkeypatch)
        values = _live_markdown(at)
        flags = at.session_state["triage_state"]["figure_flags"]
        assert flags
        assert values.index(figure_box_html(flags)) < values.index(HEADING) < values.index(
            "#### Sign-off")
        assert _note_section(at) == EMPTY_SECTION
        (area,) = at.tabs[1].text_area
        assert (area.key, area.max_chars, area.value) == (NOTE_BOX, NOTE_LIMIT, "")
        assert not at.button(key=NOTE_BUTTON).disabled

    def test_line3_the_refusals_on_the_page(self, monkeypatch):
        at, _ = _live(fakes.reply([fakes.text_block(TEXT)]), monkeypatch)
        for name in ("", "\x07\x1b "):
            _add(at, NOTE, name=name)
            assert _note_refusals(at) == [NOTE_NAME_REFUSAL]
            assert "cs_note" not in at.session_state
        for text in ("   \n  ", "\x00\x07\x1b"):
            _add(at, text, name="A. Reviewer")
            assert _note_refusals(at) == [NOTE_EMPTY_REFUSAL]
            assert "cs_note" not in at.session_state
        assert "reviewer_note" not in _row(at) and "notes_replaced" not in _row(at)
        # The refusal shows once, under the button; the next run, the section
        # is as it was
        assert _note_section(at) == EMPTY_SECTION + [("warning", NOTE_EMPTY_REFUSAL)]
        at.run()
        assert _note_section(at) == EMPTY_SECTION

    def test_line3_the_cleaning_on_the_page(self, monkeypatch):
        at, _ = _live(fakes.reply([fakes.text_block(TEXT)]), monkeypatch)
        raw = "  \x07Line one\n\nLine\ttwo \x1b  "
        _add(at, raw, name="A. Reviewer")
        assert at.session_state["cs_note"].text == clean_note(raw) == "Line one\n\nLinetwo"
        assert not _note_refusals(at)
        _add(at, "x" * (NOTE_LIMIT + 1))
        assert at.session_state["cs_note"].text == "x" * NOTE_LIMIT

    def test_line4_a_saved_note_shows_under_the_heading_with_its_line(self, monkeypatch):
        at, _ = _live(fakes.reply([fakes.text_block(TEXT)]), monkeypatch)
        _add(at, NOTE, name="A. Reviewer")
        note = at.session_state["cs_note"]
        assert (note.by, note.text) == ("A. Reviewer", NOTE)
        assert note.line == "Added by A. Reviewer on {}.".format(when_text(note.at))
        assert _note_section(at) == EMPTY_SECTION[:2] + [
            ("markdown", note_html(note))] + EMPTY_SECTION[2:]
        assert "P&amp;L" in note_html(note) and note.line in note_html(note)

    def test_line5_the_record_with_a_note_and_a_replaced_note(self, monkeypatch):
        at, _ = _live(fakes.reply([fakes.text_block(TEXT)]), monkeypatch)
        _add(at, "A first note.", name="A. Reviewer")
        first = at.session_state["cs_note"]
        assert _row(at)["reviewer_note"] == first.record()
        assert _row(at)["notes_replaced"] == []
        _add(at, NOTE)
        note = at.session_state["cs_note"]
        assert _note_section(at)[2] == ("markdown", note_html(note))
        assert _row(at)["notes_replaced"] == [first.record()]
        _sign(at)
        row = _row(at)
        assert row["status"] == "final"
        assert row["reviewer_note"] == note.record() == {
            "text": NOTE, "by": "A. Reviewer", "at": note.at.isoformat(),
            "sha256": lineage.text_sha256(NOTE)}
        assert row["signed_note_sha256"] == lineage.text_sha256(NOTE)
        assert row["notes_replaced"] == [first.record()]
        assert row["signed_text_sha256"] == lineage.text_sha256(
            at.session_state["triage_state"]["signed_text"])

    def test_line5_without_a_note_both_are_null(self, monkeypatch):
        at, _ = _live(fakes.reply([fakes.text_block(TEXT)]), monkeypatch)
        _sign(at, "A. Reviewer")
        row = _row(at)
        assert row["status"] == "final"
        assert row["reviewer_note"] is None and row["signed_note_sha256"] is None
        assert row["notes_replaced"] == []

    def test_line6_a_note_clears_nothing(self, monkeypatch):
        def run(with_note):
            at, _ = _live(fakes.reply([fakes.text_block(SEEDED)]), monkeypatch)
            assert at.session_state["triage_state"]["figure_flags"]
            if with_note:
                _add(at, "This explains the flagged accounts.", name="A. Reviewer")
                assert "cs_note" in at.session_state
            else:
                _name(at, "A. Reviewer")
            section = _signoff_section(at)
            assert "Outstanding before you sign:" in section
            _sign(at)
            row = _row(at)
            return section, row["acknowledged_flags"], row["acknowledged_at_sign_off"]

        without, with_note = run(False), run(True)
        assert with_note == without
        assert without[1] and without[2]

    def test_line7_the_pdf_holds_the_note_once_in_draft_and_final(self, monkeypatch,
                                                                  downloads):
        at, _ = _live(fakes.reply([fakes.text_block(TEXT)]), monkeypatch)
        draft = _extract_pdf_text(downloads(at, "Download the DRAFT PDF"))
        assert NOTE_HEADING.upper() not in draft
        _add(at, NOTE + "\nA second line.", name="Zo\u00eb \u674e")
        note = at.session_state["cs_note"]
        line = "Added by Zo\u00eb ? on {}.".format(when_text(note.at))

        def holds_it_once(pdf):
            # The PDF draws "P&L" in three runs, so the words are compared
            # without their spaces
            pdf = _squeezed(pdf)
            heading, said, line_ = (_squeezed(part) for part in (
                NOTE_HEADING.upper(), note.text, line))
            for part in (heading, said, line_):
                assert pdf.count(part) == 1, part
            assert (pdf.index("AITRIAGEASSESSMENT") < pdf.index(heading)
                    < pdf.index(said) < pdf.index(line_)
                    < pdf.index("FIGURESANDWORDSTOCHECK"))

        draft = _extract_pdf_text(downloads(at, "Download the DRAFT PDF"))
        assert "DRAFT: not signed off" in draft
        holds_it_once(draft)
        _sign(at)
        final = _extract_pdf_text(downloads(at, "Download the FINAL PDF"))
        assert "FINAL: signed off by Zo\u00eb ?" in final
        holds_it_once(final)

    def test_line8_after_signoff_the_note_cannot_change(self, monkeypatch):
        at, _ = _live(fakes.reply([fakes.text_block(TEXT)]), monkeypatch)
        _add(at, NOTE, name="A. Reviewer")
        note = at.session_state["cs_note"]
        _sign(at)
        assert _note_section(at) == [
            ("markdown", HEADING), ("markdown", NOTE_MEANS), ("markdown", note_html(note)),
            ("button", "Add note"), ("caption", NOTE_SIGNED_REFUSAL)]
        assert not at.tabs[1].text_area
        assert at.button(key=NOTE_BUTTON).disabled
        at.button(key=NOTE_BUTTON).click().run()
        assert not at.exception
        assert _note_refusals(at) == [NOTE_SIGNED_REFUSAL]
        assert at.session_state["cs_note"] is note
        assert _row(at)["reviewer_note"] == note.record()
        assert _row(at)["notes_replaced"] == []

    def test_line9_a_new_result_has_no_note(self, monkeypatch):
        at, _ = _live(fakes.reply([fakes.text_block(TEXT)]), monkeypatch)
        _add(at, NOTE, name="A. Reviewer")
        note = at.session_state["cs_note"]
        _triage(at)
        assert "cs_note" not in at.session_state
        assert _note_section(at) == EMPTY_SECTION
        assert at.text_area(key=NOTE_BOX).value == ""
        assert at.text_input(key="cs_reviewer").value == "A. Reviewer"
        new, old = at.session_state["scan_audit"]
        assert "reviewer_note" not in new
        assert old["reviewer_note"] == note.record()


class TestEverything:
    def test_no_key_prefix_in_this_file(self):
        prefix = "-".join(("sk", "ant"))
        assert prefix not in (ROOT / "tests" / "test_step11.py").read_text(encoding="utf-8")
