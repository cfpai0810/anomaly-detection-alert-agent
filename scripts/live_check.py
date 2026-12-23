"""The owner's live check (Step 9, section 7; Step 10d; Step 11): the app's
model path on the sample, with the owner's own key.

    python scripts/live_check.py --expect-head <step11 head> --out <results.jsonl>

It writes the June triage, as python main.py does, through
src/model_call.py, the one function that makes the app's model calls. The
prompt is Step 10a's: it gives each benchmark's value.

For each call it writes one JSON line to --out, as soon as the call ends
(Step 11c), so a later call that fails or crashes leaves the lines of the
calls already made: the model asked for and the
model served, the stop reason, the effort, the input and output tokens, the
failure code if any, the figure check's flags on the triage (its narrative
and each triage entry), the input files' SHA-256, the text (exactly the
triage the app would show, as {"narrative": ..., "triage": [...]}: the
narrative and each triage entry as parsed; or null for a failure) and the
seconds the call took, to one decimal place (Step 9g). A reply whose
triage is not in form (as the command line stops on it, Step 10c) is
written as a failure is: the code "triage_not_in_form", no flags and no
text.

Then (Step 11) it asks for one redraft of that triage, "redraft", with the
note in REDRAFTS, as the page's Redraft with this note asks
(streamlit_app/lib/redraft.py): the draft goes in in the reply form the app
reads (triage_reply, Step 11c), the narrative then the fenced json block,
and the redraft must keep the JSON form and the same accounts in the same
order, else its code is triage_not_in_form. Its line also holds its note,
its attribution flag (or null) and the SHA-256 of the draft it came from,
the text the app signs (triage_text), as parent_sha256. A first call that fails leaves no draft, so no
redraft is asked for. It writes no key, no request id and
no model text beyond what the app itself shows (a flag quotes the words it
flags, as the app's box does). It writes nothing else, anywhere: no triage
file, no PDF, no CSV and no audit line.

Before anything is sent it checks that the clone is on branch step11, at
the head given, with no change to a tracked file; and that --out is outside
the clone. The key is read from ANTHROPIC_API_KEY only, and no .env file is
read. The client is built
for https://api.anthropic.com with no retries, whatever ANTHROPIC_BASE_URL
says.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

API_URL = "https://api.anthropic.com"
BRANCH = "step11"
APP = "P3"
# The redraft call (Step 11): its name and its note, exactly
REDRAFTS = [
    ("redraft", "The Marketing Spend jump is the June trade-show campaign the CMO "
                "approved in May."),
]
NOTE_BY = "The owner (live check)"


def _git(*args) -> str:
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True,
                          check=True).stdout.strip()


def head_problems(expected_head: str) -> list[str]:
    """What stops the check before anything is sent: another branch, another
    head, or a change to a tracked file."""
    problems = []
    branch = _git("rev-parse", "--abbrev-ref", "HEAD")
    if branch != BRANCH:
        problems.append("the clone is on {}, not {}".format(branch, BRANCH))
    head = _git("rev-parse", "HEAD")
    if head != expected_head:
        problems.append("the head is {}, not {}".format(head, expected_head))
    if _git("status", "--porcelain", "--untracked-files=no"):
        problems.append("a tracked file has changed")
    return problems


def out_problem(out: Path):
    """The results file must sit outside the clone."""
    try:
        out.resolve().relative_to(ROOT)
    except ValueError:
        return None
    return "the results file is inside the clone"


def _no_env_file():
    """The app's modules call load_dotenv(); here it reads nothing, so the key
    and every setting come from the environment the launcher set."""
    import dotenv
    dotenv.load_dotenv = lambda *args, **kwargs: False


def build_client():
    """The owner's key from the environment only; api.anthropic.com, no retries."""
    import anthropic
    key = os.environ.get("ANTHROPIC_API_KEY", "").strip()
    if not key:
        raise SystemExit("ANTHROPIC_API_KEY is not set. Nothing was sent.")
    return anthropic.Anthropic(api_key=key, base_url=API_URL, max_retries=0)


def _line(call, result, flags, input_files, text, seconds, code=None) -> dict:
    """One call's line: text is what the app shows for it (None for a
    failure), seconds the call's elapsed time; code, when given, is the
    failure the app found in a reply the API gave (Step 10c)."""
    from src import figures
    return {
        "app": APP, "call": call,
        "model_asked": result.model, "model_served": result.served_by,
        "stop_reason": result.stop_reason, "effort": result.effort,
        "input_tokens": result.input_tokens, "output_tokens": result.output_tokens,
        "code": code or result.code,
        "flags": None if flags is None else figures.flag_records(flags),
        "input_files": input_files,
        "text": text,
        "seconds": round(seconds, 1),
    }


def _same_accounts(before, after) -> bool:
    """A redraft's triage keeps the form: no JSON block if the draft had
    none, else a list of objects for the same accounts in the same order,
    as the page asks."""
    from src.step3_triage_agent import triage_in_form
    if before is None or after is None:
        return before is None and after is None
    return triage_in_form(after) and (
        [entry.get("account") for entry in before]
        == [entry.get("account") for entry in after])


