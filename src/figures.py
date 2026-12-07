# =============================================================================
# src/figures.py: the figures a triage is checked against (Step 9b)
# =============================================================================
# The figure check (src/checks.py, P7's check, copied byte for byte) reads the
# digits, units, signs and direction words in a model's text and flags any
# that the figures Python computed do not support. It flags for the reviewer:
# it never blocks and never changes a sentence.
#
# This module builds those figures for one scan, from the close, the history
# and the thresholds the scan ran at, never from the model's text. For every
# account in the close: its actual and its three benchmarks (prior month,
# budget, forecast), as the close table shows them; its variance against each
# benchmark, as an amount and, where the benchmark is not near zero, as a
# percentage, as the prompt and the scan results give them; its modified
# z-score, where its history has one; and the thresholds it was scanned at.
# Then the scan's own numbers: the z-score cutoff and the near-zero floor
# (under every account's names, so a sentence naming an account can quote
# them), and the counts the prompt and the page give.
#
# The check knows budget, last year and forecast as comparators, so a
# variance against budget carries against="budget" and one against forecast
# against="forecast", with the account's polarity (more than budget is good
# on revenue, bad on a cost). A variance against the prior month carries
# against=None: its numbers are checked, its direction words are not.
#
# Each account's figures carry every name the app shows for it: the account,
# and the account with "and" for " & " (the stored triage writes "Travel and
# Ent"). No name is an ordinary short word: the check matches names in any
# case, so a figure named "IT" would bind to the pronoun "it".
#
# The labels (the entity's name, the period as the app writes it and its
# month name) are masked before the check reads a text, so their digits are
# never read as figures.
# =============================================================================

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

from config import (
    ACCOUNT_THRESHOLDS, BENCHMARKS, CLOSE_PERIOD, CURRENCY_CODE,
    DEFAULT_ENTITY, GLOBAL_THRESHOLD, MODIFIED_Z_CUTOFF, NEAR_ZERO,
)
from src.checks import COUNT, MONEY, PERCENT, Figure, Flag, check_text
from src.hashing import file_sha256
from src.step2_detection_engine import (
    safe_variance, thresholds_for, volatility_context,
)

CHECKS_FILE = Path(__file__).with_name("checks.py")

# Words the check would match in ordinary prose: no figure may be named one
SHORT_WORDS = ("a", "an", "as", "at", "by", "in", "is", "it", "of", "on", "or",
               "the", "to")

# What a variance against each benchmark is, to the check: budget and
# forecast are comparators it knows; the prior month is not one
AGAINST = {"prior": None, "budget": "budget", "forecast": "forecast"}

# The fields of a triage entry the model writes in prose, each checked
TRIAGE_FIELDS = ("headline", "story", "hypothesis")

NOTHING_TO_FLAG = "The figure check found nothing to flag."
BOX_TITLE = "Figures and words to check"


@dataclass(frozen=True)
class RunFigures:
    """The figures and labels one scan's triage is checked against."""
    figures: tuple
    labels: tuple
    currency: str = CURRENCY_CODE


def _dec(value, places) -> Decimal:
    return Decimal(str(round(float(value), places)))


# A money figure as the prompt writes it (Step 9h). The prompt gives each
# amount with Python's own formatting ("{:,.0f}" and "{:+,.0f}" in
# src/step3_triage_agent.py), which rounds half to even; the check rounds a
# figure half up at the precision written. The two differ only at an exact
# half (1,234.50 is written "1,234"), so there a money figure is also
# registered at the value the prompt shows. The check itself is unchanged.
PROMPT_MONEY_FORMAT = ".0f"


def _values(value, unit, places):
    """The values a figure is registered at: its own, to places; for money,
    also the value the prompt writes it at, where the check's own rounding of
    the first would not give that value."""
    own = _dec(value, places)
    if unit != MONEY:
        return (own,)
    shown = Decimal(format(float(value), PROMPT_MONEY_FORMAT))
    if own.quantize(shown, rounding=ROUND_HALF_UP) == shown:
        return (own,)
    return (own, shown)


def _is_revenue_line(account) -> bool:
    """More than a benchmark is good on an income line, bad on a cost."""
    return "revenue" in str(account).lower()


def account_names(account) -> tuple:
    """Every name the app shows for an account, each once, none a short word."""
    names = []
    for name in (account, str(account).replace(" & ", " and ")):
        name = " ".join(str(name or "").split())
        if (name and name.lower() not in SHORT_WORDS
                and name.lower() not in (n.lower() for n in names)):
            names.append(name)
    return tuple(names)


