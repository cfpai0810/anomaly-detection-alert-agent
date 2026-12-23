# =============================================================================
# views/close_scan.py: the close anomaly scan surface
# =============================================================================
# Phase 6: sensitivity sliders drive detection live; AI triage runs with a
# key or shows a keyless worked example at default thresholds. Each triage
# run is recorded in a session audit trail. A live triage ends with the
# Sign-off section (the rule in src/signoff.py, after Project 6): its PDF is
# a DRAFT until a named reviewer signs it. Step 11: under the triage and its
# box, a Reviewer's note section takes the reviewer's context, under the name
# in the Sign-off section (the rule in src/review_note.py). The note is part
# of what is signed, never clears a flag, and is read only once signed.
#
# Step 11c: only Run AI triage makes a new result. A threshold move makes the
# triage stale (the same accounts flagged) or hides it (another flagged set)
# until the thresholds come back; its note, drafts and attempts stay with it.
# =============================================================================

import hashlib
import html
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import streamlit as st
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from streamlit_app.lib.theme import (
    inject_css, header_html, priority_badge_html, status_chip_html,
    MUTED, FLAG_RED, AMBER, GREEN,
)
from streamlit_app.lib.key_gate import render_key_gate
from streamlit_app.lib.sensitivity import (
    LEVELS, BASELINE_INDEX,
    effective_thresholds,
)
from streamlit_app.lib.triage_helpers import (
    triage_fingerprint, match_triage_to_flagged,
    sort_by_priority, escape_text, flag_reasons, outstanding_lines,
)
from streamlit_app.lib.cost import format_cost
from streamlit_app.lib.errors import friendly_message, model_failure_message
from streamlit_app.lib.audit import (
    record_run, get_runs, sign_run, keep_note, keep_drafts,
)
from streamlit_app.lib import redraft
from streamlit_app.lib.example import load_example
from streamlit_app.lib.figure_box import figure_box_html
from streamlit_app.lib.note_box import note_html
from src import figures, lineage
from src.step1_data_loader import load_close, load_history
from src.step2_detection_engine import detect_anomalies
from src.step3_triage_agent import (
    TRIAGE_NOT_IN_FORM_CODE, TriageNotInForm, build_prompt, call_claude,
    parse_triage_json, strip_json_block, triage_in_form, triage_reply,
)
from src.step4_output_writer import (
    build_pdf_bytes, build_csv_bytes, file_sha256, format_money,
    run_input_files, triage_text,
)
from src.signoff import (
    FINAL, SCOPE_NOTE, STALE_CAPTION, WORD_HELP, WORD_LABEL,
    SignOff, pdf_status_line, sign_off,
)
from src.review_note import (
    CHOOSE_FIRST, NOTE_HEADING, NOTE_LIMIT, NOTE_MEANS, NOTE_SIGNED_REFUSAL,
    add_note, diff_html,
)
from config import (
    MODEL, CLOSE_FILE, HISTORY_FILE,
    DEFAULT_ENTITY, CLOSE_PERIOD,
    CURRENCY_SYMBOL, BENCHMARKS,
    ACCOUNT_THRESHOLDS,
    GLOBAL_THRESHOLD, MODIFIED_Z_CUTOFF, NEAR_ZERO,
)


# -- CSS ----------------------------------------------------------------------
st.markdown(inject_css(), unsafe_allow_html=True)

# -- Header -------------------------------------------------------------------
st.markdown(header_html(
    "Close scan",
    "Scan the month-end close for statistical anomalies, adjust the "
    "detection sensitivity, and triage flagged accounts with the AI agent."),
    unsafe_allow_html=True)
st.caption("{}, Close {}".format(DEFAULT_ENTITY, CLOSE_PERIOD))

# -- Key gate (sidebar) ------------------------------------------------------
client = render_key_gate()
st.session_state["live_client"] = client


# =============================================================================
# DATA LOAD
# =============================================================================

@st.cache_data
def _load_close():
    return load_close(CLOSE_FILE)

@st.cache_data
def _load_history():
    return load_history(HISTORY_FILE)

close_df = _load_close()
history  = _load_history()


# =============================================================================
# THE TABS: the worked example first, then everything a live run uses
# =============================================================================

# The worked example is the first tab, so every way onto this page (Home's
# button, the sidebar, an address) opens on it. Everything a live run uses
# (the close, the sensitivity controls, the scan results and the triage)
# sits in Run it yourself, so the tab bar is directly under the banner and
# nothing above it changes when those controls do. The fixed key keeps the
# chosen tab when a rerun changes the page around it.
tab_example, tab_live = st.tabs(
    ["View a worked example", "Run it yourself"], key="cs_triage_tabs")


