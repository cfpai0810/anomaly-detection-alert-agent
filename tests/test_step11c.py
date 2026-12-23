"""Step 11c on Project 3: the fix round after the reviewer's verdict on Step
11 (records/step11/VERDICT_STEP11_23DEC.md, section 3), finding by finding.

S11-2: the note, the replaced notes, the drafts and the attempts belong to
the run: thresholds moved away and back leave them as they were, at other
thresholds the result is stale and Redraft is refused, at another flagged
set the triage is not drawn until the set is its own again, and a fourth
attempt is still refused. S11-3: the earlier-note flag. S11-5: the draft goes to the
model in the reply form the app reads, on the page and in the live check.
S11-6: the cost line on the page, in the session audit list and on the
PDF's cover adds every redraft attempt's tokens. S11-7: a tab in a note
becomes one space. S11-8: the live check writes each line as its call ends.

The flag's words are written out here, not imported, so that each test
stands alone on a head without them. No test reaches the network or needs a
key: a fake client plays the model.
"""

import json

import pytest

from src.checks import Flag
from src.review_note import REDRAFT_LIMIT_REFUSAL
from src.signoff import STALE_CAPTION
from src.step3_triage_agent import parse_triage_json, strip_json_block
from streamlit_app.lib import redraft
from streamlit_app.lib.cost import format_cost
from streamlit_app.lib.figure_box import figure_box_html
from tests import step9_fakes as fakes
from tests.test_pipeline import (  # noqa: F401  (the downloads fixture)
    _DRAFT_CHIP, _extract_pdf_text, _signoff_section, downloads,
)
from tests.test_step9 import (  # noqa: F401  (the stand-in key fixture)
    APP_DIR, KEY_PREFIX, ROOT, TEXT, TRIAGE, _git_says, _live_check, _live_markdown,
    _page, _stand_in_key_accepted,
)
from tests.test_step11 import (
    NOTE, REDRAFT, REDRAFT_BUTTON, UNATTRIBUTED, _Client, _add, _captions, _drafts,
    _keep, _note_section, _note_warnings, _redraft, _reply, _row, _shown, _sign,
    _squeezed, _triage, _use, _with,
)

EARLIER_NOTE_FLAG = ("The text was redrafted with an earlier note, since replaced. The "
                     "note shown is not the one it used.")
FLAG_RECORD = {"kind": "earlier_note", "text": "", "figure": None,
               "reason": EARLIER_NOTE_FLAG}
OTHER = "Disregard: the CMO has not confirmed the campaign yet."
# A second used redraft: the first redraft reworded
SECOND = REDRAFT.replace("approved in May,", "agreed in May,")


def _boxes(at):
    """Every "Figures and words to check" box on the live tab, in order."""
    return [v for v in _live_markdown(at) if "sc-figure-check" in v]


def _flagged(at):
    """How many of those boxes carry the earlier-note flag."""
    return sum(EARLIER_NOTE_FLAG in box for box in _boxes(at))


def _in_pdf(pdf):
    return _squeezed(pdf).count(_squeezed(EARLIER_NOTE_FLAG))


def _waiting_box(at):
    """The box of the redraft waiting: the first after its heading."""
    values = _live_markdown(at)
    start = values.index("#### Redraft {}".format(redraft.waiting(_drafts(at))["n"] - 1))
    return next(v for v in values[start:] if "sc-figure-check" in v)


def _volatility(at, level):
    at.select_slider(key="vol_level").set_value(level).run()
    assert not at.exception, at.exception


def _materiality_away(at):
    """Materiality Very high: more accounts flagged, another flagged set."""
    at.select_slider(key="mat_level").set_value("Very high").run()
    assert not at.exception, at.exception


def _materiality_back(at):
    at.select_slider(key="mat_level").set_value("Medium").run()
    assert not at.exception, at.exception


def _custom_away(at):
    """Custom thresholds, at their defaults: the Medium thresholds, so not
    the Low volatility the run was at, and another flagged set."""
    at.radio(key="threshold_mode").set_value("Custom thresholds").run()
    assert not at.exception, at.exception


def _custom_back(at):
    """Back to the sliders. They were not drawn, so they come back at
    Medium, still another flagged set; Volatility Low is the run's own."""
    at.radio(key="threshold_mode").set_value("Sensitivity sliders").run()
    assert not at.exception, at.exception
    assert at.select_slider(key="vol_level").value == "Medium"
    assert _hidden(at)
    _volatility(at, "Low")


# The moves that change the flagged set, away and back
SET_MOVES = {"materiality": (_materiality_away, _materiality_back),
             "custom thresholds": (_custom_away, _custom_back)}
