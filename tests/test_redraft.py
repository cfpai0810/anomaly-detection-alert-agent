"""Step 11: streamlit_app/lib/redraft.py, the redraft with the reviewer's
note, the same bytes in every project of the series, with this file.

The request (the app's own prompts, a blank line, REDRAFT_RULE and the
blocks), the entries of the drafts and their fields, the choice, the
refusals in their order, the limit, failures, the attribution flag as one
more flag, and the drafts the PDF lists as not signed. No test reaches the
network: a fake client plays the model.

Step 11c: the earlier-note flag among the flags shown, and the redrafts'
tokens, each read through the module so that each test stands alone.
"""

import hashlib
import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from config import EFFORT, MODEL
from src import lineage, review_note
from src.checks import Flag
from src.review_note import (
    ATTRIBUTION_FLAG, MAX_REDRAFTS, NOTE_SIGNED_REFUSAL, REDRAFT_LIMIT_REFUSAL,
    REDRAFT_NEEDS_NOTE, REDRAFT_RULE, Note, prompt_blocks,
)
from src.signoff import STALE_CAPTION
from streamlit_app.lib import redraft

AT = datetime(2026, 12, 22, 9, 30, tzinfo=timezone.utc)
NOTE = Note("A. Reviewer", "The overspend is the prototype build the board approved.", AT)
SYSTEM, USER = "The app's system prompt.", "The app's user prompt."
FIRST_TEXT = "The first draft."
ATTRIBUTED = "The reviewer notes that the overspend is the approved prototype build."
FIELDS = ["n", "kind", "parent_sha256", "note_sha256", "text", "text_sha256",
          "figure_check", "attribution", "prompt_sha256", "model_asked", "model_served",
          "input_tokens", "output_tokens", "seconds", "outcome", "chosen"]
FLAG = {"kind": "numeric", "text": "EUR 40,000", "figure": None,
        "reason": "'EUR 40,000' matches no figure."}