with tab_live:
    # =========================================================================
    # THE CLOSE TABLE
    # =========================================================================

    st.markdown("#### The close")
    st.caption(
        "The month-end close: each account with its actual and three benchmarks. "
        "This is the input the detection engine scans.")

    display_df = close_df[["account", "actual", "prior", "budget", "forecast"]].copy()
    for col in ["actual", "prior", "budget", "forecast"]:
        display_df[col] = display_df[col].apply(format_money)
    display_df.columns = ["Account", "Actual", "Prior month", "Budget", "Forecast"]

    st.dataframe(display_df, width="stretch", hide_index=True)

    st.caption("{} accounts, {} trailing months of history each.".format(
        len(close_df), len(next(iter(history.values())))))

    st.markdown("---")


    # =========================================================================
    # DETECTION SENSITIVITY: sliders or custom thresholds
    # =========================================================================

    st.markdown("#### Detection sensitivity")

    threshold_mode = st.radio(
        "Choose how to set detection thresholds",
        ["Sensitivity sliders", "Custom thresholds"],
        horizontal=True,
        key="threshold_mode",
        label_visibility="collapsed",
    )

    if threshold_mode == "Sensitivity sliders":
        st.caption(
            "Higher sensitivity flags more accounts. Medium matches the default "
            "thresholds used by the CLI tool.")

        col_mat, col_vol = st.columns(2)

        with col_mat:
            mat_level = st.select_slider(
                "Materiality sensitivity",
                options=LEVELS,
                value=LEVELS[BASELINE_INDEX],
                help="How large a variance must be to flag. Higher sensitivity "
                     "means smaller thresholds, so smaller variances are caught.",
                key="mat_level",
            )

        with col_vol:
            vol_level = st.select_slider(
                "Volatility sensitivity",
                options=LEVELS,
                value=LEVELS[BASELINE_INDEX],
                help="How unusual a value must be relative to the account's own "
                     "history. Higher sensitivity catches smaller swings.",
                key="vol_level",
            )

        eff_at, eff_gt, eff_zc, eff_nz = effective_thresholds(
            mat_level, vol_level)

        _MAT_DESCRIPTIONS = {
            "Very low": "only very large variances are flagged",
            "Low": "only clearly significant variances are flagged",
            "Medium": "flags variances that most finance teams would "
                      "investigate",
            "High": "catches smaller variances that might otherwise be "
                    "overlooked",
            "Very high": "flags even minor variances for thorough review",
        }
        _VOL_DESCRIPTIONS = {
            "Very low": "only extreme, unprecedented swings are flagged",
            "Low": "only large, clearly unusual swings are flagged",
            "Medium": "flags accounts that moved well outside their "
                      "usual range",
            "High": "catches moderate swings compared to recent history",
            "Very high": "flags any noticeable departure from the usual "
                         "pattern",
        }
        info_mat, info_vol = st.columns(2)
        with info_mat:
            st.caption("**{}:** {}.".format(
                mat_level, _MAT_DESCRIPTIONS[mat_level]))
        with info_vol:
            st.caption("**{}:** {}.".format(
                vol_level, _VOL_DESCRIPTIONS[vol_level]))

        with st.expander("View effective thresholds"):
            _thresh_rows = [{
                "Account": "Global default",
                "% band": "{:.1%}".format(eff_gt["pct_band"]),
                "Min floor": "{}{:,.0f}".format(
                    CURRENCY_SYMBOL, eff_gt["min_dollar_floor"]),
                "Big move": "{}{:,.0f}".format(
                    CURRENCY_SYMBOL, eff_gt["big_dollar"]),
            }]
            for _acct in sorted(eff_at.keys()):
                _t = eff_at[_acct]
                _thresh_rows.append({
                    "Account": _acct,
                    "% band": "{:.1%}".format(_t["pct_band"]),
                    "Min floor": "{}{:,.0f}".format(
                        CURRENCY_SYMBOL, _t["min_dollar_floor"]),
                    "Big move": "{}{:,.0f}".format(
                        CURRENCY_SYMBOL, _t["big_dollar"]),
                })
            st.dataframe(
                pd.DataFrame(_thresh_rows),
                width="stretch", hide_index=True)
            st.caption(
                "Near-zero floor: {}{:,.0f} (accounts below this base "
                "are compared by amount only, not percentage).".format(
                    CURRENCY_SYMBOL, eff_nz))
            st.caption(
                "Want to set your own numbers? Switch to "
                "**Custom thresholds** above.")

    else:
        st.caption(
            "Edit any cell to customise an account's thresholds. "
            "The flagged table updates instantly.")

        _all_accounts = list(close_df["account"].unique())
        _floor_col = "Min floor ({})".format(CURRENCY_SYMBOL)
        _big_col = "Big move ({})".format(CURRENCY_SYMBOL)
        _thresh_data = []
        for _acct in _all_accounts:
            _base = ACCOUNT_THRESHOLDS.get(_acct, GLOBAL_THRESHOLD)
            _thresh_data.append({
                "Account": _acct,
                "% band": _base["pct_band"] * 100,
                _floor_col: float(_base["min_dollar_floor"]),
                _big_col: float(_base["big_dollar"]),
            })

        _edited = st.data_editor(
            pd.DataFrame(_thresh_data),
            width="stretch",
            hide_index=True,
            disabled=["Account"],
            column_config={
                "% band": st.column_config.NumberColumn(
                    format="%.1f", min_value=0.1, step=1.0,
                    help="Percentage variance that triggers a flag"),
                _floor_col: st.column_config.NumberColumn(
                    format="%.0f", min_value=0.0, step=1000.0,
                    help="Minimum currency amount for the percentage "
                         "test to apply"),
                _big_col: st.column_config.NumberColumn(
                    format="%.0f", min_value=0.0, step=5000.0,
                    help="Single-move amount that flags regardless "
                         "of percentage"),
            },
            key="pa_table",
        )

        eff_gt = GLOBAL_THRESHOLD.copy()
        eff_at = {}
        for _, _row in _edited.iterrows():
            eff_at[_row["Account"]] = {
                "pct_band": _row["% band"] / 100,
                "min_dollar_floor": _row[_floor_col],
                "big_dollar": _row[_big_col],
            }

        zc1, zc2 = st.columns(2)
        eff_zc = zc1.number_input(
            "Volatility cutoff",
            value=MODIFIED_Z_CUTOFF, format="%.1f",
            step=0.5, min_value=0.5, key="pa_zc",
            help="How far a value must deviate from the account's usual "
                 "range to be flagged. Lower values catch smaller swings.")
        eff_nz = zc2.number_input(
            "Near-zero floor ({})".format(CURRENCY_SYMBOL),
            value=float(NEAR_ZERO), format="%.0f",
            step=100.0, min_value=0.0, key="pa_nz",
            help="Accounts with a base below this amount are compared "
                 "by currency amount only, not percentage.")


    # =========================================================================
    # LIVE DETECTION
    # =========================================================================

    flagged, flags = detect_anomalies(
        close_df, history,
        account_thresholds=eff_at,
        global_threshold=eff_gt,
        z_cutoff=eff_zc,
        near_zero=eff_nz,
    )

    flagged_names = {f["account"] for f in flagged}
    flagged_lookup = {f["account"]: f for f in flagged}


    # =========================================================================
    # FLAGGED TABLE: all eight accounts, flagged ones highlighted
    # =========================================================================

    st.markdown("#### Scan results")

    n_flagged = len(flagged)
    st.markdown("**{} of {} accounts flagged.**".format(n_flagged, len(close_df)))

    # Build the full result for every account (flagged or not).
    result_rows = []
    for _, row in close_df.iterrows():
        account = row["account"]
        actual  = row["actual"]
        is_flag = account in flagged_names
        f       = flagged_lookup.get(account)

        bench_parts = []
        for bench in BENCHMARKS:
            if f:
                c = f["comparisons"][bench]
                dollar = c["dollar"]
                pct    = c["pct"]
            else:
                dollar = actual - row[bench]
                pct    = (dollar / row[bench]) if abs(row[bench]) >= eff_nz else None

            pct_str = "{:+.1%}".format(pct) if pct is not None else "n/a"
            bench_parts.append("{} ({})".format(format_money(dollar, signed=True), pct_str))

        if f:
            vol_label = f["volatility"]
            reason_str = "; ".join(flag_reasons(f))
        else:
            vol_label  = ""
            reason_str = ""

        result_rows.append({
            "Account":    account,
            "Actual":     format_money(actual),
            "vs Prior":   bench_parts[0],
            "vs Budget":  bench_parts[1],
            "vs Forecast": bench_parts[2],
            "Volatility": vol_label.replace("_", " ").capitalize(),
            "Reason":     reason_str,
            "_flagged":   is_flag,
            "_stable_moved": f["stable_moved"] if f else False,
        })

    result_df = pd.DataFrame(result_rows)


    def _highlight_flagged(row):
        """Row-level styling: light red for flagged, default for unflagged."""
        if row["_flagged"]:
            return ["background-color: #FFF0F0"] * len(row)
        return [""] * len(row)


    show_cols = ["Account", "Actual", "vs Prior", "vs Budget", "vs Forecast",
                 "Volatility", "Reason"]
    styled = (result_df[show_cols + ["_flagged"]]
              .style
              .apply(_highlight_flagged, axis=1)
              .set_properties(subset=["Account"], **{"font-weight": "bold"}))

    # Hide the internal _flagged column from display.
    styled = styled.hide(subset=["_flagged"], axis="columns")

    st.dataframe(
        styled,
        width="stretch",
        hide_index=True,
        column_config={
            "Volatility": st.column_config.TextColumn(width="medium"),
            "Reason":     st.column_config.TextColumn(width="large"),
        },
    )

    # Honest caption for stable-moved accounts.
    has_stable = any(r["_stable_moved"] for r in result_rows)
    if has_stable:
        st.caption(
            "Accounts marked \"stable account moved\" have a flat history "
            "(every month identical) and their current value differs. This is a "
            "property of the data, not controlled by either slider. A fixed line "
            "that moves is always worth a look.")