def period_labels(period) -> tuple:
    """The period as the app writes it ("2026-06") and its month name
    ("June 2026")."""
    labels = [period]
    try:
        labels.append(datetime.strptime(period, "%Y-%m").strftime("%B %Y"))
    except (TypeError, ValueError):
        pass
    return tuple(labels)


class _Builder:
    def __init__(self):
        self.figures: list[Figure] = []
        self._seen: set[Figure] = set()

    def add(self, names, value, unit, places=2, **kwargs):
        if value is None:
            return
        for name in names:
            for number in _values(value, unit, places):
                figure = Figure(name, number, unit, **kwargs)
                if figure not in self._seen:
                    self._seen.add(figure)
                    self.figures.append(figure)


def build(close_df, history, *, account_thresholds=ACCOUNT_THRESHOLDS,
          global_threshold=GLOBAL_THRESHOLD, z_cutoff=MODIFIED_Z_CUTOFF,
          near_zero=NEAR_ZERO, n_flagged=None, entity=DEFAULT_ENTITY,
          period=CLOSE_PERIOD) -> RunFigures:
    """The figures and labels for one scan: close_df is the close, history
    the trailing history ({account: [values]}), and the thresholds those the
    scan ran at. n_flagged is the number of accounts flagged (the prompt
    gives it)."""
    b = _Builder()
    every_name = []
    for _, row in close_df.iterrows():
        account, actual = row["account"], row["actual"]
        names = account_names(account)
        every_name.extend(names)
        higher_is_better = _is_revenue_line(account)
        b.add(names, actual, MONEY)
        for bench in BENCHMARKS:
            b.add(names, row[bench], MONEY)
            dollar, pct, _ = safe_variance(actual, row[bench], near_zero)
            polarity = ({"against": AGAINST[bench],
                         "higher_is_better": higher_is_better}
                        if AGAINST[bench] else {})
            b.add(names, dollar, MONEY, **polarity)
            if pct is not None:
                b.add(names, pct * 100, PERCENT, 4, **polarity)
        _, mz = volatility_context(actual, history.get(account, [actual]),
                                   z_cutoff)
        b.add(names, mz, COUNT, 4)
        t = thresholds_for(account, account_thresholds, global_threshold)
        b.add(names, t["pct_band"] * 100, PERCENT)
        b.add(names, t["min_dollar_floor"], MONEY)
        b.add(names, t["big_dollar"], MONEY)
    # The scan's own numbers, under every account's names
    b.add(every_name, z_cutoff, COUNT)
    b.add(every_name, near_zero, MONEY)
    # The counts the prompt and the page give
    if n_flagged is not None:
        b.add(("accounts flagged", "flagged accounts"), n_flagged, COUNT, 0)
    b.add(("accounts scanned",), len(close_df), COUNT, 0)
    if history:
        b.add(("trailing months",), len(next(iter(history.values()))), COUNT, 0)
    labels = tuple(label for label in (entity, *period_labels(period)) if label)
    return RunFigures(tuple(b.figures), labels)


def example_figures(close_df, history, n_flagged) -> RunFigures:
    """The worked example's figures: the sample close at the default
    thresholds, as the example was run."""
    return build(close_df, history, n_flagged=n_flagged)


def check(text, run: RunFigures) -> list[Flag]:
    """The figure check over one model text: the flags, in order. The text is
    never changed. strict_names is left at its default, False."""
    return check_text(text or "", run.figures, currency=run.currency,
                      labels=run.labels)


def check_triage(narrative, triage, run: RunFigures) -> list[Flag]:
    """The figure check over one triage: the narrative, then each triage
    entry's headline, story and hypothesis, each as its own text, in order."""
    flags = check(narrative, run)
    for entry in triage or []:
        for field in TRIAGE_FIELDS:
            flags.extend(check(str(entry.get(field) or ""), run))
    return flags


def flag_records(flags) -> list[dict]:
    """The flags as the audit line and the sign-off record keep them."""
    return [{"kind": f.kind, "text": f.text, "figure": f.figure,
             "reason": f.reason} for f in flags]


def checks_sha256() -> str:
    """SHA-256 of src/checks.py, the check that ran."""
    return file_sha256(CHECKS_FILE)


def figure_check_record(flags) -> dict:
    """The audit line's figure_check and checks_sha256."""
    return {"figure_check": flag_records(flags), "checks_sha256": checks_sha256()}


def box_lines(flags) -> list[str]:
    """The lines of the "Figures and words to check" box: one per flag, giving
    its own reason; or the one line that says nothing was flagged."""
    return [f.reason for f in flags] or [NOTHING_TO_FLAG]