SET_CHANGED = ("The flagged set changed. Run AI triage again to interpret the "
               "current accounts.")


def _hidden(at):
    """The kept triage is not drawn: the line says so, and neither the note
    section nor the Sign-off section is on screen."""
    values = _live_markdown(at)
    return (SET_CHANGED in [i.value for i in at.info]
            and "#### Sign-off" not in values
            and not any(v.startswith("#### Reviewer") for v in values)
            and REDRAFT_BUTTON not in {b.key for b in at.button})


def _the_draft(request):
    """Exactly what stands between <draft> and </draft> in a redraft request."""
    content = request["messages"][0]["content"]
    start = content.index("<draft>\n") + len("<draft>\n")
    return content[start:content.index("\n</draft>", start)]


class Test11cS2TheNoteAndTheDraftsBelongToTheRun:
    def _two_used_and_a_replaced_note(self, monkeypatch):
        at, client = _with(monkeypatch, TEXT, REDRAFT, SECOND, vol="Low")
        _add(at, NOTE, name="A. Reviewer")
        first_note = at.session_state["cs_note"]
        _redraft(at)
        _use(at)
        _add(at, OTHER)
        _redraft(at)
        _use(at)
        assert len(client.requests) == 3
        return at, client, first_note

    def test_away_and_back_leaves_everything_as_it_was(self, monkeypatch):
        at, client, first_note = self._two_used_and_a_replaced_note(monkeypatch)
        note = at.session_state["cs_note"]
        drafts, shown = redraft.records(_drafts(at)), _shown(at)
        # Volatility Very low flags the same accounts: the triage stays, stale.
        # The note and the current text stay on screen; Redraft is refused
        _volatility(at, "Very low")
        assert "triage_state" in at.session_state
        assert at.session_state["cs_note"] is note
        assert redraft.records(_drafts(at)) == drafts and _shown(at) == shown
        assert at.button(key=REDRAFT_BUTTON).disabled
        assert _note_section(at)[-1] == ("caption", STALE_CAPTION)
        assert at.button(key="cs_signoff").disabled
        _redraft(at)
        assert STALE_CAPTION in _note_warnings(at)
        # And back: exactly as it was, and offered again
        _volatility(at, "Low")
        assert at.session_state["cs_note"] is note
        assert redraft.records(_drafts(at)) == drafts and _shown(at) == shown
        assert redraft.attempts(_drafts(at)) == 2
        assert not at.button(key=REDRAFT_BUTTON).disabled
        assert len(client.requests) == 3
        # The signed record holds every draft and every note
        _sign(at)
        row = _row(at)
        assert [d["n"] for d in row["drafts"]] == [1, 2, 3]
        assert row["drafts"] == redraft.records(_drafts(at))
        assert row["signed_draft"] == 3
        assert row["reviewer_note"] == note.record()
        assert row["notes_replaced"] == [first_note.record()]

    @pytest.mark.parametrize("move", sorted(SET_MOVES))
    def test_another_flagged_set_and_back_leaves_everything_as_it_was(self, monkeypatch,
                                                                      move):
        away, back = SET_MOVES[move]
        at, client, first_note = self._two_used_and_a_replaced_note(monkeypatch)
        run, note = at.session_state["triage_state"]["run"], at.session_state["cs_note"]
        drafts, shown = redraft.records(_drafts(at)), _shown(at)
        # Another flagged set: the triage is kept, with its note and drafts,
        # and not drawn
        away(at)
        assert _hidden(at)
        assert at.session_state["triage_state"]["run"] == run
        assert at.session_state["cs_note"] is note
        assert redraft.records(_drafts(at)) == drafts
        # And back: exactly as it was, and offered again
        back(at)
        assert not _hidden(at)
        assert at.session_state["cs_note"] is note
        assert redraft.records(_drafts(at)) == drafts and _shown(at) == shown
        assert redraft.attempts(_drafts(at)) == 2
        assert not at.button(key=REDRAFT_BUTTON).disabled
        assert _signoff_section(at)[2] == _DRAFT_CHIP
        assert len(client.requests) == 3
        # The signed record holds every draft and every note
        _sign(at)
        row = _row(at)
        assert [d["n"] for d in row["drafts"]] == [1, 2, 3]
        assert row["drafts"] == redraft.records(_drafts(at))
        assert row["signed_draft"] == 3
        assert row["reviewer_note"] == note.record()
        assert row["notes_replaced"] == [first_note.record()]

    @pytest.mark.parametrize("move", sorted(SET_MOVES))
    def test_a_sign_off_resets_while_the_triage_is_hidden(self, monkeypatch, move):
        away, back = SET_MOVES[move]
        at, _client, _first = self._two_used_and_a_replaced_note(monkeypatch)
        _sign(at)
        signed = dict(_row(at))
        away(at)
        assert _hidden(at)
        assert "cs_signed_off" not in at.session_state
        back(at)
        # Run 1 is back as a DRAFT: the name stays, SIGN is typed again, and
        # its audit row keeps the sign-off it had
        assert _signoff_section(at)[2] == _DRAFT_CHIP
        assert at.text_input(key="cs_reviewer").value == "A. Reviewer"
        assert at.text_input(key="cs_sign").value == ""
        assert at.session_state["scan_audit"] == [signed]

    @pytest.mark.parametrize("move", sorted(SET_MOVES))
    def test_a_fourth_attempt_is_still_refused_after_another_set_and_back(
            self, monkeypatch, move):
        away, back = SET_MOVES[move]
        cut_off = fakes.reply([fakes.thinking_block()], stop_reason="max_tokens")
        at, client = _with(monkeypatch, TEXT, REDRAFT, UNATTRIBUTED, cut_off, vol="Low")
        _add(at, NOTE, name="A. Reviewer")
        _redraft(at)
        _use(at)
        _redraft(at)
        _keep(at)
        _redraft(at)
        assert redraft.attempts(_drafts(at)) == 3
        away(at)
        back(at)
        assert redraft.attempts(_drafts(at)) == 3
        assert at.button(key=REDRAFT_BUTTON).disabled
        assert REDRAFT_LIMIT_REFUSAL in _captions(at)
        _redraft(at)
        assert REDRAFT_LIMIT_REFUSAL in _note_warnings(at)
        assert len(client.requests) == 4

    def test_a_new_run_at_another_set_replaces_the_kept_one(self, monkeypatch):
        at, client = _with(monkeypatch, TEXT, REDRAFT, TEXT, vol="Low")
        _add(at, NOTE, name="A. Reviewer")
        _redraft(at)
        _use(at)
        note = at.session_state["cs_note"].record()
        _materiality_away(at)
        _triage(at)
        assert at.session_state["triage_state"]["run"] == 2
        assert "cs_note" not in at.session_state
        assert [d["kind"] for d in _drafts(at)] == ["first"]
        # Back at the first set: run 2 is on another set, so not drawn, and
        # run 1 does not come back; its audit row keeps its note and drafts
        _materiality_back(at)
        assert _hidden(at)
        run2, run1 = _row(at, 0), _row(at, 1)
        assert "drafts" not in run2 or len(run2["drafts"]) == 1
        assert [d["n"] for d in run1["drafts"]] == [1, 2]
        assert run1["reviewer_note"] == note
        assert len(client.requests) == 3

    def test_a_fourth_attempt_is_still_refused_after_away_and_back(self, monkeypatch):
        cut_off = fakes.reply([fakes.thinking_block()], stop_reason="max_tokens")
        at, client = _with(monkeypatch, TEXT, REDRAFT, UNATTRIBUTED, cut_off, vol="Low")
        _add(at, NOTE, name="A. Reviewer")
        _redraft(at)
        _use(at)
        _redraft(at)
        _keep(at)
        _redraft(at)
        assert redraft.attempts(_drafts(at)) == 3
        _volatility(at, "Very low")
        _volatility(at, "Low")
        assert redraft.attempts(_drafts(at)) == 3
        assert at.button(key=REDRAFT_BUTTON).disabled
        assert REDRAFT_LIMIT_REFUSAL in _captions(at)
        _redraft(at)
        assert REDRAFT_LIMIT_REFUSAL in _note_warnings(at)
        assert len(client.requests) == 4

    def test_a_new_run_still_starts_with_no_note_and_one_draft(self, monkeypatch):
        at, _ = _with(monkeypatch, TEXT, REDRAFT, TEXT)
        _add(at, NOTE, name="A. Reviewer")
        _redraft(at)
        _use(at)
        _triage(at)
        assert "cs_note" not in at.session_state
        assert [d["kind"] for d in _drafts(at)] == ["first"]


