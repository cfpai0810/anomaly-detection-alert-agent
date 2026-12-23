# =============================================================================
# lib/redraft.py: a redraft with the reviewer's note (Step 11), the same in
# every project of the series
# =============================================================================
# "Redraft with this note" asks the model once for a new draft of the text
# the reviewer would sign now, in the light of the note that stands. The
# request is the app's own: its system prompt for that text, a blank line and
# REDRAFT_RULE; its user prompt for that text, a blank line and the draft and
# the note as data (prompt_blocks). The call is the app's call_model, with
# the model and effort in config.py. Nothing is retried: a failure leaves the
# text as it is, is kept with its code, and counts toward MAX_REDRAFTS.
#
# Each draft of a result is one entry, the first included, in order, as the
# session audit keeps them (drafts). A redraft that came to a text waits for
# the reviewer's choice, "Use the redraft" or "Keep the current text"; until
# then the Sign-off button is disabled with CHOOSE_FIRST. The current text,
# the one signed, is the last draft chosen: the first, until a redraft is
# used. The page keeps the entries; this module only builds and reads them.
#
# Step 11c: the flags shown with a text, the current one or a redraft
# waiting, add the earlier-note flag when it was redrafted with a note since
# replaced (flags_shown); and every redraft attempt's tokens, failures
# included, are added to the result's wherever its tokens or cost are shown
# (redraft_tokens).
# =============================================================================

import json
import time

from src import lineage
from src.checks import Flag
from src.model_call import call_model
from src.review_note import (
    ATTRIBUTION_FLAG, MAX_REDRAFTS, NOTE_SIGNED_REFUSAL, REDRAFT_LIMIT_REFUSAL,
    REDRAFT_NEEDS_NOTE, REDRAFT_RULE, attribution_flag, earlier_note_flag, prompt_blocks,
)
from src.signoff import STALE_CAPTION

BUTTON = "Redraft with this note"
USE = "Use the redraft"
KEEP = "Keep the current text"
A_REPLY = "a reply"
FIRST = "first"
REDRAFT = "redraft"
NOT_SIGNED = "not signed"
# The attribution flag as one more line of the "Figures and words to check"
# box, and one more flag that signing acknowledges
ATTRIBUTION = "attribution"
# The earlier-note flag (Step 11c) in the same way: one more line of the box,
# and one more flag that signing acknowledges
EARLIER_NOTE = "earlier_note"


def redraft_prompts(system, user, current_text, note):
    """(system, user) of the redraft request: the app's own prompts for the
    text, unchanged, each followed by a blank line, then REDRAFT_RULE, and
    the draft and the note as data."""
    return (system + "\n\n" + REDRAFT_RULE,
            user + "\n\n" + prompt_blocks(current_text, note))


def prompt_sha256(system, user):
    """The SHA-256 of a request's system prompt and user content together,
    as a draft's entry keeps it: of the JSON object {"system", "user"}."""
    return lineage.text_sha256(json.dumps({"system": system, "user": user},
                                          sort_keys=True, ensure_ascii=False))


def attribution_flags(text, note):
    """The attribution flag as a Flag, so the box, the PDF and the sign-off
    record list it as one more flag: [the flag] when it fires, else []."""
    flag = attribution_flag(text, note)
    return [] if flag is None else [Flag(ATTRIBUTION, "", None, flag)]


def _entry(n, kind, *, parent_text, note, text, figure_check, attribution, system,
           user, model_asked, model_served, input_tokens, output_tokens, seconds,
           outcome, chosen, extra):
    entry = {
        "n": n,
        "kind": kind,
        "parent_sha256": None if parent_text is None else lineage.text_sha256(parent_text),
        "note_sha256": None if note is None else note.sha256,
        "text": text,
        "text_sha256": None if text is None else lineage.text_sha256(text),
    }
    entry.update(extra or {})
    entry.update({
        "figure_check": figure_check,
        "attribution": attribution,
        "prompt_sha256": prompt_sha256(system, user),
        "model_asked": model_asked,
        "model_served": model_served,
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "seconds": seconds,
        "outcome": outcome,
        "chosen": chosen,
    })
    return entry


def first_draft(text, figure_check, *, system, user, model_asked, model_served,
                input_tokens, output_tokens, seconds=None, extra=None):
    """The first draft's entry: the text the run gave, asked with the app's
    own prompts, chosen from the start. figure_check is its flags' records;
    extra holds an app's own fields (P2's slotted text), after the text."""
    return _entry(1, FIRST, parent_text=None, note=None, text=text,
                  figure_check=figure_check, attribution=None, system=system, user=user,
                  model_asked=model_asked, model_served=model_served,
                  input_tokens=input_tokens, output_tokens=output_tokens,
                  seconds=seconds, outcome=A_REPLY, chosen=True, extra=extra)


