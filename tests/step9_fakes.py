"""Step 9: the fake replies and the fake client every model-path test uses.

A fake client records each request and answers with one outcome: a reply
built here, or an API error raised. No test reaches the network, and no key
is ever needed: the stand-in key text is "stand-in".

The reply kinds are every kind the brief's section 5, line 5 names, on every
call path, not only the ones a real run has produced: thinking then text,
text then text, thinking only cut off at max_tokens, a refusal, an empty
content list, and each API error the app maps (401, 403, 404, 400, 429, 529
and a connection error).
"""

from types import SimpleNamespace

import anthropic
import httpx

STAND_IN_KEY = "stand-in"
SERVED = "claude-sonnet-5-5"
URL = "https://api.anthropic.com/v1/messages"


def text_block(text):
    return SimpleNamespace(type="text", text=text)


def thinking_block(text="Stand-in reasoning, never shown."):
    return SimpleNamespace(type="thinking", thinking=text, signature="stand-in")


def reply(blocks, stop_reason="end_turn", model=SERVED, input_tokens=1742,
          output_tokens=612):
    """A reply as the SDK gives one: content blocks, a stop reason, usage."""
    return SimpleNamespace(
        content=list(blocks), stop_reason=stop_reason, model=model,
        usage=SimpleNamespace(input_tokens=input_tokens, output_tokens=output_tokens))


def sdk_error(cls, status):
    """An SDK status error on a fake HTTP exchange."""
    request = httpx.Request("POST", URL)
    return cls("stand-in", response=httpx.Response(status, request=request), body=None)


def connection_error():
    return anthropic.APIConnectionError(request=httpx.Request("POST", URL))


def api_errors():
    """(name, the error raised, the code it maps to), for every error the app maps."""
    return [
        ("401", sdk_error(anthropic.AuthenticationError, 401), "key_rejected"),
        ("403", sdk_error(anthropic.PermissionDeniedError, 403), "key_forbidden"),
        ("404", sdk_error(anthropic.NotFoundError, 404), "model_not_found"),
        ("400", sdk_error(anthropic.BadRequestError, 400), "bad_request"),
        ("429", sdk_error(anthropic.RateLimitError, 429), "rate_limited"),
        ("529", sdk_error(anthropic.APIStatusError, 529), "service_unavailable"),
        ("connection", connection_error(), "service_unavailable"),
    ]


def reply_kinds(text, first, second):
    """(name, the reply, the code it comes to or None, the text shown or None).
    text is a whole reply's text; first + second is another, in two blocks."""
    return [
        ("thinking then text", reply([thinking_block(), text_block(text)]), None, text),
        ("text, text", reply([text_block(first), text_block(second)]), None,
         first + second),
        ("thinking only, cut off", reply([thinking_block()], stop_reason="max_tokens"),
         "reply_cut_off", None),
        ("refusal", reply([], stop_reason="refusal"), "model_refused", None),
        ("empty content", reply([]), "unreadable_reply", None),
    ]


def every_outcome(text, first, second):
    """Every reply kind, then every API error: (name, outcome, code, text shown)."""
    return reply_kinds(text, first, second) + [
        (name, error, code, None) for name, error, code in api_errors()]


class RecordingClient:
    """Plays the Anthropic client: records each request, then answers with the
    outcome given (a reply, or an exception to raise)."""

    def __init__(self, outcome):
        self.messages = self
        self.requests = []
        self.outcome = outcome

    def create(self, **kwargs):
        self.requests.append(kwargs)
        if isinstance(self.outcome, BaseException):
            raise self.outcome
        return self.outcome