# =============================================================================
# SHARED CARD RENDERER (used by both live and example paths)
# =============================================================================

def _render_narrative(text):
    """Render a narrative fragment in the portfolio callout style."""
    import html as _html
    import re
    safe = _html.escape(text)
    safe = re.sub(r'\*\*(.+?)\*\*', r'<strong>\1</strong>', safe)
    for priority in ("HIGH", "MEDIUM", "LOW"):
        safe = safe.replace(
            "[{}]".format(priority), priority_badge_html(priority))
    safe = safe.replace("\n", "<br>")
    st.markdown(
        '<div class="sc-narrative">{}</div>'.format(safe),
        unsafe_allow_html=True,
    )


def _drop_rule_lines(text):
    """Remove horizontal-rule lines ("---", "***", "___"), which a callout
    would show as literal text. The narrative ends with one."""
    import re
    return "\n".join(
        line for line in text.split("\n")
        if not re.fullmatch(r"\s*([-*_])(\s*\1){2,}\s*", line)).strip()


def _split_narrative(narrative):
    """Split the narrative into summary and recommended actions.

    The per-account prose is skipped because the triage cards present
    the same information in a more structured format.
    """
    sections = [_drop_rule_lines(s) for s in narrative.split("\n---\n")]
    sections = [s for s in sections if s]
    summary = sections[0] if sections else ""
    if summary.startswith("# "):
        newline = summary.find("\n")
        if newline >= 0:
            summary = summary[newline:].strip()
    actions = ""
    for section in sections[1:]:
        if "RECOMMENDED ACTIONS" in section:
            actions = section
            break
    return summary, actions


def _render_triage_cards(matched, missing):
    import html as _html
    sorted_entries = sort_by_priority(list(matched.values()))
    for entry in sorted_entries:
        fields = [
            ("Headline", entry.get("headline", "")),
            ("Assessment", entry.get("assessment", "")),
            ("Story", entry.get("story", "")),
            ("Hypothesis", entry.get("hypothesis", "")),
            ("Confidence", entry.get("confidence", "")),
        ]
        body_html = "".join(
            '<p class="sc-card-field">'
            '<span class="sc-card-label">{}</span> '
            '{}</p>'.format(label, _html.escape(str(value)))
            for label, value in fields
        )
        with st.container(border=True):
            st.markdown(
                '<div class="sc-card-header">'
                '{badge} '
                '<span class="sc-card-account">{account}</span>'
                '</div>'
                '{body}'.format(
                    badge=priority_badge_html(
                        entry.get("priority", "LOW")),
                    account=escape_text(entry.get("account", "")),
                    body=body_html,
                ),
                unsafe_allow_html=True,
            )

    for name in missing:
        with st.container(border=True):
            st.markdown(
                '<div class="sc-card-header">'
                '<span class="sc-card-account">{account}</span>'
                '</div>'.format(account=escape_text(name)),
                unsafe_allow_html=True,
            )
            st.caption(
                "No assessment returned by the model for this account.")


# =============================================================================
# SIGN-OFF (after Project 6: the rule and its messages live in src/signoff.py)
# =============================================================================

