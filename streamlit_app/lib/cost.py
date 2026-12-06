# =============================================================================
# lib/cost.py - per-run cost ESTIMATE from token counts and config rates
# =============================================================================
# This is an ESTIMATE, never a bill. Anthropic's own metering is authoritative;
# every display frames the figure as an estimate and points the user to their
# Anthropic console for the real charge. Rates and the assumed FX live in config
# (one pair of rates per model), so there is one place to update.
#
# Pure functions only: no Streamlit, no IO, so they import and test cleanly.
# =============================================================================

from config import (
    MODEL,
    MODEL_RATES_USD_PER_MTOK,
    ASSUMED_USD_PER_EUR,
)


def rates_for(model):
    """(input, output) USD per million tokens for a model (Step 9a): the
    model's own rates in config.py, or, for a name the table does not hold
    whole (a dated name such as a model id with a date after it), the rates
    of the table's model it starts with. A model the table does not know is
    costed at the configured MODEL's rates."""
    if model in MODEL_RATES_USD_PER_MTOK:
        return MODEL_RATES_USD_PER_MTOK[model]
    for known in sorted(MODEL_RATES_USD_PER_MTOK, key=len, reverse=True):
        if model and model.startswith(known):
            return MODEL_RATES_USD_PER_MTOK[known]
    return MODEL_RATES_USD_PER_MTOK[MODEL]


def estimate_cost(tokens_in, tokens_out, model=MODEL):
    """Estimate the cost of a run from token counts and the rates of the
    model that served it (config.py, per model).

    Returns a dict: usd, eur, tokens_total, and the assumed rate used. This is an
    ESTIMATE, not a bill.
    """
    rate_in, rate_out = rates_for(model)
    usd = (tokens_in / 1_000_000.0) * rate_in \
        + (tokens_out / 1_000_000.0) * rate_out
    eur = usd / ASSUMED_USD_PER_EUR
    return {
        "usd": usd,
        "eur": eur,
        "tokens_total": tokens_in + tokens_out,
        "assumed_rate": ASSUMED_USD_PER_EUR,
    }


def format_cost(tokens_in, tokens_out, model=MODEL):
    """Human-readable cost line, at the rates of the model given (the one
    that served a live run, or the one that wrote the worked example). EUR
    primary, USD in parentheses, framed as an estimate. Sub-cent runs read
    'less than EUR 0.01', never 'EUR 0.00' and never false precision."""
    c = estimate_cost(tokens_in, tokens_out, model=model)
    total = c["tokens_total"]
    if c["eur"] < 0.01:
        eur_str = "less than EUR 0.01"
        usd_str = "less than USD 0.01"
    else:
        eur_str = "about EUR {:.2f}".format(c["eur"])
        usd_str = "about USD {:.2f}".format(c["usd"])
    return (
        "{:,} tokens ({:,} in + {:,} out). Estimated cost {} "
        "({} at an assumed {:.2f} USD/EUR). This is an estimate; your actual "
        "cost is billed by Anthropic.".format(
            total, tokens_in, tokens_out, eur_str, usd_str, c["assumed_rate"])
    )
