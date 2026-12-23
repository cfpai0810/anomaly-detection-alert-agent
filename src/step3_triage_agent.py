# =============================================================================
# step3_triage_agent.py: Layer 4: AI Triage Agent
# =============================================================================
# Responsibilities:
#   - build_prompt():        construct the triage prompt
#   - call_claude():         send prompts through src/model_call.py, the one
#                            place that calls the model, and return its result
#   - parse_triage_json():   extract structured triage data from the response
#   - strip_json_block():    remove the JSON block so the narrative is clean
#   - triage_reply():        a triage in the reply form the two above read
#                            (Step 11c), as a redraft gives the model its draft
#
# Step 10a: the system prompt gains the rule against new arithmetic, and each
# benchmark line gives the benchmark's own value before its variance, so the
# model never works one out from the actual and the variance. Step 10c: a
# triage not in form (its JSON not an object, its triage not a list, or an
# entry not an object) ends the command line with one plain line, and
# nothing is written; the page shows its message, and the live check writes
# the call's line with the code "triage_not_in_form".
#
# The agent triages the anomalies Python detected: ranks them, judges timing
# versus permanent, hypothesises a cause. It returns BOTH a narrative (for
# the human to read) AND a structured JSON block (for the CSV artefact).
#
# Hard rule enforced in the prompt: the agent must return EVERY flagged
# account and may never drop one.
# =============================================================================

import re
import json
import anthropic

from config import (
    ANTHROPIC_API_KEY, MODEL, EFFORT,
    BENCHMARKS, BENCHMARK_MEANING, CURRENCY_CODE,
)
from src.model_call import call_model, text_of
from src.step4_output_writer import LOW_WORD_FLOOR, is_short, triage_words
from streamlit_app.lib.cost import estimate_cost


# The rule every system prompt gains (Step 10a), word for word, once
NO_NEW_ARITHMETIC = (
    "Use only the figures given. Do not work out any new figure: no totals, "
    "shares, averages, differences, growth rates or what-ifs of your own. If a "
    "figure you want is not given, make the point without a number.")

# What each benchmark's value is called on its line (Step 10a)
BENCHMARK_NAME = {"prior": "last month", "budget": "budget", "forecast": "forecast"}

# A triage reply not in form (Step 10c): its line, and the live check's code
TRIAGE_NOT_IN_FORM = ("The triage reply was not in the expected form. "
                      "Nothing was written.")
TRIAGE_NOT_IN_FORM_CODE = "triage_not_in_form"


class TriageNotInForm(RuntimeError):
    """A triage whose JSON is not an object, or whose triage is not a list of
    objects. Its text is the one plain line; on the page it is a failure
    like any other."""

    def __init__(self):
        super().__init__(TRIAGE_NOT_IN_FORM)


def triage_in_form(triage_json):
    """No JSON block (None), or a list of objects: the forms the app reads."""
    return triage_json is None or (
        isinstance(triage_json, list)
        and all(isinstance(entry, dict) for entry in triage_json))


def _default_client():
    """Build the default client lazily so the module can be imported without
    a key (the web path supplies its own per-session client)."""
    if not ANTHROPIC_API_KEY:
        raise RuntimeError(
            "ANTHROPIC_API_KEY not found. Set it in .env for CLI use, "
            "or paste a key in the web sidebar.")
    return anthropic.Anthropic(api_key=ANTHROPIC_API_KEY)