# The sign-off that stands (a SignOff) and the result it was signed for (a
# fingerprint), the two boxes, the name kept while the section is not drawn,
# the result the SIGN box was typed for, and the last refusal
_SIGNED_OFF_KEY = "cs_signed_off"
_SIGNED_FOR_KEY = "cs_signed_for"
_REVIEWER_KEY = "cs_reviewer"
_NAME_KEPT_KEY = "cs_reviewer_kept"
_SIGN_KEY = "cs_sign"
_SIGN_FOR_KEY = "cs_sign_for"
_REFUSAL_KEY = "cs_signoff_refusal"
# The reviewer's note that stands (a Note) and the run it was written for,
# the note box, and the last refusal (Step 11). Step 11c: the note belongs
# to the run, not to the thresholds; at other thresholds the result is
# stale, and the note stays
_NOTE_KEY = "cs_note"
_NOTE_FOR_KEY = "cs_note_for"
_NOTE_TEXT_KEY = "cs_note_text"
_NOTE_TEXT_FOR_KEY = "cs_note_text_for"
_NOTE_REFUSAL_KEY = "cs_note_refusal"
# Its drafts (Step 11): every draft of the run, the first included, as
# lib/redraft.py builds them; the run they are for (Step 11c); each draft's
# narrative, triage entries and matched cards, by its n; and the last
# redraft's failure code, shown once
_DRAFTS_KEY = "cs_drafts"
_DRAFTS_FOR_KEY = "cs_drafts_for"
_PARTS_KEY = "cs_draft_parts"
_REDRAFT_FAILED_KEY = "cs_redraft_failed"
_REDRAFT_REFUSED_KEY = "cs_redraft_refused"   # why a press was refused, shown once
# Under Redraft with this note, with no key in the sidebar
NO_KEY_FOR_REDRAFT = "Paste your API key in the sidebar to ask for a redraft."
DIFF_CAPTION = ("The changes from the current text: removed words are struck "
                "through, added words are underlined.")

_SIGN_MEANS = ("Signing says you have read the result against the figures "
               "above. The figures come from Python. The figure check flags "
               "numbers and direction words in the model's wording that the "
               "figures do not support; it never blocks, and signing "
               "acknowledges every flag listed below.")


def _thresholds_key(eff_at, eff_gt, eff_zc, eff_nz):
    """The effective thresholds as one comparable text: those a triage was
    run at, or those on screen now (the ones the PDF prints)."""
    return json.dumps({"account_thresholds": eff_at, "global_threshold": eff_gt,
                       "z_cutoff": eff_zc, "near_zero": eff_nz},
                      sort_keys=True, default=float)


def _result_fingerprint(state, flagged, thresholds):
    """The result as the live PDF prints it, as one hash: the run (its number
    and the model's triage), the flagged accounts with their figures, and
    the effective thresholds. A sign-off stands only while this is
    unchanged."""
    text = json.dumps({
        "run": state["run"], "narrative": state["narrative"],
        "matched": state["matched"], "missing": state["missing"],
        "tokens": [state["tok_in"], state["tok_out"]],
        "stop_reason": state["stop_reason"],
        "flagged": flagged, "thresholds": thresholds,
    }, sort_keys=True, default=str)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _standing_signoff(result):
    """The sign-off that stands for this result, or None. One made for
    another result no longer applies: this is a new DRAFT, the name stays
    filled in and the SIGN box is cleared. The SIGN box is also cleared
    whenever the result it was typed for changes (a new run)."""
    ss = st.session_state
    signed = ss.get(_SIGNED_OFF_KEY)
    if signed is not None and ss.get(_SIGNED_FOR_KEY) != result:
        del ss[_SIGNED_OFF_KEY]
        del ss[_SIGNED_FOR_KEY]
        ss[_NAME_KEPT_KEY] = signed.name
        signed = None
    if ss.get(_SIGN_FOR_KEY) != result:
        ss[_SIGN_KEY] = ""
        ss[_SIGN_FOR_KEY] = result
    return signed


def _keep_name():
    """Keep the typed name under a key of its own: a box that is not drawn
    (no triage on screen, or a FINAL) loses its value."""
    st.session_state[_NAME_KEPT_KEY] = st.session_state.get(_REVIEWER_KEY, "")


def _standing_drafts(state):
    """The drafts of the run on screen: for a new run, one, its narrative
    and triage. They belong to the run (Step 11c): thresholds moved away and
    back leave them, and their attempts, as they were. Run before the triage
    is drawn."""
    ss = st.session_state
    if ss.get(_DRAFTS_FOR_KEY) != state["run"]:
        ss[_DRAFTS_KEY] = [redraft.first_draft(
            state["signed_text"], figures.flag_records(state["figure_flags"]),
            system=state.get("system_prompt", ""), user=state.get("user_prompt", ""),
            model_asked=MODEL, model_served=state["model"],
            input_tokens=state["tok_in"], output_tokens=state["tok_out"],
            seconds=state.get("seconds"))]
        ss[_PARTS_KEY] = {1: {"narrative": state["narrative"],
                              "triage": state.get("triage_json"),
                              "matched": state["matched"]}}
        ss[_DRAFTS_FOR_KEY] = state["run"]
    return ss[_DRAFTS_KEY]


def _note_for(run):
    """The note that stands for this run, or None, read only (Step 11c)."""
    ss = st.session_state
    return ss.get(_NOTE_KEY) if ss.get(_NOTE_FOR_KEY) == run else None


def _shown(state):
    """The triage as shown, printed and signed: the current draft's
    narrative, triage entries, flags and text (the first draft's, until a
    redraft is used). Step 11c: the flags add the earlier-note flag when the
    note the text was redrafted with has been replaced, and the tokens are
    every call's, each redraft attempt's added to the run's, failures
    included."""
    ss = st.session_state
    drafts = ss[_DRAFTS_KEY]
    current = redraft.current(drafts)
    parts = ss[_PARTS_KEY][current["n"]]
    more_in, more_out = redraft.redraft_tokens(drafts)
    return dict(state, narrative=parts["narrative"], matched=parts["matched"],
                figure_flags=redraft.flags_shown(current, _note_for(state["run"])),
                signed_text=current["text"], draft_n=current["n"],
                tok_in=state["tok_in"] + more_in, tok_out=state["tok_out"] + more_out)


def _same_accounts(before, after):
    """A redraft's triage keeps the form (triage_in_form): no JSON block if
    the draft had none, else a list of objects for the same accounts in the
    same order."""
    if before is None or after is None:
        return before is None and after is None
    return triage_in_form(after) and (
        [entry.get("account") for entry in before]
        == [entry.get("account") for entry in after])