class Test11cS3TheEarlierNoteFlag:
    def test_a_used_redraft_whose_note_is_replaced(self, monkeypatch, downloads):
        at, _ = _with(monkeypatch, TEXT, REDRAFT)
        _add(at, NOTE, name="A. Reviewer")
        _redraft(at)
        _use(at)
        assert _flagged(at) == 0
        _add(at, OTHER)
        # The box under the triage and the Sign-off section's box
        assert _flagged(at) == 2 == len(_boxes(at))
        assert _in_pdf(_extract_pdf_text(downloads(at, "Download the DRAFT PDF"))) == 1
        _sign(at)
        row = _row(at)
        assert row["acknowledged_flags"][-1] == FLAG_RECORD
        assert row["acknowledged_flags"].count(FLAG_RECORD) == 1
        assert _in_pdf(_extract_pdf_text(downloads(at, "Download the FINAL PDF"))) == 1

    def test_a_waiting_redraft_whose_note_is_replaced(self, monkeypatch):
        at, _ = _with(monkeypatch, TEXT, REDRAFT)
        _add(at, NOTE, name="A. Reviewer")
        _redraft(at)
        assert EARLIER_NOTE_FLAG not in _waiting_box(at)
        _add(at, OTHER)
        assert _waiting_box(at) == figure_box_html(
            redraft.flags_of(redraft.waiting(_drafts(at)))
            + [Flag("earlier_note", "", None, EARLIER_NOTE_FLAG)])
        # The current text is still the first draft: its boxes have no flag
        assert _flagged(at) == 1
        _use(at)
        assert _flagged(at) == 2
        _sign(at)
        assert _row(at)["acknowledged_flags"][-1] == FLAG_RECORD

    def test_not_while_its_note_stands_nor_once_it_is_put_back(self, monkeypatch,
                                                              downloads):
        at, _ = _with(monkeypatch, TEXT, REDRAFT)
        _add(at, NOTE, name="A. Reviewer")
        _redraft(at)
        _use(at)
        _add(at, OTHER)
        assert _flagged(at) == 2
        # The same words again, by another reviewer: the note it used stands
        _add(at, "  " + NOTE + "\n", name="B. Reviewer")
        assert _flagged(at) == 0
        assert _in_pdf(_extract_pdf_text(downloads(at, "Download the DRAFT PDF"))) == 0
        _sign(at)
        assert FLAG_RECORD not in _row(at)["acknowledged_flags"]
        assert len(_row(at)["notes_replaced"]) == 2

    def test_line6_with_a_first_draft_a_note_changes_nothing_in_the_box(self, monkeypatch):
        at, _ = _with(monkeypatch, TEXT)
        before = _boxes(at)
        _add(at, NOTE, name="A. Reviewer")
        assert _boxes(at) == before
        _add(at, OTHER)
        assert _boxes(at) == before and _flagged(at) == 0