def build_prompt(flagged, entity, close_period):
    """
    Build the system and user prompts. Claude receives the detected
    anomalies with full context and must triage them, returning a narrative
    plus a structured JSON block. It must never drop a flag.
    """
    system_prompt = (
        "You are a financial controller reviewing the month-end close for "
        "{entity}. A detection system has already scanned every account and "
        "flagged the ones below as statistical anomalies. Your job is to "
        "triage them for the finance team.\n\n"
        "<what_the_detection_did>\n"
        "Each account was compared against three benchmarks:\n"
        "- prior: last month actual (a flux and error check)\n"
        "- budget: the plan (a performance check)\n"
        "- forecast: the latest expectation (a drift check)\n"
        "An account was flagged if a variance was material (large in "
        "percentage and {currency_code} terms) or if a normally stable account moved.\n"
        "</what_the_detection_did>\n\n"
        "<your_job>\n"
        "For each flagged account:\n"
        "1. Judge whether the movement is most likely TIMING (a one-off that "
        "reverses next month, such as an annual invoice, a prepayment, a "
        "campaign, a conference) or PERMANENT (a real step change).\n"
        "2. Say which benchmark tells the real story. An account off budget "
        "but on forecast is a very different situation from off both.\n"
        "3. Give a one line plain-English hypothesis for the cause.\n"
        "4. Assign a priority: HIGH, MEDIUM, or LOW for the controller.\n"
        "5. Note your confidence and flag anything you are unsure about.\n"
        "</your_job>\n\n"
        "<hard_rules>\n"
        "- You must return EVERY flagged account. Never drop or hide one, "
        "even if you think it is a false positive. If you believe it is "
        "noise, keep it on the list and mark it LOW with your reasoning.\n"
        "- Never invent numbers. Use only the figures provided.\n"
        "- " + NO_NEW_ARITHMETIC + "\n"
        "- Your hypotheses are suggestions for a human to verify, not "
        "conclusions. Phrase them as such.\n"
        "- Keep each hypothesis to one concise clause, under 15 words. "
        "State the likely cause plainly, no hedging language.\n"
        "- In the JSON, the account field must copy the account name EXACTLY "
        "as given in the flagged anomalies, character for character, including "
        "any ampersand or abbreviation. Do not reword, expand, or normalise it.\n"
        "- Use only standard ASCII characters. No arrows, em dashes, or en "
        "dashes. Use plain words and commas or full stops.\n"
        "</hard_rules>\n\n"
        "<output_format>\n"
        "First, write the narrative. Start with one sentence stating how many "
        "accounts need attention and how many are likely timing versus "
        "permanent. Then, ordered by priority (HIGH first), for each account:\n\n"
        "ACCOUNT NAME [PRIORITY]\n"
        "Likely: timing or permanent, with a one line reason.\n"
        "Story: which benchmark matters and what it says.\n"
        "Hypothesis: a plain-English guess at the cause to verify.\n"
        "Confidence: high, medium, or low.\n\n"
        "End the narrative with a RECOMMENDED ACTIONS line naming the one or "
        "two accounts to investigate first.\n\n"
        "Then, after the narrative, output a JSON block in exactly this "
        "format, inside a fenced code block marked json. Include EVERY "
        "flagged account:\n"
        "```json\n"
        "{{\n"
        '  "triage": [\n'
        '    {{"account": "NAME", "priority": "HIGH|MEDIUM|LOW", '
        '"assessment": "timing|permanent", '
        '"headline": "the single most important number, e.g. 46% over budget ({currency_code} 45k)", '
        '"story": "which benchmark tells the real story and what it means, one clause", '
        '"hypothesis": "likely cause, under 15 words", '
        '"confidence": "high|medium|low"}}\n'
        "  ]\n"
        "}}\n"
        "```\n"
        "</output_format>"
    ).format(entity=entity, currency_code=CURRENCY_CODE)

    lines = []
    for f in flagged:
        lines.append("ACCOUNT: {} (actual {} {:,.0f})".format(f["account"], CURRENCY_CODE, f["actual"]))
        for bench in BENCHMARKS:
            c = f["comparisons"][bench]
            if c["pct"] is not None:
                pct_str = "{:+.1%}".format(c["pct"])
            else:
                pct_str = "n/a (near-zero base)"
            mark = "  [MATERIAL: {}]".format(c["reason"]) if c["material"] else ""
            lines.append("  vs {} ({}): {} {} {:,.0f}, {:+,.0f}, {}{}".format(
                bench, BENCHMARK_MEANING[bench], BENCHMARK_NAME[bench],
                CURRENCY_CODE, c["benchmark_value"], c["dollar"], pct_str, mark))
        vol = f["volatility"]
        if isinstance(f["modified_z"], float):
            vol += " (modified z-score {:+.2f})".format(f["modified_z"])
        lines.append("  volatility context: {}".format(vol))
        lines.append("")
    anomaly_block = "\n".join(lines)

    user_prompt = (
        "CLOSE REVIEW\n"
        "Entity: {entity}\n"
        "Period: {period}\n"
        "Accounts flagged for triage: {n}\n\n"
        "<flagged_anomalies>\n"
        "{anomalies}\n"
        "</flagged_anomalies>\n\n"
        "Triage every flagged account in the exact output format specified, "
        "including the JSON block."
    ).format(
        entity=entity, period=close_period,
        n=len(flagged), anomalies=anomaly_block,
    )

    print("\n[OK] Prompt built")
    print("     Flagged accounts in prompt: {}".format(len(flagged)))
    return system_prompt, user_prompt


