# =============================================================================
# lib/cost.py - per-run cost ESTIMATE from token counts and config rates
# =============================================================================
# This is an ESTIMATE, never a bill. Anthropic's own metering is authoritative;
# every display frames the figure as an estimate and points the user to their
# Anthropic console for the real charge. Rates and the assumed FX live in config
# (one pair of rates per model), so there is one place to update.
#
# The live check's cost and time sentence (Step 9h) is built here too, from
# config.LIVE_CHECK and the same rates, so no page or README types one.
#
# Pure functions only: no Streamlit, no IO, so they import and test cleanly.
# =============================================================================

from decimal import ROUND_HALF_UP, Decimal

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


# -- The live check's cost and time (Step 9h) ---------------------------------
# What the owner's live check measured on the sample is config.LIVE_CHECK. Every
# cost or time sentence on a page or in the README is built from it here, with
# the rates above; none is typed by hand.

def live_check_cents(entry):
    """The cost of a live check's run in US cents, to one decimal place: its
    input and output tokens at the rates of the model that served it
    (config.py), computed exactly in Decimal and rounded half up."""
    rate_in, rate_out = rates_for(entry["model"])
    cents = (Decimal(entry["input_tokens"]) * Decimal(str(rate_in))
             + Decimal(entry["output_tokens"]) * Decimal(str(rate_out))) / 10000
    return cents.quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)


def live_check_sentence(entry, what="a run"):
    """The cost and time of one run on the sample, as a page or the README
    gives it: built from a live check's entry (config.LIVE_CHECK) and the
    rates, with the seconds as measured, to one decimal place."""
    return ("On the sample, {what} on {date} used {tokens_in:,} input and "
            "{tokens_out:,} output tokens (thinking included), about {cents} US "
            "cents at {model}'s rates, and the model took {seconds:.1f} "
            "seconds.".format(what=what, date=entry["date"],
                              tokens_in=entry["input_tokens"],
                              tokens_out=entry["output_tokens"],
                              cents=live_check_cents(entry), model=entry["model"],
                              seconds=entry["seconds"]))
