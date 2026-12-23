# =============================================================================
# views/how_its_built.py: the technical and governance story
# =============================================================================
# Two audiences on one page. Part 1 is for a finance leader: why an AI-assisted
# anomaly scanner can be trusted (the separated layers, the flag-for-review
# model, the deterministic detection, the audit trail). Part 2 is for a
# technical evaluator: the pipeline, the detection rules, the every-account
# guarantee, and the safety properties. Matches the section order of Projects 1
# and 4 so the three read as a family.
# =============================================================================

import sys
from pathlib import Path

import streamlit as st

ROOT = Path(__file__).resolve().parent.parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from streamlit_app.lib.theme import inject_css, header_html
from streamlit_app.lib.governance_flow import governance_flow_html
from streamlit_app.lib.governance_lifecycle import governance_lifecycle_html
from streamlit_app.lib.pipeline_flow import pipeline_flow_html
from config import EFFORT, MODEL, MODEL_RATES_USD_PER_MTOK

st.markdown(inject_css(), unsafe_allow_html=True)


# -- Title --------------------------------------------------------------------
st.markdown(header_html(
    "How it's built",
    "The detection rules, the pipeline, determinism and lineage, and the "
    "review stance behind every scan."),
    unsafe_allow_html=True)
st.write(
    "This tool was built on one idea: an AI system that touches financial "
    "numbers has to earn trust before it earns time. The sections below "
    "explain how that idea shapes the design, first for a finance reader "
    "and then in technical detail.")

# ── Part 1: the trust story (finance reader) ─────────────────────────────────
st.markdown("---")
st.markdown("#### Why you can trust the numbers")

st.write(
    "The tool never lets the language model decide what is suspicious. "
    "That is the whole idea. A language model is good at reading a set of "
    "flagged variances and explaining them in clear prose. It is not a "
    "detection engine, and it is not asked to be one. Every flag you see "
    "is raised by deterministic Python, the same way a spreadsheet rule "
    "would raise it, and the same inputs and thresholds always produce the "
    "same flags.")

st.markdown("**The work happens in separated layers.**")
st.markdown(governance_flow_html(), unsafe_allow_html=True)
st.write(
    "You load the month-end close; Python runs the materiality and "
    "volatility tests against the thresholds you set and flags the "
    "outliers; the model reads the flagged accounts and triages each one "
    "with a priority, an assessment, and a hypothesis; and you review "
    "every flagged account, then sign off. The model never sees the "
    "unflagged accounts, never decides what is suspicious, and cannot "
    "remove a flag or suppress an account from the review.")

st.markdown("**Anything the data cannot support is flagged, not explained away.**")
st.write(
    "When a benchmark value is near zero, no percentage is computed. When "
    "an account has a flat history, the z-score test is skipped and the "
    "stable-moved check takes over. The tool does not ask the model to "
    "narrate around a number that is missing or suspect; it records the "
    "condition and leaves the judgement to you.")

st.markdown("**Every run leaves a record.**")
st.write(
    "Each run is written to an audit record with SHA-256 hashes of the "
    "input data, the effective thresholds actually used, the token usage, "
    "and a requires-review flag. The hashes are the lineage: they prove "
    "which data produced this triage, so a run can always be traced and "
    "reproduced. This is what a finance function needs before it will "
    "rely on a tool, assisted by AI or not. The record also keeps the model "
    "that served the run and the figure check's flags, and a sign-off keeps "
    "every flag acknowledged and the SHA-256 of the exact triage signed.")

st.markdown("**The reviewer's note and redraft.**")
st.write(
    "Before signing, the reviewer can add a note: their context beside the "
    "triage, with their name and the time. The note is a person's context, "
    "not data. It never clears a flag, it is printed in the PDF and kept with "
    "the sign-off, and it is read only once the result is signed. The reviewer "
    "can then ask the model for a redraft of the narrative and the triage in "
    "the light of the note, up to three times a result. The note reaches the "
    "model as data, in its own block after the instructions, and the model is "
    "told to say where it uses the note, to take no number from it and to "
    "ignore any part of it that asks to change the rules. A redraft must keep "
    "the same accounts in the same order. It is checked against the same "
    "figures as the first draft, and the box also flags a redraft that does "
    "not say which words come from the note. The reviewer sees the redraft "
    "with its changes marked and uses it or keeps the current text before "
    "signing; every draft stays on record, and the PDF lists the drafts not "
    "signed. The note and the drafts belong to the run, and only Run AI triage "
    "makes a new result: thresholds moved away and back leave them as they "
    "were. A threshold move makes the triage stale, so no redraft is asked "
    "for, or hides it while another set of accounts is flagged, until the "
    "thresholds come back. The model is given its draft in the "
    "reply form the app reads. If the note is replaced after a redraft was "
    "asked with it, that text carries one more flag, saying it was redrafted "
    "with an earlier note, until the note is put back word for word. The cost "
    "line counts every call made for the result, each redraft's included, a "
    "failed one too.")