def _redraft(state, note, client, run_figures, flagged):
    """One redraft of the current narrative and triage with the note (Step
    11), in one call, never retried. The model is given the triage the
    reviewer would sign now, in the reply form the app reads (triage_reply,
    Step 11c): the narrative, then the fenced json block. The reply must keep
    the JSON form
    and the same accounts in the same order, else it is triage_not_in_form;
    a redraft that keeps them is checked against the run's own figures, as
    the first was. Returns the failure code, or None."""
    ss = st.session_state
    drafts = ss[_DRAFTS_KEY]
    parent = redraft.current(drafts)
    parent_parts = ss[_PARTS_KEY][parent["n"]]
    system, user, reply, seconds = redraft.ask(
        client, state.get("system_prompt", ""), state.get("user_prompt", ""),
        triage_reply(parent_parts["narrative"], parent_parts["triage"]), note)
    text = figure_check = outcome = None
    if reply.ok:
        narrative = strip_json_block(reply.text)
        try:
            triage_json = parse_triage_json(reply.text)
        except TriageNotInForm:
            triage_json = None
        if _same_accounts(parent_parts["triage"], triage_json):
            text = triage_text(narrative, triage_json)
            figure_check = figures.flag_records(
                figures.check_triage(narrative, triage_json, run_figures))
            matched, _ = match_triage_to_flagged(triage_json, flagged)
        else:
            outcome = TRIAGE_NOT_IN_FORM_CODE
    entry = redraft.redraft_entry(
        drafts, parent_text=parent["text"], note=note, system=system, user=user,
        result=reply, seconds=seconds, text=text, figure_check=figure_check,
        outcome=outcome)
    drafts.append(entry)
    if text is not None:
        ss[_PARTS_KEY][entry["n"]] = {"narrative": narrative, "triage": triage_json,
                                      "matched": matched}
    keep_drafts(state["run"], redraft.records(drafts))
    return None if text is not None else entry["outcome"]


def _press_redraft(result, redraw):
    """Redraft with this note (on_click). It runs before the page is drawn,
    as Sign off does, so the boxes below it keep what was typed in them. The
    rule decides first: a press on a refused button is refused, and nothing
    is sent. Then one call, never retried."""
    ss = st.session_state
    state, client, run_figures, flagged, _missing, stale = redraw
    drafts = ss[_DRAFTS_KEY]
    note = _note_for(state["run"])
    signed = _SIGNED_OFF_KEY in ss and ss.get(_SIGNED_FOR_KEY) == result
    why = redraft.refusal(signed=signed, note=note, drafts=drafts, stale=stale)
    if why is None and redraft.waiting(drafts) is not None:
        why = CHOOSE_FIRST
    if why is None and client is None:
        why = NO_KEY_FOR_REDRAFT
    if why is not None:
        ss[_REDRAFT_REFUSED_KEY] = why
        return
    with st.spinner("Asking the model for a redraft..."):
        ss[_REDRAFT_FAILED_KEY] = _redraft(state, note, client, run_figures, flagged)


def _choose(run, n, use):
    """Use the redraft, or Keep the current text (on_click). The choice is
    never undone; a further redraft can be asked for, up to the limit."""
    drafts = st.session_state[_DRAFTS_KEY]
    redraft.choose(drafts, n, use)
    keep_drafts(run, redraft.records(drafts))


def _render_waiting(run, missing, note):
    """The redraft waiting for the reviewer's choice, as Redraft N (its
    attempt): its narrative and triage, its changes from the current text,
    its own box, and Use the redraft or Keep the current text. note is the
    note that stands: the box adds the earlier-note flag once the note the
    redraft was asked with is replaced (Step 11c)."""
    ss = st.session_state
    drafts = ss[_DRAFTS_KEY]
    entry = redraft.waiting(drafts)
    if entry is None:
        return
    parts = ss[_PARTS_KEY][entry["n"]]
    st.markdown("#### Redraft {}".format(entry["n"] - 1))
    summary, actions = _split_narrative(parts["narrative"])
    if summary:
        _render_narrative(summary)
    _render_triage_cards(parts["matched"], missing)
    if actions:
        _render_narrative(actions)
    st.caption(DIFF_CAPTION)
    st.markdown("<div class='sc-redraft-diff'>{}</div>".format(
        diff_html(redraft.current(drafts)["text"], entry["text"]).replace("$", "&#36;")),
        unsafe_allow_html=True)
    st.markdown(figure_box_html(redraft.flags_shown(entry, note)), unsafe_allow_html=True)
    use, keep = st.columns(2)
    use.button(redraft.USE, key="cs_use_redraft", type="primary", on_click=_choose,
               args=(run, entry["n"], True))
    keep.button(redraft.KEEP, key="cs_keep_text", on_click=_choose,
                args=(run, entry["n"], False))


def _sign_off(run, result, outstanding, links, note):
    """The Sign off button (on_click, as in Project 6). The rule decides; the
    page keeps the sign-off, the result it was signed for, and adds it to
    the run's row in the session audit, with links (Step 9: every flag
    acknowledged, the run's input files, the signed text's SHA-256; Step 11:
    the note's SHA-256) and the note that stands, or none."""
    ss = st.session_state
    drafts = ss.get(_DRAFTS_KEY, [])
    if drafts and redraft.waiting(drafts) is not None:
        ss[_REFUSAL_KEY] = CHOOSE_FIRST
        return
    signed, refusal = sign_off(ss.get(_REVIEWER_KEY), ss.get(_SIGN_KEY),
                               already_signed=_SIGNED_OFF_KEY in ss)
    if refusal:
        ss[_REFUSAL_KEY] = refusal
        return
    ss[_SIGNED_OFF_KEY] = signed
    ss[_SIGNED_FOR_KEY] = result
    # Step 11: the drafts, the first included, and the draft signed
    sign_run(run, signed, outstanding, dict(
        links, reviewer_note=None if note is None else note.record(),
        drafts=redraft.records(drafts),
        signed_draft=redraft.current(drafts)["n"] if drafts else 1))


def _standing_note(run):
    """The note that stands for this run, or None. A note written for
    another run stays on its own audit row: a new run is a new DRAFT with
    no note. The note box is cleared whenever the run changes (Step 11).
    Step 11c: the note belongs to the run, so thresholds moved away and
    back leave it as it was."""
    ss = st.session_state
    note = ss.get(_NOTE_KEY)
    if note is not None and ss.get(_NOTE_FOR_KEY) != run:
        del ss[_NOTE_KEY]
        del ss[_NOTE_FOR_KEY]
        note = None
    if ss.get(_NOTE_TEXT_FOR_KEY) != run:
        ss[_NOTE_TEXT_KEY] = ""
        ss[_NOTE_TEXT_FOR_KEY] = run
    return note


