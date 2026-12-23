# =============================================================================
# lib/audit.py -- session audit for the close anomaly scan
# =============================================================================
# build_audit_record() is a pure function (no Streamlit dependency) so it can
# be tested in the main test suite.  record_run() and get_runs() are thin
# Streamlit wrappers that store the records in session_state. sign_run()
# adds a reviewer's sign-off to its run's row: who, when, and the flagged
# accounts shown at sign-off (SignOff.record from src/signoff.py). Since
# Step 9 a row also keeps the model that served the triage, its effort, the
# input files with their SHA-256, and the figure check's flags; a sign-off
# adds the flags acknowledged, the input files and the signed text's hash.
# Step 11: keep_note() puts the reviewer's note on its run's row, and a
# sign-off adds the note that stands and its hash.
# =============================================================================

from datetime import datetime, timezone

from streamlit_app.lib.cost import estimate_cost

AUDIT_KEY = "scan_audit"


def build_audit_record(flagged, eff_thresholds, close_hash, history_hash,
                       tok_in, tok_out, stop_reason, *, model=None,
                       figure_flags=None, input_files=None, narrative="",
                       triage_json=None):
    """Build one audit record from the run's inputs and outputs.

    Step 9: model is the model that served the triage (None is config's
    MODEL), and the cost is estimated at its rates; figure_flags, the
    figure check's flags on the triage, go in as figure_check with
    checks_sha256; input_files is {path: SHA-256} of the inputs the run
    read (None hashes the two input files).

    Step 9g: narrative and triage_json are the triage shown; the short
    rule (is_short, shared with the command line) reads their words, not
    tok_out.

    Step 10c: a reply cut off at the token limit never reaches here (the
    model call ends it as reply_cut_off), so the stop reason is no reason."""
    from config import EFFORT, MODEL
    from src import figures
    from src.step4_output_writer import is_short, run_input_files
    model = model or MODEL
    at, gt, zc, nz = eff_thresholds
    requires_review = (
        len(flagged) > 0
        or is_short(narrative, triage_json)
    )
    record = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "n_flagged": len(flagged),
        "flagged_accounts": [f["account"] for f in flagged],
        "effective_thresholds": {
            "account_thresholds": at,
            "global_threshold": gt,
            "z_cutoff": zc,
            "near_zero": nz,
        },
        "close_hash": close_hash,
        "history_hash": history_hash,
        "input_files": dict(input_files if input_files is not None
                            else run_input_files()),
        "model": model,
        "effort": EFFORT,
        "tokens_in": tok_in,
        "tokens_out": tok_out,
        "cost": estimate_cost(tok_in, tok_out, model=model),
        "requires_review": requires_review,
        "stop_reason": stop_reason,
    }
    if figure_flags is not None:
        record.update(figures.figure_check_record(figure_flags))
    return record


def record_run(flagged, eff_thresholds, close_hash, history_hash,
               tok_in, tok_out, stop_reason, **step9):
    """Record one triage run in the Streamlit session audit trail. step9 is
    build_audit_record's model, figure_flags, input_files, narrative and
    triage_json."""
    import streamlit as st
    record = build_audit_record(
        flagged, eff_thresholds, close_hash, history_hash,
        tok_in, tok_out, stop_reason, **step9)
    if AUDIT_KEY not in st.session_state:
        st.session_state[AUDIT_KEY] = []
    st.session_state[AUDIT_KEY].insert(0, record)
    return record


def sign_run(run, signed, acknowledged, links=None):
    """Add a sign-off to the row of run number `run`, as the session audit
    list numbers its runs (the first run is 1). signed is the SignOff from
    src/signoff.py; acknowledged is the list of flagged accounts shown at
    sign-off. links (Step 9, src/lineage.py's signoff_links) adds the
    figure-check flags acknowledged, the input files and the SHA-256 of the
    text signed. A later sign-off of the same run replaces it."""
    import streamlit as st
    runs = st.session_state[AUDIT_KEY]
    record = runs[len(runs) - run]
    record.update(signed.record(acknowledged))
    if links:
        record.update(links)
    # Step 11: the row keeps the notes replaced before sign-off
    record.setdefault("notes_replaced", [])
    return record


def keep_drafts(run, drafts):
    """Put the drafts of a triage on the row of run number `run` (Step 11),
    as sign_run numbers the runs: every draft, the first included, in order,
    as lib/redraft.py's records keep them."""
    import streamlit as st
    runs = st.session_state[AUDIT_KEY]
    record = runs[len(runs) - run]
    record["drafts"] = drafts
    return record


def keep_note(run, note_record, replaced_record=None):
    """Put the reviewer's note on the row of run number `run` (Step 11), as
    sign_run numbers the runs. note_record is Note.record() from
    src/review_note.py, kept as reviewer_note; replaced_record, when given,
    is the note it replaced, kept in notes_replaced."""
    import streamlit as st
    runs = st.session_state[AUDIT_KEY]
    record = runs[len(runs) - run]
    kept = record.setdefault("notes_replaced", [])
    if replaced_record is not None:
        kept.append(replaced_record)
    record["reviewer_note"] = note_record
    return record


def get_runs():
    """Return the session audit trail (newest first), or an empty list."""
    import streamlit as st
    return st.session_state.get(AUDIT_KEY, [])