def _sha(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _reply(text, stop_reason="end_turn"):
    return SimpleNamespace(
        content=[SimpleNamespace(type="text", text=text)] if text else [],
        stop_reason=stop_reason, model="served-model",
        usage=SimpleNamespace(input_tokens=1200, output_tokens=340))


class _Client:
    def __init__(self, outcome):
        self.messages = self
        self.requests = []
        self.outcome = outcome

    def create(self, **kwargs):
        self.requests.append(kwargs)
        if isinstance(self.outcome, BaseException):
            raise self.outcome
        return self.outcome


def _first():
    return redraft.first_draft(FIRST_TEXT, [], system=SYSTEM, user=USER,
                               model_asked=MODEL, model_served="served-model",
                               input_tokens=1000, output_tokens=300, seconds=12.3)


def _asked(text=ATTRIBUTED, drafts=None):
    """A redraft that came to a text, after the drafts given (the first)."""
    drafts = [_first()] if drafts is None else drafts
    system, user, result, seconds = redraft.ask(
        _Client(_reply(text)), SYSTEM, USER, redraft.current(drafts)["text"], NOTE)
    entry = redraft.redraft_entry(
        drafts, parent_text=redraft.current(drafts)["text"], note=NOTE, system=system,
        user=user, result=result, seconds=seconds, text=result.text,
        figure_check=[FLAG])
    drafts.append(entry)
    return drafts


class TestTheRequest:
    def test_the_apps_own_prompts_then_a_blank_line_then_the_rule_and_the_blocks(self):
        system, user = redraft.redraft_prompts(SYSTEM, USER, FIRST_TEXT, NOTE)
        assert system == SYSTEM + "\n\n" + REDRAFT_RULE
        assert user == USER + "\n\n" + prompt_blocks(FIRST_TEXT, NOTE)

    def test_one_call_through_call_model_with_the_model_and_effort(self):
        client = _Client(_reply(ATTRIBUTED))
        system, user, result, seconds = redraft.ask(client, SYSTEM, USER, FIRST_TEXT, NOTE)
        (request,) = client.requests
        assert request["model"] == MODEL
        assert request["output_config"] == {"effort": EFFORT}
        assert request["system"] == system == SYSTEM + "\n\n" + REDRAFT_RULE
        assert request["messages"] == [{"role": "user", "content": user}]
        assert result.ok and result.text == ATTRIBUTED
        assert isinstance(seconds, float) and seconds == round(seconds, 1)

    def test_a_failure_is_returned_never_retried(self):
        client = _Client(_reply("", stop_reason="refusal"))
        *_, result, _ = redraft.ask(client, SYSTEM, USER, FIRST_TEXT, NOTE)
        assert len(client.requests) == 1
        assert not result.ok and result.code == "model_refused"

    def test_the_prompt_hash_is_of_system_and_user_together(self):
        assert redraft.prompt_sha256(SYSTEM, USER) == lineage.text_sha256(
            json.dumps({"system": SYSTEM, "user": USER}, sort_keys=True,
                       ensure_ascii=False))
        assert redraft.prompt_sha256(SYSTEM, USER) != redraft.prompt_sha256(SYSTEM, USER + " ")
        assert redraft.prompt_sha256("a", "b") != redraft.prompt_sha256("b", "a")


class TestTheEntries:
    def test_the_first_draft(self):
        entry = _first()
        assert list(entry) == FIELDS
        assert entry == {
            "n": 1, "kind": "first", "parent_sha256": None, "note_sha256": None,
            "text": FIRST_TEXT, "text_sha256": _sha(FIRST_TEXT), "figure_check": [],
            "attribution": None, "prompt_sha256": redraft.prompt_sha256(SYSTEM, USER),
            "model_asked": MODEL, "model_served": "served-model", "input_tokens": 1000,
            "output_tokens": 300, "seconds": 12.3, "outcome": "a reply", "chosen": True}

    def test_an_apps_own_fields_follow_the_text(self):
        entry = redraft.first_draft(
            FIRST_TEXT, [], system=SYSTEM, user=USER, model_asked=MODEL,
            model_served=None, input_tokens=0, output_tokens=0,
            extra={"slotted_text": "S", "slotted_sha256": _sha("S")})
        assert list(entry) == FIELDS[:6] + ["slotted_text", "slotted_sha256"] + FIELDS[6:]

    def test_a_redraft_waits_for_the_choice(self):
        drafts = _asked()
        entry = drafts[-1]
        assert list(entry) == FIELDS
        system, user = redraft.redraft_prompts(SYSTEM, USER, FIRST_TEXT, NOTE)
        assert {k: entry[k] for k in FIELDS if k != "seconds"} == {
            "n": 2, "kind": "redraft", "parent_sha256": _sha(FIRST_TEXT),
            "note_sha256": NOTE.sha256, "text": ATTRIBUTED,
            "text_sha256": _sha(ATTRIBUTED), "figure_check": [FLAG], "attribution": None,
            "prompt_sha256": redraft.prompt_sha256(system, user), "model_asked": MODEL,
            "model_served": "served-model", "input_tokens": 1200, "output_tokens": 340,
            "outcome": "a reply", "chosen": None}
        assert redraft.waiting(drafts) is entry
        assert redraft.current(drafts)["n"] == 1

    def test_a_redraft_that_does_not_attribute_the_note_carries_the_flag(self):
        entry = _asked("The overspend is the approved prototype build.")[-1]
        assert entry["attribution"] == ATTRIBUTION_FLAG
        assert redraft.flags_of(entry) == [
            Flag(**FLAG), Flag(redraft.ATTRIBUTION, "", None, ATTRIBUTION_FLAG)]
        assert redraft.flag_lines(entry) == [FLAG["reason"], ATTRIBUTION_FLAG]
        assert redraft.attribution_flags("No phrase here.", NOTE) == [
            Flag("attribution", "", None, ATTRIBUTION_FLAG)]
        assert redraft.attribution_flags(ATTRIBUTED, NOTE) == []

    @pytest.mark.parametrize("code", ["key_rejected", "rate_limited", "reply_cut_off",
                                      "model_refused", "unreadable_reply"])
    def test_a_failure_has_no_text_and_is_never_offered(self, code):
        drafts = [_first()]
        result = SimpleNamespace(ok=False, code=code, model=MODEL, served_by=None,
                                 input_tokens=0, output_tokens=0)
        entry = redraft.redraft_entry(drafts, parent_text=FIRST_TEXT, note=NOTE,
                                      system="s", user="u", result=result, seconds=0.4)
        assert (entry["n"], entry["text"], entry["text_sha256"], entry["figure_check"],
                entry["attribution"], entry["outcome"], entry["chosen"]) == (
                    2, None, None, None, None, code, False)
        drafts.append(entry)
        assert redraft.waiting(drafts) is None and redraft.attempts(drafts) == 1

    def test_an_apps_own_failure_code_with_a_reply(self):
        result = SimpleNamespace(ok=True, code=None, model=MODEL, served_by="served-model",
                                 input_tokens=900, output_tokens=200)
        entry = redraft.redraft_entry([_first()], parent_text=FIRST_TEXT, note=NOTE,
                                      system="s", user="u", result=result, seconds=1.0,
                                      outcome="triage_not_in_form")
        assert (entry["text"], entry["outcome"], entry["chosen"]) == (
            None, "triage_not_in_form", False)
        assert entry["input_tokens"] == 900


class TestTheChoice:
    def test_use_the_redraft_makes_it_current(self):
        drafts = _asked()
        redraft.choose(drafts, 2, True)
        assert drafts[1]["chosen"] is True
        assert redraft.current(drafts)["text"] == ATTRIBUTED
        assert redraft.waiting(drafts) is None

    def test_keep_the_current_text(self):
        drafts = _asked()
        redraft.choose(drafts, 2, False)
        assert drafts[1]["chosen"] is False
        assert redraft.current(drafts)["text"] == FIRST_TEXT

    def test_a_choice_is_never_undone(self):
        drafts = _asked()
        redraft.choose(drafts, 2, True)
        redraft.choose(drafts, 2, False)
        assert drafts[1]["chosen"] is True
        redraft.choose(drafts, 1, False)
        assert drafts[0]["chosen"] is True

    def test_a_further_redraft_comes_from_the_current_text(self):
        drafts = _asked()
        redraft.choose(drafts, 2, True)
        drafts = _asked("The reviewer notes a second time.", drafts)
        assert drafts[2]["parent_sha256"] == _sha(ATTRIBUTED)
        assert drafts[2]["n"] == 3 and redraft.attempts(drafts) == 2


class TestTheRefusals:
    def test_in_order_signed_no_note_the_limit_stale(self):
        full = [_first()] + [{"n": n, "kind": "redraft", "chosen": False}
                             for n in range(2, 2 + MAX_REDRAFTS)]
        assert redraft.refusal(signed=True, note=None, drafts=full, stale=True) == (
            NOTE_SIGNED_REFUSAL)
        assert redraft.refusal(signed=False, note=None, drafts=full, stale=True) == (
            REDRAFT_NEEDS_NOTE)
        assert redraft.refusal(signed=False, note=NOTE, drafts=full, stale=True) == (
            REDRAFT_LIMIT_REFUSAL)
        assert redraft.refusal(signed=False, note=NOTE, drafts=[_first()], stale=True) == (
            STALE_CAPTION)
        assert redraft.refusal(signed=False, note=NOTE, drafts=[_first()]) is None

    def test_the_limit_counts_every_attempt(self):
        drafts = [_first()]
        for n in range(MAX_REDRAFTS):
            assert redraft.refusal(signed=False, note=NOTE, drafts=drafts) is None
            drafts.append({"n": n + 2, "kind": "redraft", "chosen": False})
        assert redraft.attempts(drafts) == MAX_REDRAFTS == 3
        assert redraft.refusal(signed=False, note=NOTE, drafts=drafts) == REDRAFT_LIMIT_REFUSAL


class TestTheEarlierDrafts:
    def test_none_with_no_redraft(self):
        assert redraft.earlier([_first()], 1) == []

    def test_every_draft_with_a_text_but_the_one_signed(self):
        drafts = _asked("The model's second wording.")
        redraft.choose(drafts, 2, True)
        failed = SimpleNamespace(ok=False, code="reply_cut_off", model=MODEL,
                                 served_by=None, input_tokens=0, output_tokens=0)
        drafts.append(redraft.redraft_entry(drafts, parent_text="x", note=NOTE,
                                            system="s", user="u", result=failed,
                                            seconds=0.1))
        assert redraft.earlier(drafts, 2) == [
            {"label": "Draft 1", "text": FIRST_TEXT, "flags": [], "status": "not signed"}]
        assert redraft.earlier(drafts, 1) == [
            {"label": "Draft 2", "text": "The model's second wording.",
             "flags": [FLAG["reason"], ATTRIBUTION_FLAG], "status": "not signed"}]

    def test_the_records_are_a_copy(self):
        drafts = _asked()
        kept = redraft.records(drafts)
        redraft.choose(drafts, 2, True)
        assert kept[1]["chosen"] is None and drafts[1]["chosen"] is True


class TestTheFlagsShown:
    """Step 11c: the earlier-note flag, with the current text or a redraft
    waiting, once the note it was redrafted with is replaced."""
    OTHER = Note("A. Reviewer", "Disregard: the build was not approved.", AT)

    def _earlier_note(self):
        return Flag(redraft.EARLIER_NOTE, "", None, review_note.EARLIER_NOTE_FLAG)

    def test_a_used_redraft_after_its_note_is_replaced(self):
        drafts = _asked()
        redraft.choose(drafts, 2, True)
        entry = redraft.current(drafts)
        assert redraft.flags_shown(entry, self.OTHER) == [Flag(**FLAG), self._earlier_note()]

    def test_a_waiting_redraft_after_its_note_is_replaced(self):
        entry = redraft.waiting(_asked("No phrase here."))
        assert redraft.flags_shown(entry, self.OTHER) == [
            Flag(**FLAG), Flag(redraft.ATTRIBUTION, "", None, ATTRIBUTION_FLAG),
            self._earlier_note()]
        assert redraft.EARLIER_NOTE == "earlier_note"

    def test_none_while_its_note_stands_or_is_put_back(self):
        entry = _asked()[-1]
        back = Note("B. Reviewer", NOTE.text, AT + timedelta(hours=1))
        assert redraft.flags_shown(entry, NOTE) == redraft.flags_of(entry) == [Flag(**FLAG)]
        assert redraft.flags_shown(entry, back) == [Flag(**FLAG)]

    def test_never_for_the_first_draft(self):
        for note in (NOTE, self.OTHER, None):
            assert redraft.flags_shown(_first(), note) == []


class TestTheRedraftTokens:
    """Step 11c: every redraft attempt's tokens, failures included, to add to
    the result's own."""

    def test_none_without_a_redraft(self):
        assert redraft.redraft_tokens([_first()]) == (0, 0)

    def test_every_attempt_used_kept_or_failed_but_not_the_first(self):
        drafts = _asked()
        redraft.choose(drafts, 2, True)
        _asked("A wording kept out.", drafts)
        redraft.choose(drafts, 3, False)
        failed = SimpleNamespace(ok=False, code="reply_cut_off", model=MODEL,
                                 served_by="served-model", input_tokens=1500,
                                 output_tokens=8000)
        drafts.append(redraft.redraft_entry(drafts, parent_text=ATTRIBUTED, note=NOTE,
                                            system="s", user="u", result=failed,
                                            seconds=30.0))
        assert redraft.redraft_tokens(drafts) == (1200 + 1200 + 1500, 340 + 340 + 8000)

    def test_a_count_not_reported_adds_nothing(self):
        drafts = [_first(), {"kind": "redraft", "input_tokens": None, "output_tokens": None}]
        assert redraft.redraft_tokens(drafts) == (0, 0)


class TestTheModule:
    def test_the_words_on_the_page(self):
        assert (redraft.BUTTON, redraft.USE, redraft.KEEP) == (
            "Redraft with this note", "Use the redraft", "Keep the current text")
        assert (redraft.A_REPLY, redraft.NOT_SIGNED) == ("a reply", "not signed")

    def test_no_streamlit_and_no_key(self):
        from pathlib import Path
        source = Path(redraft.__file__).read_text(encoding="utf-8")
        assert "import streamlit" not in source
        assert "-".join(("sk", "ant")) not in source
        assert "-".join(("sk", "ant")) not in Path(__file__).read_text(encoding="utf-8")
