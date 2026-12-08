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
The suite has **648 tests**, counted by its last full, passing run (`generated/test_counts.json`).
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