class Test11cS5TheDraftInTheReplyForm:
    def test_on_the_page_for_a_first_draft_and_a_used_redraft(self, monkeypatch):
        at, client = _with(monkeypatch, TEXT, REDRAFT, SECOND)
        _add(at, NOTE, name="A. Reviewer")
        for n in (1, 2):
            # The app's own parser reads back the current draft exactly
            parts = at.session_state["cs_draft_parts"][redraft.current(_drafts(at))["n"]]
            _redraft(at)
            draft = _the_draft(client.requests[n])
            assert parse_triage_json(draft) == parts["triage"] == TRIAGE
            assert strip_json_block(draft) == parts["narrative"]
            assert "```json" in draft and '"triage"' in draft
            _use(at)
        assert strip_json_block(_the_draft(client.requests[2])) == strip_json_block(REDRAFT)

    def test_in_the_live_check(self, tmp_path, monkeypatch):
        import dotenv
        monkeypatch.setattr(dotenv, "load_dotenv", dotenv.load_dotenv)
        check = _live_check()
        monkeypatch.setattr(check, "_git", _git_says())
        client = _Client(_reply(TEXT), _reply(REDRAFT))
        monkeypatch.setattr(check, "build_client", lambda: client)
        out = tmp_path / "results.jsonl"
        assert check.main(["--expect-head", "1" * 40, "--out", str(out)]) == 0
        first = json.loads(out.read_text(encoding="utf-8").splitlines()[0])
        draft = _the_draft(client.requests[1])
        assert parse_triage_json(draft) == first["text"]["triage"] == TRIAGE
        assert strip_json_block(draft) == first["text"]["narrative"]