def _add_note(run, result):
    """The Add note button (on_click). The rule in src/review_note.py
    decides; the page keeps the note and the result it was written for, and
    puts it on the run's row in the session audit. A note added again
    replaces the one before, which the row keeps in notes_replaced. The
    flags, the box and what signing acknowledges do not change, but for the
    earlier-note flag on a redraft asked with the note replaced (Step
    11c)."""
    ss = st.session_state
    note, refusal = add_note(
        ss.get(_REVIEWER_KEY), ss.get(_NOTE_TEXT_KEY),
        already_signed=(_SIGNED_OFF_KEY in ss and ss.get(_SIGNED_FOR_KEY) == result))
    if refusal:
        ss[_NOTE_REFUSAL_KEY] = refusal
        return
    replaced = _note_for(run)
    ss[_NOTE_KEY] = note
    ss[_NOTE_FOR_KEY] = run
    keep_note(run, note.record(), None if replaced is None else replaced.record())


def _render_note(run, result, signed, redraw=None):
    """The Reviewer's note section for the live triage (Step 11), under the
    triage and its box: what a note is, the note that stands, then the box
    to write one, Add note, and Redraft with this note, with the redraft
    waiting for the reviewer's choice under it. The name is the Sign-off
    section's. Once signed, the note is read only. Returns the note that
    stands. redraw is (state, client, the run's figures, the flagged
    accounts, missing, stale) for the redraft."""
    ss = st.session_state
    note = _standing_note(run)
    refusal = ss.pop(_NOTE_REFUSAL_KEY, None)
    failed = ss.pop(_REDRAFT_FAILED_KEY, None)
    refused = ss.pop(_REDRAFT_REFUSED_KEY, None)
    st.markdown("#### " + NOTE_HEADING)
    st.markdown(NOTE_MEANS)
    if note is not None:
        st.markdown(note_html(note), unsafe_allow_html=True)
    if signed is None:
        st.text_area("Note", key=_NOTE_TEXT_KEY, max_chars=NOTE_LIMIT,
                     help="Added under the reviewer name in the Sign-off section "
                          "below. Adding a note again replaces it.")
    st.button("Add note", key="cs_add_note", on_click=_add_note,
              args=(run, result), disabled=signed is not None)
    # The redraft (Step 11): offered while no redraft waits for a choice
    drafts = ss.get(_DRAFTS_KEY, [])
    if redraw is not None and redraft.waiting(drafts) is None:
        _state, client, _figures, _flagged, _missing, stale = redraw
        why = redraft.refusal(signed=signed is not None, note=note, drafts=drafts,
                              stale=stale)
        if why is None and client is None:
            why = NO_KEY_FOR_REDRAFT
        st.button(redraft.BUTTON, key="cs_redraft", disabled=why is not None,
                  on_click=_press_redraft, args=(result, redraw))
        if why is not None and why != NOTE_SIGNED_REFUSAL:
            st.caption(why)
    if signed is not None:
        st.caption(NOTE_SIGNED_REFUSAL)
    for line in (refusal, refused):
        if line:
            st.warning(line)
    if failed:
        st.warning(model_failure_message(failed))
    if redraw is not None:
        _render_waiting(run, redraw[4], note)
    return note


def _download_pdf(signed, pdf, pdf_error, file_name):
    """The review PDF: the DRAFT PDF, or the FINAL PDF once signed. If it
    could not be built, its plain message shows in its place."""
    if pdf is None:
        st.error("The review PDF could not be built. {}".format(pdf_error))
        return
    st.download_button(
        label=("Download the FINAL PDF" if signed is not None
               else "Download the DRAFT PDF"),
        data=pdf,
        file_name=file_name,
        mime="application/pdf",
    )


def _render_signoff(run, result, signed, stale, outstanding, *, pdf,
                    pdf_error, pdf_name, flags, links, note=None):
    """The Sign-off section: DRAFT with the boxes and the button, or FINAL
    and read only, each with its PDF in Project 4's order. Stale (the
    thresholds on screen are not those the triage was run at) keeps the
    button disabled. Step 9: the DRAFT summary lists every flag the figure
    check raised (flags), and a sign-off keeps links; Step 11: and the note
    that stands (note)."""
    ss = st.session_state
    refusal = ss.pop(_REFUSAL_KEY, None)

    st.markdown("---")
    st.markdown("#### Sign-off")
    st.markdown(_SIGN_MEANS)

    if signed is not None:
        st.markdown("{}&nbsp; {}".format(
            status_chip_html(FINAL), html.escape(signed.line)),
            unsafe_allow_html=True)
        if refusal:
            st.warning(refusal)
        _download_pdf(signed, pdf, pdf_error, pdf_name)
        st.caption(SCOPE_NOTE)
        return

    st.markdown(status_chip_html("draft"), unsafe_allow_html=True)
    if outstanding:
        st.markdown("Outstanding before you sign:")
        st.markdown("\n".join("{}. {}".format(i, line) for i, line
                              in enumerate(outstanding, start=1)))
    else:
        st.markdown("Nothing is outstanding.")
    st.markdown(figure_box_html(flags), unsafe_allow_html=True)
    if _NAME_KEPT_KEY in ss:
        ss[_REVIEWER_KEY] = ss[_NAME_KEPT_KEY]
    waiting = bool(ss.get(_DRAFTS_KEY)) and redraft.waiting(ss[_DRAFTS_KEY]) is not None
    st.text_input("Reviewer name", key=_REVIEWER_KEY, on_change=_keep_name)
    st.text_input(WORD_LABEL, key=_SIGN_KEY, help=WORD_HELP)
    st.button("Sign off", key="cs_signoff", type="primary", on_click=_sign_off,
              args=(run, result, outstanding, links, note), disabled=stale or waiting)
    if stale:
        st.caption(STALE_CAPTION)
    if waiting:
        st.caption(CHOOSE_FIRST)
    st.caption(SCOPE_NOTE)
    if refusal:
        st.warning(refusal)
    _download_pdf(None, pdf, pdf_error, pdf_name)