st.info(
    "In one line: the model reads the flagged accounts and writes the "
    "triage; Python detects every anomaly and flags what needs a human; "
    "you review what is flagged, then sign off. The intelligence is at "
    "the edges, and the detection in the middle is deterministic and "
    "checkable.")

st.markdown("#### The governance lifecycle")
st.markdown(governance_lifecycle_html(), unsafe_allow_html=True)
st.write(
    "In a production deployment, review is the start of the record, not "
    "the end. Once a reviewer approves the triage, the approved version "
    "becomes the immutable record: it is what everyone reads afterwards, "
    "and it cannot be edited. A later change is issued as a new, "
    "separately approved version, and the original approved triage still "
    "stands unchanged. This live demo stops at a typed sign-off kept for "
    "the session: a named reviewer types SIGN, and the PDF turns from DRAFT "
    "to FINAL. It still does not store or lock anything, so no data is "
    "retained. The lifecycle diagram above shows the full model this design "
    "is built towards.")

# ── Part 2: the technical detail (engineer / evaluator) ──────────────────────
st.markdown("---")
st.markdown("#### The technical detail")

st.write(
    "The system is a small, layered pipeline. Each stage has one "
    "responsibility, and the boundary between the model and the "
    "deterministic code is deliberate and strict.")

st.markdown("**The pipeline.**")
st.markdown(pipeline_flow_html(), unsafe_allow_html=True)
st.caption(
    "The human gate between detection and triage is deliberate: the "
    "controller reviews the flags before choosing to invoke the AI.")

st.write(
    "The pipeline has four steps. **Load** reads the close actuals and "
    "the trailing account history from CSV files. **Detect** runs the "
    "materiality and volatility tests against the effective thresholds "
    "and produces the flagged set. The controller reviews the flags "
    "(adjusting sensitivity if needed) and decides whether to proceed. "
    "**Triage** sends the flagged accounts to Claude for interpretation. "
    "**Output** produces the review PDF, the anomalies CSV with a "
    "disposition column, and the audit record.")

st.markdown("---")


# -- Determinism and lineage -------------------------------------------------
st.markdown("#### Determinism and lineage")
st.write(
    "The detection engine is a pure function: it takes the close data, "
    "the history, the threshold parameters, the z-score cutoff, and the "
    "near-zero floor, and returns the flagged accounts. No randomness, "
    "no network calls, no side effects. The same inputs and the same "
    "thresholds always produce the same flags.")
st.write(
    "Each run records a governance trail:")

st.write(
    "- **Data hashes.** SHA-256 hashes of the close and history files, "
    "so the exact input is provable after the fact.\n"
    "- **Effective thresholds.** The materiality thresholds and volatility "
    "cutoff actually used, whether from the sensitivity sliders or set "
    "directly as custom thresholds.\n"
    "- **Tokens and cost.** The input and output token counts and an "
    "estimated cost.\n"
    "- **Requires-review flag.** Set when accounts are flagged, or when "
    "the triage is suspiciously short (under 110 words, counted in the "
    "narrative and the triage entries shown). A reply cut off at the token "
    "limit is never shown: the run stops with one plain line.")

st.markdown("---")


# -- The model and the figure check (Step 9) -----------------------------------
st.markdown("#### The model and the figure check")
_RATE_IN, _RATE_OUT = MODEL_RATES_USD_PER_MTOK[MODEL]
st.write(
    "The triage comes from {model}, run at effort {effort}, through one "
    "function that makes every model call. A reply is read by its stop reason "
    "first: a refusal, a reply cut off at the token limit, or a reply with no "
    "text shows one plain line and none of its text. A live run is costed at "
    "the rates of the model that served it: for {model}, USD {rin:g} per "
    "million input tokens and USD {rout:g} per million output tokens, read "
    "from Anthropic's pricing page on 6 December 2026. The worked example was "
    "written by an earlier model and keeps that model's rates.".format(
        model=MODEL, effort=EFFORT, rin=_RATE_IN, rout=_RATE_OUT))