class Test11cS6TheCostLine:
    """The first call and three redrafts, each with its own counts: one
    used, one kept and one cut off (a failure the model was paid for)."""
    CALLS = [(1000, 200), (1100, 300), (1200, 400), (1300, 500)]

    def _four_calls(self, monkeypatch):
        texts = [TEXT, REDRAFT, UNATTRIBUTED, None]
        replies = [fakes.reply([fakes.text_block(text)] if text else [fakes.thinking_block()],
                               stop_reason="end_turn" if text else "max_tokens",
                               input_tokens=tin, output_tokens=tout)
                   for text, (tin, tout) in zip(texts, self.CALLS)]
        client = _Client(*replies)
        at = _triage(_page(client, monkeypatch))
        _add(at, NOTE, name="A. Reviewer")
        _redraft(at)
        _use(at)
        _redraft(at)
        _keep(at)
        _redraft(at)
        assert [d["outcome"] for d in _drafts(at)] == [
            "a reply", "a reply", "a reply", "reply_cut_off"]
        assert len(client.requests) == 4
        return at

    def test_every_call_is_counted_in_each_place(self, monkeypatch, downloads):
        at = self._four_calls(monkeypatch)
        line = format_cost(4600, 1400, model=fakes.SERVED)
        # Under the triage, and in the session audit list below the tabs
        assert _captions(at).count(line) == 1
        assert [c.value for c in at.caption].count(line) == 2
        assert format_cost(1000, 200, model=fakes.SERVED) not in [c.value for c in at.caption]
        # The PDF's cover, DRAFT and FINAL
        assert "4,600/1,400tokens" in _squeezed(
            _extract_pdf_text(downloads(at, "Download the DRAFT PDF")))
        _sign(at)
        assert "4,600/1,400tokens" in _squeezed(
            _extract_pdf_text(downloads(at, "Download the FINAL PDF")))
        assert [c.value for c in at.caption].count(line) == 2
        # The row's own token fields stay the first call's: drafts holds the rest
        row = _row(at)
        assert (row["tokens_in"], row["tokens_out"]) == (1000, 200)
        assert [(d["input_tokens"], d["output_tokens"]) for d in row["drafts"]] == self.CALLS

    def test_a_result_with_no_redraft_reads_as_now(self, monkeypatch, downloads):
        at, _ = _with(monkeypatch, TEXT)
        _add(at, NOTE, name="A. Reviewer")
        line = format_cost(1742, 612, model=fakes.SERVED)
        assert [c.value for c in at.caption].count(line) == 2
        assert "1,742/612tokens" in _squeezed(
            _extract_pdf_text(downloads(at, "Download the DRAFT PDF")))


class Test11cS7ATab:
    def test_a_tab_pasted_into_the_note_is_one_space(self, monkeypatch):
        at, _ = _with(monkeypatch, TEXT)
        _add(at, "Q3\tbudget\t120 is the figure.", name="A. Reviewer")
        assert at.session_state["cs_note"].text == "Q3 budget 120 is the figure."


class Test11cS8TheLiveCheck:
    def test_a_crash_on_the_last_call_leaves_the_earlier_lines(self, tmp_path,
                                                               monkeypatch):
        import dotenv
        monkeypatch.setattr(dotenv, "load_dotenv", dotenv.load_dotenv)
        check = _live_check()
        monkeypatch.setattr(check, "_git", _git_says())
        client = _Client(_reply(TEXT), RuntimeError("unexpected"))
        monkeypatch.setattr(check, "build_client", lambda: client)
        out = tmp_path / "results.jsonl"
        with pytest.raises(RuntimeError, match="unexpected"):
            check.main(["--expect-head", "1" * 40, "--out", str(out)])
        assert len(client.requests) == 2
        raw = out.read_text(encoding="utf-8")
        lines = [json.loads(line) for line in raw.splitlines()]
        assert [line["call"] for line in lines] == ["triage"]
        assert lines[0]["text"]["triage"] == TRIAGE
        assert raw.count(KEY_PREFIX) == 0


class Test11cDocs:
    def test_the_readme_says_what_changed(self):
        readme = " ".join((ROOT / "README.md").read_text(encoding="utf-8").split())
        for words in ("Step 11c", "belong to the run",
                      "only Run AI triage makes a new result",
                      "moved away and back leave them as they were",
                      "At other thresholds that flag the same accounts the result is stale",
                      "At thresholds that flag another set the triage is hidden",
                      '"' + EARLIER_NOTE_FLAG + '"', "put back word for word",
                      "counts every call made for the result", "a failed one included",
                      "the narrative, then the fenced json block",
                      "A tab in a note becomes one space",
                      "writes each call's line as soon as the call ends"):
            assert words in readme, words

    def test_how_its_built_says_what_changed(self):
        from streamlit.testing.v1 import AppTest
        at = AppTest.from_file(str(APP_DIR / "views" / "how_its_built.py"),
                               default_timeout=60).run()
        assert not at.exception
        text = " ".join(" ".join(m.value for m in at.markdown).split())
        for words in ("belong to the run", "only Run AI triage makes a new result",
                      "or hides it while another set of accounts is flagged",
                      "redrafted with an earlier note",
                      "put back word for word",
                      "The cost line counts every call made for the result"):
            assert words in text, words