def _write(out: Path, line: dict) -> dict:
    """One call's line, added to out as soon as its call ends (Step 11c).
    Returns the line."""
    with open(out, "a", encoding="utf-8", newline="\n") as fh:
        fh.write(json.dumps(line) + "\n")
    return line


def _redraft_lines(client, system_prompt, user_prompt, shown, run_figures,
                   input_files, out: Path) -> list[dict]:
    """The redraft of the triage (Step 11), asked with its note as the page
    asks, never retried, its line written to out as its call ends. shown is
    the first triage as the app shows it; the model is given it in the reply
    form the app reads (Step 11c)."""
    from datetime import datetime, timezone
    from src import figures, lineage
    from src.review_note import Note, attribution_flag
    from src.step3_triage_agent import (
        TRIAGE_NOT_IN_FORM_CODE, TriageNotInForm, parse_triage_json, strip_json_block,
        triage_reply,
    )
    from src.step4_output_writer import triage_text
    from streamlit_app.lib import redraft
    signed = triage_text(shown["narrative"], shown["triage"])
    draft = triage_reply(shown["narrative"], shown["triage"])
    lines = []
    for call, said in REDRAFTS:
        note = Note(NOTE_BY, said, datetime.now(timezone.utc))
        _, _, result, seconds = redraft.ask(client, system_prompt, user_prompt, draft,
                                            note)
        flags = text = code = attribution = None
        if result.ok:
            try:
                triage = parse_triage_json(result.text)
            except TriageNotInForm:
                triage = None
                code = TRIAGE_NOT_IN_FORM_CODE
            if code is None and not _same_accounts(shown["triage"], triage):
                code = TRIAGE_NOT_IN_FORM_CODE
            if code is None:
                text = {"narrative": strip_json_block(result.text), "triage": triage}
                flags = figures.check_triage(text["narrative"], triage, run_figures)
                attribution = attribution_flag(
                    triage_text(text["narrative"], triage), note)
        line = _line(call, result, flags, input_files, text, seconds, code)
        line.update({"note": note.text, "attribution": attribution,
                     "parent_sha256": lineage.text_sha256(signed)})
        lines.append(_write(out, line))
    return lines


def run(client, out: Path) -> list[dict]:
    """The June triage and its redraft, each line written to out as its call
    ends. Returns the lines."""
    from config import CLOSE_FILE, CLOSE_PERIOD, DEFAULT_ENTITY, HISTORY_FILE
    from src import figures
    from src.model_call import call_model
    from src.step1_data_loader import load_close, load_history
    from src.step2_detection_engine import detect_anomalies
    from src.step3_triage_agent import (
        TRIAGE_NOT_IN_FORM_CODE, TriageNotInForm, build_prompt, parse_triage_json,
        strip_json_block, triage_in_form,
    )
    from src.step4_output_writer import run_input_files

    input_files = run_input_files()
    close_df, history = load_close(CLOSE_FILE), load_history(HISTORY_FILE)
    flagged, _ = detect_anomalies(close_df, history)
    system_prompt, user_prompt = build_prompt(flagged, DEFAULT_ENTITY, CLOSE_PERIOD)

    started = time.monotonic()
    result = call_model(client, system=system_prompt, user=user_prompt)
    seconds = time.monotonic() - started
    figure_flags = text = code = None
    if result.ok:
        # The triage as shown: the narrative and each triage entry; or, for
        # a triage not in form, which the app would not show, its code
        try:
            triage = parse_triage_json(result.text)
            in_form = triage_in_form(triage)
        except TriageNotInForm:
            in_form = False
        if not in_form:
            code = TRIAGE_NOT_IN_FORM_CODE
        else:
            text = {"narrative": strip_json_block(result.text), "triage": triage}
            figure_flags = figures.check_triage(
                text["narrative"], text["triage"],
                figures.build(close_df, history, n_flagged=len(flagged)))
    lines = [_write(out, _line("triage", result, figure_flags, input_files, text,
                               seconds, code))]
    if text is not None:
        lines += _redraft_lines(client, system_prompt, user_prompt, text,
                                figures.build(close_df, history, n_flagged=len(flagged)),
                                input_files, out)
    return lines


def main(argv=None) -> int:
    args = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    args.add_argument("--expect-head", required=True)
    args.add_argument("--out", required=True, type=Path)
    opts = args.parse_args(argv)
    _no_env_file()
    problems = head_problems(opts.expect_head)
    if out_problem(opts.out):
        problems.append(out_problem(opts.out))
    if problems:
        print("[STOP] Nothing was sent: {}.".format("; ".join(problems)))
        return 2
    lines = run(build_client(), opts.out)
    for line in lines:
        print("[OK] {}: {}, stop reason {}, {} flag(s)".format(
            line["call"], line["code"] or "a reply",
            line["stop_reason"], len(line["flags"] or [])))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