# =============================================================================
# KEYLESS EXAMPLE (cached)
# =============================================================================

@st.cache_data
def _load_example():
    return load_example()

example = _load_example()


with tab_live:
    st.markdown("---")

    # =========================================================================
    # AI TRIAGE: the live path (the worked example has its own tab)
    # =========================================================================

    st.markdown("#### AI triage")
    st.caption(
        "Run the AI agent to triage the flagged accounts: rank by priority, "
        "judge timing versus permanent, and hypothesise a likely cause. "
        "One model call per click.")

    fingerprint = triage_fingerprint(flagged)

    # A triage whose flagged set is not the one on screen is not drawn: no
    # triage is ever shown beside accounts it was not run on. Step 11c: it is
    # kept, with its note, drafts and attempts, and drawn again once the
    # flagged set is its own; the sign-off resets while it is hidden. Run AI
    # triage at another set is a new result, which replaces it, so the sets
    # are compared after the button. The line saying so keeps its place,
    # above the button.
    def _other_set():
        return ("triage_state" in st.session_state
                and st.session_state["triage_state"]["fingerprint"] != fingerprint)

    _set_changed_line = st.empty()

    if n_flagged == 0:
        st.info(
            "No accounts flagged at the current thresholds. "
            "Nothing to triage.")
    elif client is None:
        st.info(
            "Paste your Anthropic API key in the sidebar to run "
            "a live triage.")
    else:
        run_clicked = st.button("Run AI triage", key="run_triage",
                                type="primary")
        if run_clicked:
            with st.spinner("Running AI triage..."):
                try:
                    system_prompt, user_prompt = build_prompt(
                        flagged, DEFAULT_ENTITY, CLOSE_PERIOD)
                    # The one model call (src/model_call.py, Step 9a); a
                    # failure, a refusal, a reply cut off or one with no
                    # text raises ModelCallFailed with one plain line
                    _started = time.monotonic()
                    reply = call_claude(system_prompt, user_prompt,
                                        client=client)
                    _seconds = round(time.monotonic() - _started, 1)
                except (RuntimeError, Exception) as exc:
                    st.error(friendly_message(exc))
                else:
                    text = reply.text
                    tok_in, tok_out = reply.input_tokens, reply.output_tokens
                    stop_reason = reply.stop_reason
                    narrative = strip_json_block(text)
                    triage_json = parse_triage_json(text)
                    if triage_json is None:
                        matched = {}
                        missing_names = [f["account"] for f in flagged]
                    else:
                        matched, missing_names = match_triage_to_flagged(
                            triage_json, flagged)
                    # The figure check over the narrative and each triage
                    # entry, against the figures of this scan (Step 9b),
                    # and the input files the run read (Step 9c)
                    input_files = run_input_files()
                    figure_flags = figures.check_triage(
                        narrative, triage_json, figures.build(
                            close_df, history, account_thresholds=eff_at,
                            global_threshold=eff_gt, z_cutoff=eff_zc,
                            near_zero=eff_nz, n_flagged=len(flagged)))
                    record_run(
                        flagged,
                        (eff_at, eff_gt, eff_zc, eff_nz),
                        file_sha256(CLOSE_FILE),
                        file_sha256(HISTORY_FILE),
                        tok_in, tok_out, stop_reason,
                        model=reply.costed_model, figure_flags=figure_flags,
                        input_files=input_files, narrative=narrative,
                        triage_json=triage_json,
                    )
                    # The run's number in the session audit list, and the
                    # thresholds it was run at, for the Sign-off section
                    st.session_state["triage_state"] = {
                        "fingerprint": fingerprint,
                        "narrative": narrative,
                        "matched": matched,
                        "missing": missing_names,
                        "tok_in": tok_in,
                        "tok_out": tok_out,
                        "stop_reason": stop_reason,
                        "model": reply.costed_model,
                        "figure_flags": figure_flags,
                        "input_files": input_files,
                        "signed_text": triage_text(narrative, triage_json),
                        "run": len(get_runs()),
                        "thresholds": _thresholds_key(
                            eff_at, eff_gt, eff_zc, eff_nz),
                        # The request, the triage entries and the seconds,
                        # for the drafts and a redraft's request (Step 11)
                        "system_prompt": system_prompt,
                        "user_prompt": user_prompt,
                        "triage_json": triage_json,
                        "seconds": _seconds,
                    }

        if "triage_state" in st.session_state and not _other_set():
            first = st.session_state["triage_state"]
            # The sign-off that stands for this result, decided before the
            # PDF is built. The triage on screen always matches the flags on
            # screen (one run on another flagged set is not drawn, above);
            # it is stale when the thresholds are no longer those it was run
            # at.
            _thresholds = _thresholds_key(eff_at, eff_gt, eff_zc, eff_nz)
            _result = _result_fingerprint(first, flagged, _thresholds)
            _signed = _standing_signoff(_result)
            _stale = first["thresholds"] != _thresholds
            # Step 11: the drafts; the triage on screen is the current one.
            # Step 11c: they and the note belong to the run, so at other
            # thresholds they stay, and the result is stale
            _standing_drafts(first)
            state = _shown(first)

            _summary = ""
            _actions = ""
            if state["narrative"]:
                _summary, _actions = _split_narrative(state["narrative"])
                if _summary:
                    _render_narrative(_summary)

            if state["missing"]:
                st.warning(
                    "The model did not return an assessment for: {}. "
                    "These accounts are flagged but have no triage "
                    "below.".format(", ".join(state["missing"])))

            _render_triage_cards(state["matched"], state["missing"])
            if _actions:
                _render_narrative(_actions)
            st.markdown(figure_box_html(state["figure_flags"]),
                        unsafe_allow_html=True)
            # Costed at the rates of the model that served it (Step 9a);
            # every call's tokens, each redraft attempt's added (Step 11c)
            st.caption(format_cost(state["tok_in"], state["tok_out"],
                                   model=state["model"]))

            # Step 11: the reviewer's note on this triage, and the redraft,
            # checked against this scan's figures
            _run_figures = figures.build(
                close_df, history, account_thresholds=eff_at,
                global_threshold=eff_gt, z_cutoff=eff_zc, near_zero=eff_nz,
                n_flagged=len(flagged))
            _note = _render_note(state["run"], _result, _signed, redraw=(
                first, client, _run_figures, flagged, state["missing"], _stale))
            _earlier = redraft.earlier(st.session_state[_DRAFTS_KEY], state["draft_n"])

            _dl_triage = list(state["matched"].values())
            # In UTC, as the signed line is, whatever the server's own zone
            _dl_ts = datetime.now(timezone.utc).strftime("%Y-%m-%d_%H-%M-%S")
            # A PDF that fails to build shows a plain message in the Sign-off
            # section; the CSV still downloads.
            _dl_pdf_error = None
            try:
                _dl_pdf = build_pdf_bytes(
                    state["narrative"], flagged, _dl_triage,
                    state["tok_in"], state["tok_out"],
                    effective_thresholds=(eff_at, eff_gt, eff_zc, eff_nz),
                    status_line=pdf_status_line(_signed),
                    model=state["model"], figure_flags=state["figure_flags"],
                    input_files=state["input_files"], note=_note,
                    earlier=_earlier)
            except Exception as exc:
                _dl_pdf = None
                _dl_pdf_error = friendly_message(exc)
            _dl_csv = build_csv_bytes(flagged, _dl_triage,
                                      state["input_files"])
            # The data stays a plain download; the review PDF is in Sign-off.
            st.download_button(
                label="Download anomalies CSV",
                data=_dl_csv,
                file_name="anomalies_{}.csv".format(_dl_ts),
                mime="text/csv",
            )

            # Step 9: what a sign-off of this run links up
            _links = lineage.signoff_links(
                flags=figures.flag_records(state["figure_flags"]),
                input_files_used=state["input_files"],
                signed_text=state["signed_text"],
                note_text=None if _note is None else _note.text)
            _render_signoff(state["run"], _result, _signed, _stale,
                            outstanding_lines(flagged), pdf=_dl_pdf,
                            pdf_error=_dl_pdf_error,
                            pdf_name="close_review_{}.pdf".format(_dl_ts),
                            flags=state["figure_flags"], links=_links, note=_note)

    if _other_set():
        _standing_signoff(None)
        _set_changed_line.info(
            "The flagged set changed. Run AI triage again to interpret "
            "the current accounts.")