def ask(client, system, user, current_text, note):
    """One redraft call, never retried: (system, user, CallResult, seconds),
    the request's prompts, what the call came to and its seconds to one
    decimal place."""
    system, user = redraft_prompts(system, user, current_text, note)
    started = time.monotonic()
    result = call_model(client, system=system, user=user)
    return system, user, result, round(time.monotonic() - started, 1)


def redraft_entry(drafts, *, parent_text, note, system, user, result, seconds,
                  text=None, figure_check=None, outcome=None, extra=None):
    """A redraft's entry, numbered after the drafts before it. With a text,
    it waits for the reviewer's choice (chosen None), with its flags' records
    and its attribution flag. Without one, outcome is its failure code (the
    call's, or the app's own, such as triage_not_in_form), it has no text and
    no flags, and it is never offered (chosen False)."""
    if text is None:
        outcome, chosen, attribution, figure_check = (
            outcome or result.code, False, None, None)
    else:
        outcome, chosen, attribution = A_REPLY, None, attribution_flag(text, note)
    return _entry(len(drafts) + 1, REDRAFT, parent_text=parent_text, note=note,
                  text=text, figure_check=figure_check, attribution=attribution,
                  system=system, user=user, model_asked=result.model,
                  model_served=result.served_by, input_tokens=result.input_tokens,
                  output_tokens=result.output_tokens, seconds=seconds,
                  outcome=outcome, chosen=chosen, extra=extra)


def attempts(drafts):
    """The redrafts asked for, failures included."""
    return sum(1 for entry in drafts if entry["kind"] == REDRAFT)


def waiting(drafts):
    """The redraft waiting for the reviewer's choice, or None."""
    return next((entry for entry in drafts if entry["chosen"] is None), None)


def current(drafts):
    """The draft whose text is current, the one signed: the last chosen."""
    return [entry for entry in drafts if entry["chosen"] is True][-1]


def choose(drafts, n, use):
    """The reviewer's choice on the redraft waiting, n: used (True) or the
    current text kept (False). A choice is never undone: an entry not
    waiting is left as it is."""
    entry = drafts[n - 1]
    if entry["n"] == n and entry["chosen"] is None:
        entry["chosen"] = bool(use)


def refusal(*, signed, note, drafts, stale=False):
    """Why "Redraft with this note" is disabled, the caption under it, or
    None: signed, no note, MAX_REDRAFTS asked for, a stale result, in that
    order."""
    if signed:
        return NOTE_SIGNED_REFUSAL
    if note is None:
        return REDRAFT_NEEDS_NOTE
    if attempts(drafts) >= MAX_REDRAFTS:
        return REDRAFT_LIMIT_REFUSAL
    if stale:
        return STALE_CAPTION
    return None


def flags_of(entry):
    """A draft's flags as Flags, for the box, the PDF and what signing
    acknowledges: its figure check's, then the attribution flag."""
    flags = [Flag(**record) for record in entry["figure_check"] or []]
    if entry["attribution"]:
        flags.append(Flag(ATTRIBUTION, "", None, entry["attribution"]))
    return flags


def flags_shown(entry, note):
    """The flags shown with a draft, the current text or a redraft waiting,
    when note is the note that stands: flags_of, then the earlier-note flag
    when the draft is a redraft made with a note since replaced (Step 11c)."""
    flags = flags_of(entry)
    flag = earlier_note_flag(entry["note_sha256"], note)
    if flag is not None:
        flags.append(Flag(EARLIER_NOTE, "", None, flag))
    return flags


def redraft_tokens(drafts):
    """(input, output) tokens of every redraft asked for, failures included,
    to add to the result's own wherever its tokens or cost are shown (Step
    11c). A count the call did not report adds nothing."""
    asked = [entry for entry in drafts if entry["kind"] == REDRAFT]
    return (sum(entry["input_tokens"] or 0 for entry in asked),
            sum(entry["output_tokens"] or 0 for entry in asked))


def flag_lines(entry):
    """A draft's flags, as the PDF lists them: their reasons, in order."""
    return [flag.reason for flag in flags_of(entry)]


def earlier(drafts, signed_n):
    """The drafts the PDF lists under EARLIER_HEADING: every draft with a
    text but the one signed (or current), in order, each as its label
    ("Draft n"), its text, its flags' lines and NOT_SIGNED. Empty with no
    redraft."""
    return [{"label": "Draft {}".format(entry["n"]), "text": entry["text"],
             "flags": flag_lines(entry), "status": NOT_SIGNED}
            for entry in drafts if entry["n"] != signed_n and entry["text"] is not None]


def records(drafts):
    """The entries as the session audit row keeps them: a copy."""
    return [dict(entry) for entry in drafts]