def parse_triage_json(response_text):
    """
    Extract the structured triage list from the response. Looks for a
    fenced json block first, then a bare object as a fallback. Returns the
    list of triage dicts, or None if not found or invalid, so the pipeline
    degrades gracefully rather than crashing. JSON that is read but is not
    an object (a list, a string, a number, null) raises TriageNotInForm
    (Step 10c); an object with no "triage" gives None, as before.
    """
    match = re.search(r'```json\s*(.*?)\s*```', response_text, re.DOTALL)
    if not match:
        match = re.search(r'(\{.*"triage".*\})', response_text, re.DOTALL)
        if not match:
            return None
    raw = match.group(1)
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return None
    if not isinstance(data, dict):
        raise TriageNotInForm()
    return data.get("triage", None)


def strip_json_block(response_text):
    """Remove the fenced json block so the narrative is clean for text/PDF."""
    return re.sub(r'```json\s*.*?\s*```', '', response_text, flags=re.DOTALL).strip()


def triage_reply(narrative, triage_json):
    """A triage in the reply form the app reads (Step 11c), as a redraft's
    draft goes to the model: the narrative, then the entries in a fenced
    json block as {"triage": [...]}, the form the prompt asks for.
    strip_json_block gives back the narrative and parse_triage_json the
    entries. With no entries (None) it is the narrative alone, as a reply
    with no JSON block reads."""
    if triage_json is None:
        return narrative or ""
    return "{}\n\n```json\n{}\n```".format(narrative or "", json.dumps(
        {"triage": list(triage_json)}, indent=2, ensure_ascii=False))


def call_claude(system_prompt, user_prompt, client=None):
    """Send the prompts to the model and return its result (Step 9a): the
    CallResult of src/model_call.py, the one place that calls the model, with
    the text, the token counts, the stop reason and the model that served it.
    If no client is passed, the default client (from ANTHROPIC_API_KEY) is
    used. A reply is read by its stop reason first: a refusal, a reply cut
    off at the token limit, a reply with no text, or any API failure raises
    ModelCallFailed (a RuntimeError) with the code's one plain line, and no
    model text goes with it. A triage entry that is not an object raises
    TriageNotInForm, also a RuntimeError, with its one plain line (Step 10c)."""
    if client is None:
        client = _default_client()
    print("\n[..] Calling Claude API ({}, effort {})...".format(MODEL, EFFORT))
    result = call_model(client, system=system_prompt, user=user_prompt)
    text_of(result)             # the text, or ModelCallFailed with the code

    # The short-output rule reads the words shown, not the output tokens,
    # which on the model in config.py include the thinking (Step 9g): the
    # narrative and each triage entry, the shared rule
    narrative = strip_json_block(result.text)
    triage_json = parse_triage_json(result.text)
    if not triage_in_form(triage_json):
        raise TriageNotInForm()
    if is_short(narrative, triage_json):
        print("[WARN] Unusually short triage ({} words, under {}).".format(
            triage_words(narrative, triage_json), LOW_WORD_FLOOR))

    # Costed in US dollars at the rates of the model that served the call
    cost_usd = estimate_cost(result.input_tokens, result.output_tokens,
                             model=result.costed_model)["usd"]

    print("[OK] Claude responded")
    print("     Model:         {}".format(result.costed_model))
    print("     Stop reason:   {}".format(result.stop_reason))
    print("     Tokens:        {:,} in / {:,} out".format(
        result.input_tokens, result.output_tokens))
    print("     Approx cost:   USD {:.4f}".format(cost_usd))

    return result
