# =============================================================================
# config.py: Anomaly Detection and Alert Agent
# =============================================================================

import os
from pathlib import Path
from dotenv import load_dotenv

load_dotenv()

# Optional at import time. The CLI validates it when building its client
# (see src/step3); the web supplies a per-session key via the key gate.
ANTHROPIC_API_KEY = os.environ.get("ANTHROPIC_API_KEY")

# The model block (Step 9a). The only file that names a model. A request with
# no thinking field runs with adaptive thinking on this model, and MAX_TOKENS
# covers the thinking and the text together. EFFORT is sent as
# output_config={"effort": EFFORT}; no sampling parameter is ever sent.
MODEL      = "claude-sonnet-5-5"
EFFORT     = "medium"
MAX_TOKENS = 16000

# The model that wrote the stored worked example (data/sample_triage.json and
# docs/sample_output.txt). Those files stay byte for byte and do not name it,
# so it is kept here; the example's cost line is costed at its rates.
EXAMPLE_MODEL = "claude-sonnet-4-6"

# Cost-estimate rates. These are an ESTIMATE input, not a bill; Anthropic's
# metering is authoritative. USD per million tokens, (input, output), per
# model, read on 6 December 2026 from Anthropic's pricing page. A live run is
# costed at the rates of the model that served it; the worked example at the
# rates of the model that wrote it.
MODEL_RATES_USD_PER_MTOK = {
    "claude-sonnet-5-5": (2.00, 10.00),
    "claude-sonnet-4-6": (3.00, 15.00),
}

# Assumed EUR/USD for display. The API bills in USD; this is a fixed assumption
# for the euro figure, clearly labelled as such wherever shown.
ASSUMED_USD_PER_EUR = 1.08

# The owner's live check (Steps 9h and 10e): what one run on the sample
# measured on 13 December 2026 (one call, the June triage), served by
# claude-sonnet-5-5 at effort medium, from the live check's results file. The output tokens
# include the thinking. Every cost or time sentence on a page is built
# from it and the rates above (streamlit_app/lib/cost.py); none is typed
# by hand.
LIVE_CHECK = {
    "date": "13 December 2026",
    "model": "claude-sonnet-5-5",
    "input_tokens": 1806,
    "output_tokens": 1139,
    "seconds": 8.0,
}

# The currency the tool DISPLAYS data figures in. Separate from the API cost
# estimate, which reports the Anthropic bill in EUR and USD.
CURRENCY_CODE = "EUR"
CURRENCY_SYMBOL = "€"

BASE_DIR   = Path(__file__).parent
DATA_DIR   = BASE_DIR / "data"
OUTPUT_DIR = BASE_DIR / "output"

CLOSE_FILE   = DATA_DIR / "close_actuals.csv"
HISTORY_FILE = DATA_DIR / "account_history.csv"
AUDIT_LOG    = OUTPUT_DIR / "audit_log.jsonl"

DEFAULT_ENTITY = "Valencia Operations"
CLOSE_PERIOD   = "2026-06"

# Benchmarks and what each one means (fed to the triage agent)
BENCHMARKS = ["prior", "budget", "forecast"]
BENCHMARK_MEANING = {
    "prior":    "flux and error check versus last month actual",
    "budget":   "performance versus plan",
    "forecast": "drift versus latest expectation",
}

# A benchmark below this is treated as near-zero: no percentage computed
NEAR_ZERO = 1000

# Three-part materiality thresholds. Per-account overrides a global default.
GLOBAL_THRESHOLD = {"pct_band": 0.10, "min_dollar_floor": 10000, "big_dollar": 50000}
ACCOUNT_THRESHOLDS = {
    "Revenue":        {"pct_band": 0.05, "min_dollar_floor": 20000, "big_dollar": 75000},
    "Personnel Cost": {"pct_band": 0.05, "min_dollar_floor": 15000, "big_dollar": 50000},
    "COGS":           {"pct_band": 0.08, "min_dollar_floor": 15000, "big_dollar": 60000},
}

# Modified z-score cutoff (Iglewicz-Hoaglin standard)
MODIFIED_Z_CUTOFF = 3.5