with tab_example:
    if fingerprint == example["fingerprint"]:
        st.caption(
            "This is a captured model output at the default sensitivity, as "
            "the model wrote it except for edits made afterwards: \"EUR\" was "
            "added before three amounts, and \"absolute terms\" became \"euro "
            "terms\". Enter an API key in the sidebar to run live triage.")
        _ex_summary = ""
        _ex_actions = ""
        if example["narrative"]:
            _ex_summary, _ex_actions = _split_narrative(
                example["narrative"])
            if _ex_summary:
                _render_narrative(_ex_summary)
        _render_triage_cards(example["matched"], example["missing"])
        if _ex_actions:
            _render_narrative(_ex_actions)
        # Step 9b: the stored text never changes; the check runs over it
        st.markdown(figure_box_html(example["figure_flags"]),
                    unsafe_allow_html=True)
        # Costed at the rates of the model that wrote it (Step 9a)
        st.caption(format_cost(example["tokens_in"], example["tokens_out"],
                               model=example["model"]))
    elif n_flagged == 0:
        st.info(
            "No accounts flagged at the current thresholds. "
            "Nothing to triage.")
    else:
        # The controls are in the other tab, so the hint names it.
        if threshold_mode == "Sensitivity sliders":
            restore_hint = "Move the sliders in Run it yourself back to Medium"
        else:
            restore_hint = ("Restore the default custom threshold values in "
                            "Run it yourself")
        st.info(
            "The captured triage was produced at the default sensitivity. "
            "{} to see it, or enter an API "
            "key in the sidebar to run live triage.".format(restore_hint))

# -- Session audit -----------------------------------------------------------
audit_runs = get_runs()
if audit_runs:
    n_runs = len(audit_runs)
    with st.expander(
            "Session audit ({} run{})".format(
                n_runs, "s" if n_runs != 1 else "")):
        st.caption(
            "Session-only governance record. "
            "Cleared when the browser tab closes.")
        for i, record in enumerate(audit_runs):
            ts_display = record["timestamp"][:19].replace("T", " ") + " UTC"
            st.markdown("**Run {}** -- {}".format(n_runs - i, ts_display))
            st.markdown("{} account{} flagged: {}".format(
                record["n_flagged"],
                "s" if record["n_flagged"] != 1 else "",
                ", ".join(record["flagged_accounts"])))
            gt = record["effective_thresholds"]["global_threshold"]
            st.caption(
                "Global: {:.1%} band, {}{:,.0f} floor, {}{:,.0f} big move; "
                "z-cutoff {:.1f}; near-zero {}{:,.0f}".format(
                    gt["pct_band"],
                    CURRENCY_SYMBOL, gt["min_dollar_floor"],
                    CURRENCY_SYMBOL, gt["big_dollar"],
                    record["effective_thresholds"]["z_cutoff"],
                    CURRENCY_SYMBOL,
                    record["effective_thresholds"]["near_zero"]))
            st.caption("`{}`  `{}`".format(
                record["close_hash"][:30] + "...",
                record["history_hash"][:30] + "..."))
            # Every call's tokens, the redrafts' added (Step 11c); the row's
            # own token fields stay the first call's
            _more_in, _more_out = redraft.redraft_tokens(record.get("drafts") or [])
            st.caption(format_cost(record["tokens_in"] + _more_in,
                                   record["tokens_out"] + _more_out,
                                   model=record.get("model")))
            if record["requires_review"]:
                st.caption("Requires human review: **yes**")
            if record.get("status") == FINAL:
                _row_signed = SignOff(
                    record["signed_off_by"],
                    datetime.fromisoformat(record["signed_off_at"]))
                st.markdown("{}&nbsp; {}".format(
                    status_chip_html(FINAL), html.escape(_row_signed.line)),
                    unsafe_allow_html=True)
            if i < n_runs - 1:
                st.divider()

st.divider()
st.caption("Sample data only. All figures are illustrative.")
