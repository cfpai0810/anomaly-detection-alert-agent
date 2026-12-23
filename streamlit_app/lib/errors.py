# =============================================================================
# lib/errors.py: friendly error handling for a non-technical audience
# =============================================================================
# A business user must never see a Python traceback or an exception name.
# Every failure becomes one plain line that says what went wrong and what to
# do. This covers the Claude calls (bad key, rate limit, network) and any
# unexpected error.
# =============================================================================

import anthropic

from config import MODEL

# One plain line per kind of failed model call, the same across the series. The
# short code goes into any audit record instead of an exception name.
MODEL_FAILURE_MESSAGES = {
    "key_rejected": "Anthropic did not accept this key. Check that it was copied in "
                    "full and has not been deleted or expired.",
    "key_forbidden": "This key is not allowed to use the model. Check the key's "
                     "permissions in your Anthropic account.",
    "model_not_found": "The model {model} could not be found. It may have been retired. "
                       "Please report this on the project's GitHub page.",
    "bad_request": "Anthropic rejected the request. This is a fault in this app, not in "
                   "your key. Please report it.",
    "rate_limited": "Anthropic is limiting requests on this key. Wait a minute and try "
                    "again, or check your plan limits.",
    "service_unavailable": "Anthropic could not be reached or is busy. This is usually "
                           "temporary, so try again in a moment.",
    "unreadable_reply": "The model replied, but not in the form this app asked for.",
    # Step 9a: a reply that stopped on refusal, and one cut off at max_tokens.
    # Neither shows any of its text.
    "model_refused": "The model declined to write this, so nothing it wrote is shown. "
                     "Try again.",
    "reply_cut_off": "The model's reply was cut off before it finished, so nothing it "
                     "wrote is shown. Try again.",
    # Step 11: a redraft whose triage is not in the expected form, or not for
    # the same accounts in the same order
    "triage_not_in_form": "The redraft did not keep the triage's form and its accounts "
                          "in order, so it is not offered and the current text stands.",
}
KEY_LOOKS_COMPLETE = "Key looks complete. It is checked when you first run the model."


class ModelCallFailed(RuntimeError):
    """A model call that came to a failure code (src/model_call.py). Its text
    is the code's one plain line; no model text goes with it."""

    def __init__(self, code):
        self.code = code
        super().__init__(model_failure_message(code))


def failure_code(exc):
    """The kind of failed model call, or None when exc is not one. Follows the
    exception's causes, so an engine that wraps the SDK's error still maps."""
    seen = set()
    while exc is not None and id(exc) not in seen:
        seen.add(id(exc))
        if isinstance(exc, ModelCallFailed):
            return exc.code
        if isinstance(exc, anthropic.AuthenticationError):
            return "key_rejected"
        if isinstance(exc, anthropic.PermissionDeniedError):
            return "key_forbidden"
        if isinstance(exc, anthropic.NotFoundError):
            return "model_not_found"
        if isinstance(exc, anthropic.RateLimitError):
            return "rate_limited"
        if isinstance(exc, anthropic.APIStatusError):
            return "bad_request" if exc.status_code < 500 else "service_unavailable"
        if isinstance(exc, anthropic.APIConnectionError):
            return "service_unavailable"
        exc = exc.__cause__ or exc.__context__
    return None


def model_failure_message(code):
    """The plain line for a failed model call, ending with its code."""
    text = MODEL_FAILURE_MESSAGES.get(code, MODEL_FAILURE_MESSAGES["service_unavailable"])
    return "{} Code: `{}`".format(text.format(model=MODEL), code)


def friendly_message(exc):
    """A plain sentence for any failure. Never a class name or a stack trace."""
    code = failure_code(exc)
    if code:
        return model_failure_message(code)
    if exc.__class__.__name__ == "NoKeyError":
        return ("Paste your Anthropic API key in the sidebar to run a live analysis, "
                "or open the worked example, which needs no key.")
    return "Something went wrong running that request. Please try again."
