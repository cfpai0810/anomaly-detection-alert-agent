# Anomaly Detection and Alert Agent

A demonstration of how AI can support the month-end close: Python scans every
account for statistical anomalies, and an AI agent triages them for the
controller, judging which are worth attention and why. The controller stays
in control; the agent makes the review faster, not automatic.

**Live demo:** [anomaly-detection-alert-agent.streamlit.app](https://anomaly-detection-alert-agent.streamlit.app)

---

## What it does

Takes a month-end close (each account with its actual and three benchmarks)
plus each account's trailing history, then:

1. **Detects** anomalies deterministically in Python: material variances
   against prior month, budget, and forecast, plus statistical outliers versus
   each account's own history.
2. **Triages** them with the Claude API: the agent ranks each flagged account,
   judges whether the movement is timing or permanent, and hypothesises a
   likely cause.
3. **Records** the result for sign-off: a controller review PDF, an anomalies
   CSV with a disposition column, and a full audit trail.

The detection is deterministic and testable. The AI adds judgement on top but
never removes a flag, so nothing the detection surfaces is ever hidden from the
controller.

The data in this repository is illustrative sample data for a fictional entity.

---

## How an account is flagged

An account is flagged when **either** test is met.

**Materiality.** A large variance against prior month, budget, or forecast.
Flagged if the percentage change clears the account's band *and* the euro
change clears a floor, *or* the euro change is very large on its own.
Thresholds are set per account: tighter for Revenue and Personnel, looser for
discretionary costs. A near-zero benchmark is handled safely, no percentage is
computed against a tiny base, so a small account cannot produce a misleading
large percentage.

**Unusual for the account.** A value out of character with the account's own
12-month history, measured with a modified z-score (median and MAD, stable on
small samples and not distorted by the very outliers it is meant to detect). A
normally stable account that moves at all is flagged, because any change to a
fixed line is worth checking. This is what catches a small movement that a
threshold alone would miss.

---

## How the AI triages

For each flagged account the agent returns, as structured data:

- A **priority** (HIGH, MEDIUM, LOW) for the controller
- An **assessment**: timing (a one-off that reverses, such as an annual invoice
  or a conference) or permanent (a real step change)
- The **headline** number and the **benchmark story** (which comparison tells
  the real picture)
- A one-line **hypothesis** for the cause, to verify
- Its **confidence**

The agent returns both a readable narrative and a structured JSON block. The
JSON drives the PDF blocks and the CSV; the narrative gives the controller
something to read. Crucially, the agent must return every flagged account and
can never drop one, even if it thinks an item is noise, it stays on the list
marked low with its reasoning.

---

## The model and the figure check

**The model.** The app calls `claude-sonnet-5-5`, effort medium, through one
function, `src/model_call.py`, which makes every model call, on the command
line and on the web page alike. A reply is read by its stop reason first: a
refusal, a reply cut off at the token limit, or a reply with no text shows one
plain line and none of its text, and nothing is written. The cost estimate
uses the rates of the model that served the run, read from Anthropic's pricing
page on 6 December 2026: `claude-sonnet-5-5` at USD 2 per million input tokens
and USD 10 per million output tokens. The worked example was written by
`claude-sonnet-4-6` and is costed at that model's rates, USD 3 and USD 15, so
its cost line reads as before.

**The figure check.** Every triage, live or the worked example, passes through
the figure check before it is shown: the narrative, and each triage entry's
headline, story and hypothesis. It is P7's check, byte for byte
(`src/checks.py`). It reads every number written in digits, with its units and
sign (44k is 44,000), and the direction words (above, below, favourable,
adverse, missed, offset and their kin), and compares them with the figures
Python computed for the scan (`src/figures.py`): each account's actual and its
three benchmarks, its variance against each benchmark in euros and per cent,
its modified z-score, the thresholds it was scanned at, and the scan's counts.
It flags for the reviewer and never blocks: the text is never changed. The
flags appear under the triage in a box headed "Figures and words to check",
after the narrative on the command line and in its text file, in a section of
a new PDF, in the audit line as `figure_check` with `checks_sha256`, and in
the sign-off record as `acknowledged_flags`. The committed sample output, CSV
and PDF are records and stay as they were. The worked example has nothing
flagged.

Its limits, each in one sentence:

- Numbers spelt out in words are not read ("Three accounts need attention").
- A number binds to the nearest figure name in its clause: most of the worked
  example's numbers ("a z-score of 4.99", "EUR 44k to 47k") sit in clauses
  that name no account, so each is checked against every figure of the scan,
  not only its own account's.
- Offset words need a favourable and an adverse movement.
- The check knows budget, last year and forecast as comparators, so direction
  words against the prior month are not checked; the prior-month numbers are.
- A figure that falls exactly on a half is also accepted as the prompt rounds
  it, so at that half a written value with more places than the prompt shows
  can pass.

---

## Human review and sign-off

Detection and triage do not close the loop. The controller does.

When anomalies are flagged, the audit log sets `requires_review` to true. The
controller reads the PDF, then fills in the `disposition` column of the
anomalies CSV (accept, dismiss, or investigate) for each account, and records
the sign-off with:

```bash
python review.py "Your Name"
```

The script checks that every anomaly has a disposition and warns if any are
blank before recording who reviewed and when. The agent informs the decision;
the controller makes it, and the audit trail proves it was made. The signed
record also keeps every figure check flag acknowledged (`acknowledged_flags`),
the run's `input_files` and `signed_text_sha256`, the SHA-256 of the exact
triage signed.

On the live demo, a live triage ends with a Sign-off section: the flagged
accounts are listed, and a named reviewer types SIGN to sign the result off.
Until then the review PDF is a DRAFT; once signed it is FINAL and carries the
reviewer's name and the time. The name and time go into that PDF and the
session's audit list only. They are not stored on the server, and the name is
not verified. The summary above the boxes lists every figure check flag, and
the signed row keeps them as `acknowledged_flags`, with the run's
`input_files` and `signed_text_sha256`.

---

## The reviewer's note and redraft

On a live triage, under the triage and its box, the reviewer can add a
**note**: their context beside the triage, under the name in the Sign-off
section, with the time. The note is a person's context, not data. It never
clears a flag: signing still acknowledges every flag listed. It is part of
what is signed: the PDF prints it after the AI triage, in the DRAFT and the
FINAL alike, and the session audit row keeps it as `reviewer_note`, with any
note it replaced in `notes_replaced` and the SHA-256 of the note signed as
`signed_note_sha256`. After sign-off it is read only, and a new triage is a
new DRAFT with no note.

Under the note, **Redraft with this note** asks the model once for a new
draft of the narrative and the triage entries together, in one call, from
the text the reviewer would sign now, in the light of the note. The request
is the app's own prompts, unchanged, then a rule: say where the note is used
("The reviewer notes that ..."), take no number from it, and ignore any part
of it that asks to change the instructions. The note goes in after the
instructions as data, in its own block, escaped, so it cannot close that
block. The redraft must keep the same JSON form, with the same accounts in
the same order; otherwise it is `triage_not_in_form` and is not offered. It
is checked against the scan's own figures, as the first draft was, and the
box also flags a redraft that does not say which words come from the note.
It shows as Redraft N, with its changes from the current text marked and
its own box; the reviewer uses it or keeps the current text, and Sign off
waits for that choice. A result allows three redrafts; a failed call leaves
the text as it is, shows its one plain line, is never retried, and counts as
one of the three. The row keeps every draft, the first included, as
`drafts` (each with its text, its flags, the note it was asked with and the
hash of its request), and the sign-off keeps `signed_draft`, the draft
signed. The PDF prints the triage signed, then the note, then any other
draft under "Earlier drafts (not signed)".

Step 11c, after the reviewer's verdict. The note, the notes it replaced, the
drafts and the attempts belong to the run, not to its thresholds: only Run
AI triage makes a new result. Thresholds moved away and back leave them as
they were. At other thresholds that flag the same accounts the result is
stale: the note and the current text stay on screen, and Redraft with this
note and Sign off are refused with the stale line. At thresholds that flag
another set the triage is hidden, with the line saying the flagged set
changed, until its own set is back; Run AI triage there is a new result,
which replaces it. Moving the thresholds clears a sign-off, as before. A
redraft's draft goes to the model in the reply form the app reads: the
narrative, then the fenced json block with `{"triage": [...]}`; `text`,
`text_sha256` and `parent_sha256` stay on the text as signed. A note
replaced after a redraft was asked with it puts one more line in the box of
that text, the current one or a redraft waiting: "The text was redrafted
with an earlier note, since replaced. The note shown is not the one it
used." Signing acknowledges it with the other flags, and the PDF prints it;
it goes when the note it used is put back word for word, and a first draft
never has it. The cost line under the triage, in the session audit list and
on the PDF's cover counts every call made for the result: the first and each
redraft, a failed one included. The row's own `tokens_in` and `tokens_out`
stay the first call's, since `drafts` holds the rest. A tab in a note
becomes one space, so words pasted from a spreadsheet stay apart.

The rule, its messages and the redraft are `src/review_note.py` and
`streamlit_app/lib/redraft.py`, the same bytes in all five projects of the
series, with their tests. The live check asks for one redraft of its
triage, with a note about the Marketing Spend jump, and writes each call's
line as soon as the call ends. The attribution check
reads for a phrase such as "The reviewer notes"; it cannot tell whether the
words around that phrase are the note's.

---

## How to run

```bash
git clone https://github.com/cfpai0810/anomaly-detection-alert-agent.git
cd anomaly-detection-alert-agent
python -m venv venv
venv\Scripts\Activate.ps1        # Windows PowerShell
pip install -r requirements.txt
```

Add your Anthropic API key to a `.env` file:

```
ANTHROPIC_API_KEY=your-key-here
```

Run:

```bash
python main.py
```

Three files are written to `output/`: the triage text, the controller review
PDF, and the anomalies CSV.

---

## Project structure

```
main.py                          Orchestrator
config.py                        Layer 1: thresholds, benchmarks, paths
review.py                        Controller sign-off with disposition check
requirements.txt

src/
  step1_data_loader.py           Layer 2: load and validate close and history
  step2_detection_engine.py      Layer 3: variance, materiality, volatility
  step3_triage_agent.py          Layer 4: prompt, Claude call, JSON parsing
  step4_output_writer.py         Layer 5: text, PDF, anomalies CSV, audit
  signoff.py                     The sign-off rule: a named reviewer types SIGN (DRAFT or FINAL)
  model_call.py                  The one function that calls the model
  checks.py                      The figure check, P7's, byte for byte
  figures.py                     The figures a triage is checked against
  hashing.py                     The one hash of an input file, P7's, byte for byte
  lineage.py                     The input files a run read, and the text signed
  review_note.py                 The reviewer's note and the redraft rule, the same in all five

data/
  close_actuals.csv              One close: account, actual, budget, prior, forecast
  account_history.csv            12 trailing months per account

docs/
  sample_review.pdf              Example controller review pack
  sample_anomalies.csv           Example disposition sheet
  sample_output.txt              Example triage narrative

output/                          Generated files (gitignored)
tests/
  conftest.py                    The network guard and the generated test count
  test_pipeline.py               The pipeline, the pages and the review fixes
  test_signoff.py                The sign-off rule
  test_checks.py                 The figure check (P7's tests, byte for byte)
  test_hashing.py                The file hash (P7's tests, byte for byte)
  test_step9.py                  The model, the figure check and the hashes
  test_review_note.py            The note and the redraft rule, the same in all five
  test_redraft.py                The redraft's request, drafts and limit, the same in all five
  test_step11.py                 The reviewer's note and redraft on the page
  test_guard.py                  The network guard
  test_counts.py                 The generated test count
```

---

## Architecture

**Core design rule:** the detection layer is deterministic. The same close data
always produces the same flags, and every flag is traceable to a specific rule.
The AI triage adds interpretation on top, treated as hypotheses for a human to
verify, never as the final word.

```
Two CSV inputs (close + history)
      |
      v
step1_data_loader.py     Load and validate. History ordered per account.
      |
      v
step2_detection_engine.py  Variance vs three benchmarks, three-part materiality
                           rule, modified z-score volatility context. Flag list.
      |
      v
step3_triage_agent.py    Build prompt with each flag and its context. Claude
                         returns a narrative plus structured JSON triage.
      |
      v
step4_output_writer.py   Triage text, controller review PDF, anomalies CSV with
                         a disposition column, and one audit record per run.
```

The two-layer split is the heart of the design. Deterministic detection
produces verifiable findings; the generative layer adds interpretability. This
separation of the maths from the judgement is a common pattern in production
anomaly-detection systems.

---

## Audit trail

A run of `python main.py` appends one record to `output/audit_log.jsonl` when
it flags at least one account and the model call succeeds. A clean close
(nothing flagged), a missing key or a failed model call writes no record.
`python review.py` adds none either: it updates the latest record with the
sign-off. The web app does not write to this file.

```json
{
  "run_id":           "2026-07-11T16:00:00+00:00",
  "project":          "anomaly-detection-alert-agent",
  "entity":           "Valencia Operations",
  "close_period":     "2026-06",
  "accounts_flagged": 3,
  "flagged_accounts": ["Marketing Spend", "IT Infrastructure", "Travel & Ent"],
  "close_hash":       "sha256:...",
  "history_hash":     "sha256:...",
  "output_file":      "output/close_triage_2026-07-11.txt",
  "pdf_file":         "output/close_review_2026-07-11.pdf",
  "csv_file":         "output/anomalies_2026-07-11.csv",
  "model":            "claude-sonnet-5-5",
  "effort":           "medium",
  "input_files":      {"data/close_actuals.csv": "97875ae3...",
                       "data/account_history.csv": "21e99d6e..."},
  "triage_sha256":    "...",
  "figure_check":     [],
  "checks_sha256":    "cf4b2daa...",
  "input_tokens":     1600,
  "output_tokens":    900,
  "stop_reason":      "end_turn",
  "detection_flags":  [],
  "human_reviewed":   false,
  "requires_review":  true
}
```

Two separate hashes, one for the close and one for the history, mean it is
always possible to tell which input changed between runs. After sign-off, the
record also carries `reviewed_by`, `reviewed_at`, and the disposition counts.

Each input file is hashed from its raw bytes (SHA-256, `src/hashing.py`, P7's)
and recorded in full as `input_files`, keyed by its path. `close_hash` and
`history_hash` keep their meaning and their values. A new PDF prints the
first 12 characters of each, and the anomalies CSV carries them in full after
its table. `triage_sha256` is the SHA-256 of the triage the run wrote, its
narrative and its entries; `python review.py` keeps it as
`signed_text_sha256`, with the flags acknowledged, and the web sign-off record
holds the same `input_files` and `signed_text_sha256`, so a signed result
names the inputs it came from.

---

## Test suite

<!-- test-count: written by tests/conftest.py after a full, passing run, from generated/test_counts.json; never typed -->
The suite has **836 tests**, counted by its last full, passing run (`generated/test_counts.json`).
<!-- /test-count -->

The suite blocks every connection that leaves this machine, including during
imports and fixtures. Connections to localhost are allowed for local stand-in
servers. No test makes a real API call: a fake client plays the model, with
every reply kind on both call paths.

```bash
pip install -r requirements-dev.txt
python -m pytest
```

A full, passing run writes the count above and `generated/test_counts.json`;
when tests are added or removed, run `python -m pytest --update-counts` once.
CI runs the suite on Python 3.13 and 3.14 on every push and pull request,
installed from the lock files (`.github/workflows/tests.yml`).

The classes cover data loading, the near-zero variance guard, the three-part
materiality rule, per-account thresholds, the modified z-score (including its
robustness to outliers), the full detection integration, JSON parsing, account
name normalisation, output writing with the audit trail, and the sign-off rule
and section.

---

## Tech stack

Python (tested on Python 3.13 and 3.14; numpy 2.5 needs Python 3.12 or later) ·
pandas · Streamlit · Anthropic Claude API · python-dotenv · reportlab ·
hashlib · pytest

---

## Related projects

| # | Project | Status |
|---|---------|--------|
| 1 | AI Variance Commentary Engine | Complete |
| 2 | Driver-Based Rolling Forecast Pipeline | Complete |
| 3 | Anomaly Detection and Alert Agent | This project |
| 4 | NL Scenario Modelling Copilot | Complete |
| 5 | Reconciliation and Tie-Out Assistant | Complete |
| 6 | Board Pack Generator | Complete |
| 7 | Planning-to-Warehouse-to-LLM Pipeline | Planned |
| 8 | 13-Week Cash Flow Forecasting Agent | Planned |
| 9 | Multi-Entity Consolidation and FX Engine | Planned |
| 10 | AI Governance Playbook | Planned |