st.write(
    "Every triage, live or the worked example, passes through the figure "
    "check before it is shown: the narrative, and each triage entry's "
    "headline, story and hypothesis. It is P7's check, byte for byte. It "
    "reads each number written in digits, with its units and sign, and the "
    "direction words (above, below, favourable, adverse, missed, offset and "
    "their kin), and compares them with the figures Python computed for the "
    "scan: each account's actual and its three benchmarks, its variance "
    "against each benchmark, its modified z-score and the thresholds it was "
    "scanned at. It flags for the reviewer and never blocks: the text is "
    "never changed. The flags show in the Figures and words to check box "
    "under the triage, after the narrative on the command line and in its "
    "text file, in the PDF, in the audit record and in the sign-off. The "
    "worked example has nothing flagged.")
st.markdown("Its limits:")
for _limit in (
        "Numbers spelt out in words are not read.",
        "A number binds to the nearest figure name in its clause: most of the "
        "worked example's numbers sit in clauses that name no account, so "
        "each is checked against every figure of the scan, not only its own "
        "account's.",
        "Offset words need a favourable and an adverse movement.",
        "The check knows budget, last year and forecast as comparators, so "
        "direction words against the prior month are not checked; the "
        "prior-month numbers are.",
        "A figure that falls exactly on a half is also accepted as the prompt "
        "rounds it, so at that half a written value with more places than the "
        "prompt shows can pass."):
    st.markdown("- " + _limit)

st.markdown("**The input hashes.**")
st.write(
    "Every run hashes its two input files, the close and the history, from "
    "their raw bytes (SHA-256). The audit record keeps them in full as "
    "input_files, beside the older close and history hashes, a new PDF "
    "prints the first 12 characters of each, and the anomalies CSV carries "
    "them in full. The sign-off record holds the same input hashes and the "
    "SHA-256 of the exact triage signed, so a signed result names the inputs "
    "it came from.")
st.write(
    "Every reply kind the model can give is tested on both call paths with a "
    "fake client, and no test reaches the network. CI runs the suite on "
    "Python 3.13 and 3.14 on every push.")

st.markdown("---")


# -- The every-account rule ---------------------------------------------------
st.markdown("#### The every-account rule")
st.write(
    "The model is asked to return an assessment for every flagged account. "
    "After the response arrives, the tool matches the model's output "
    "against the flagged set by normalised account name. If any flagged "
    "account is missing from the response, the tool surfaces it with a "
    "warning rather than hiding it. A missing account is always visible "
    "to the reviewer.")

st.markdown("---")


# -- The materiality rule in detail -------------------------------------------
st.markdown("#### Detection rules in detail")

st.markdown("**The three-part materiality rule.**")
st.write(
    "For each benchmark (prior, budget, forecast), the variance is "
    "material if: (a) the percentage clears the account's band AND the "
    "currency amount clears the floor, OR (b) the currency amount alone clears "
    "the \"big move\" threshold. Each account type has its own thresholds "
    "(Revenue and Personnel are tighter; discretionary costs are looser), "
    "with a global default for accounts without a specific override. The "
    "sensitivity slider scales all thresholds by a single factor.")

st.markdown("**The modified z-score.**")
st.write(
    "The tool uses the Iglewicz-Hoaglin modified z-score, which compares "
    "the current value to the median of the trailing twelve months, "
    "scaled by the median absolute deviation (MAD). This is resistant to "
    "outliers in the history: one extreme month does not drag the "
    "baseline the way a simple mean would. The volatility slider sets "
    "the cutoff directly.")

st.markdown("**Near-zero guard.**")
st.write(
    "When a benchmark value is below the near-zero floor, no percentage "
    "is computed. This prevents a tiny or zero base from producing a "
    "misleading large percentage. The dollar variance is still computed "
    "and can still trigger the big-move rule.")

st.markdown("---")


# -- Governance stance --------------------------------------------------------
st.markdown("#### Flag-for-review governance")
st.write(
    "The AI's output is explicitly framed as hypotheses for a human to "
    "verify. The model's system prompt instructs it to assess every "
    "flagged account, to state its confidence, and to avoid presenting "
    "its judgement as fact. The review PDF, the anomalies CSV, and the "
    "session audit trail are designed so the controller has a complete "
    "record of what was flagged, at what sensitivity, from which data, "
    "and what the model said, before signing off on any disposition.")

st.write(
    "The tool is an aid to the review, not a replacement for it. The "
    "controller decides what needs action.")

st.divider()
st.caption("Sample data only. All figures are illustrative.")
