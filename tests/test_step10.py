"""Step 10 on Project 3, line by line (the brief's section 6).

10a  no new arithmetic: the rule in the system prompt; each benchmark line
     gives the benchmark's own value before its variance;
10c  Step 9's carried items: a triage entry that is not an object, the
     max-tokens code gone, the exact-half sentence, the README's rates held
     to config.py;
10d  the live check on the new prompt, on the step10 branch.

No test reaches the network or needs a key: a fake client plays the model.
"""

import hashlib
import json

import pytest

from tests import step9_fakes as fakes
from tests.test_step9 import (  # noqa: F401  (fixtures and helpers)
    EXAMPLE_FLAGS, NARRATIVE, ROOT, SAMPLE_TRIAGE, TEXT, TRIAGE, _flags_of, _live,
    _live_check, _live_check_run, _page, _sample_run, _stand_in_key_accepted,
    checked, cli, example,
)

# The rule, word for word (the brief's section 3)
RULE = ("Use only the figures given. Do not work out any new figure: no totals, "
        "shares, averages, differences, growth rates or what-ifs of your own. If a "
        "figure you want is not given, make the point without a number.")

# Each flagged account's block, exactly, for the sample (June 2026)
MEANING = {"prior": "flux and error check versus last month actual",
           "budget": "performance versus plan",
           "forecast": "drift versus latest expectation"}
BLOCKS = {
    "Marketing Spend": [
        "ACCOUNT: Marketing Spend (actual EUR 143,000)",
        "  vs prior ({}): last month EUR 96,000, +47,000, +49.0%  "
        "[MATERIAL: pct+floor]".format(MEANING["prior"]),
        "  vs budget ({}): budget EUR 98,000, +45,000, +45.9%  "
        "[MATERIAL: pct+floor]".format(MEANING["budget"]),
        "  vs forecast ({}): forecast EUR 99,000, +44,000, +44.4%  "
        "[MATERIAL: pct+floor]".format(MEANING["forecast"]),
    ],
    "IT Infrastructure": [
        "ACCOUNT: IT Infrastructure (actual EUR 51,000)",
        "  vs prior ({}): last month EUR 45,000, +6,000, +13.3%".format(MEANING["prior"]),
        "  vs budget ({}): budget EUR 45,000, +6,000, +13.3%".format(MEANING["budget"]),
        "  vs forecast ({}): forecast EUR 45,000, +6,000, +13.3%".format(
            MEANING["forecast"]),
    ],
    "Travel & Ent": [
        "ACCOUNT: Travel & Ent (actual EUR 31,000)",
        "  vs prior ({}): last month EUR 16,000, +15,000, +93.8%  "
        "[MATERIAL: pct+floor]".format(MEANING["prior"]),
        "  vs budget ({}): budget EUR 18,000, +13,000, +72.2%  "
        "[MATERIAL: pct+floor]".format(MEANING["budget"]),
        "  vs forecast ({}): forecast EUR 15,000, +16,000, +106.7%  "
        "[MATERIAL: pct+floor]".format(MEANING["forecast"]),
    ],
}
# Each benchmark's value, as section 3 gives it
VALUES = {"Marketing Spend": (96000, 98000, 99000),
          "IT Infrastructure": (45000, 45000, 45000),
          "Travel & Ent": (16000, 18000, 15000)}

NOT_IN_FORM = "The triage reply was not in the expected form. Nothing was written."
HALF = ("A figure that falls exactly on a half is also accepted as the prompt rounds it, "
        "so at that half a written value with more places than the prompt shows can pass.")
# The stored example, byte for byte as on main
SAMPLE_TRIAGE_SHA256 = "f64e0f09d16598fb5657fdcb5a182b968866e7b1915b23aea309f448ca3880c5"


def _prompt(flagged=None):
    from config import CLOSE_PERIOD, DEFAULT_ENTITY
    from src.step3_triage_agent import build_prompt
    if flagged is None:
        flagged, _ = _sample_run()
    return build_prompt(flagged, DEFAULT_ENTITY, CLOSE_PERIOD)


def _reply_with(triage):
    """The live triage's narrative with the triage list given."""
    return fakes.reply([fakes.text_block(
        NARRATIVE + "\n\n```json\n" + json.dumps({"triage": triage}) + "\n```")])


# =============================================================================
# 10a: no new arithmetic
# =============================================================================

class Test10aTheRule:
    def test_line1_the_rule_once(self):
        from src.step3_triage_agent import NO_NEW_ARITHMETIC
        assert NO_NEW_ARITHMETIC == RULE
        system, _ = _prompt()
        assert system.count(RULE) == 1

    def test_line1_on_the_command_line_and_the_page(self, cli, capsys, monkeypatch):
        outcome = fakes.reply([fakes.text_block(TEXT)])
        code, _, _, client, _ = cli(outcome, capsys)
        assert code == 0
        _, page_client = _live(outcome, monkeypatch)
        for request in (client.requests[0], page_client.requests[0]):
            assert request["system"].count(RULE) == 1
        assert client.requests[0]["messages"] == page_client.requests[0]["messages"]


class Test10aEachBenchmarksValue:
    def test_line4_each_benchmark_line_holds_its_value(self):
        _, user = _prompt()
        lines = user.splitlines()
        for account, block in BLOCKS.items():
            start = lines.index(block[0])
            assert lines[start:start + 4] == block, account

    def test_line4_the_values_are_the_closes(self):
        from config import BENCHMARKS
        flagged, _ = _sample_run()
        values = {f["account"]: tuple(f["comparisons"][b]["benchmark_value"]
                                      for b in BENCHMARKS) for f in flagged}
        assert values == VALUES

    def test_line4_a_near_zero_base_still_shows_its_value(self):
        from config import CLOSE_FILE, HISTORY_FILE
        from src.step1_data_loader import load_close, load_history
        from src.step2_detection_engine import detect_anomalies
        close_df, history = load_close(CLOSE_FILE), load_history(HISTORY_FILE)
        close_df.loc[close_df["account"] == "Marketing Spend", "prior"] = 500
        flagged, _ = detect_anomalies(close_df, history)
        _, user = _prompt(flagged)
        shown = ("  vs prior ({}): last month EUR 500, +142,500, n/a (near-zero base)"
                 .format(MEANING["prior"]))
        assert len([line for line in user.splitlines() if line.startswith(shown)]) == 1


class Test10aTheFigureList:
    def test_line6_every_new_number_gives_no_flag(self):
        text = " ".join(
            "{} was EUR {:,} last month, against a budget of EUR {:,} and a forecast "
            "of EUR {:,}.".format(account, *values) for account, values in VALUES.items())
        assert _flags_of(text, []) == []
        # And the prompt's own blocks, read as a text
        blocks = "\n".join(line.strip() + "." for block in BLOCKS.values()
                           for line in block)
        assert _flags_of(blocks, []) == []

    def test_line6_a_wrong_benchmark_value_is_still_flagged(self):
        assert _flags_of("Marketing Spend had a budget of EUR 97,000.", []) == [
            ("numeric", "EUR 97,000", "Marketing Spend")]

    def test_line7_the_stored_example_is_checked_as_before(self, example):
        captured = json.loads(SAMPLE_TRIAGE.read_text(encoding="utf-8"))
        assert _flags_of(captured["narrative"], captured["triage"]) == EXAMPLE_FLAGS == []
        assert example["figure_flags"] == []

    def test_line7_the_stored_example_is_byte_for_byte(self):
        assert hashlib.sha256(SAMPLE_TRIAGE.read_bytes()).hexdigest() == SAMPLE_TRIAGE_SHA256


# =============================================================================
# 10c: carried items
# =============================================================================

class Test10cATriageEntryNotAnObject:
    @pytest.mark.parametrize("triage", [
        ["Marketing Spend is HIGH"],
        [TRIAGE[0], "IT Infrastructure is MEDIUM"],
        "Marketing Spend is HIGH",
        {"account": "Marketing Spend"},
    ], ids=["a bare string", "an object then a string", "a string, not a list",
            "an object, not a list"])
    def test_line13_the_command_line_gives_the_plain_line(self, triage, cli, capsys):
        code, stdout, lines, _, texts = cli(_reply_with(triage), capsys)
        assert code == 1
        assert stdout.rstrip().endswith("[ERROR] " + NOT_IN_FORM)
        assert "Traceback" not in stdout and "AttributeError" not in stdout
        assert lines == [] and texts == []

    def test_line13_the_page_keeps_its_message(self, monkeypatch):
        at, _ = _live(_reply_with(["Marketing Spend is HIGH"]), monkeypatch)
        assert [e.value for e in at.error] == [
            "Something went wrong running that request. Please try again."]
        assert "triage_state" not in at.session_state

    def test_line13_a_triage_in_form_is_read_as_before(self, cli, capsys):
        code, _, lines, _, _ = cli(_reply_with(TRIAGE), capsys)
        assert code == 0 and len(lines) == 1
        from src.step3_triage_agent import triage_in_form
        assert triage_in_form(None) and triage_in_form([]) and triage_in_form(TRIAGE)


def _reply_json(raw):
    """The live triage's narrative with the JSON block given, as written."""
    return fakes.reply([fakes.text_block(NARRATIVE + "\n\n```json\n" + raw + "\n```")])


# A reply whose JSON is not an object holding "triage" (the coordinator's
# request, 8 Dec), and the triage-entry cases of line 13
NOT_AN_OBJECT = {
    "a top-level list": json.dumps(TRIAGE),
    "a top-level string": json.dumps("Marketing Spend is HIGH"),
    "a top-level number": "3",
    "a top-level null": "null",
}
NOT_IN_FORM_REPLIES = {
    **NOT_AN_OBJECT,
    "a bare-string entry": json.dumps({"triage": ["Marketing Spend is HIGH"]}),
    "a string, not a list": json.dumps({"triage": "Marketing Spend is HIGH"}),
}


class Test10cATriageNotInFormOnEveryPath:
    """Line 13, every path: the command line, the page and the live check."""

    @pytest.mark.parametrize("raw", list(NOT_AN_OBJECT.values()), ids=list(NOT_AN_OBJECT))
    def test_line13_not_an_object_on_the_command_line(self, raw, cli, capsys):
        code, stdout, lines, _, texts = cli(_reply_json(raw), capsys)
        assert code == 1
        assert stdout.rstrip().endswith("[ERROR] " + NOT_IN_FORM)
        assert "Traceback" not in stdout and "AttributeError" not in stdout
        assert lines == [] and texts == []

    @pytest.mark.parametrize("raw", list(NOT_IN_FORM_REPLIES.values()),
                             ids=list(NOT_IN_FORM_REPLIES))
    def test_line13_not_in_form_on_the_page(self, raw, monkeypatch):
        at, _ = _live(_reply_json(raw), monkeypatch)
        assert [e.value for e in at.error] == [
            "Something went wrong running that request. Please try again."]
        assert "triage_state" not in at.session_state

    @pytest.mark.parametrize("raw", list(NOT_IN_FORM_REPLIES.values()),
                             ids=list(NOT_IN_FORM_REPLIES))
    def test_line13_not_in_form_in_the_live_check(self, raw, tmp_path, monkeypatch):
        client = fakes.RecordingClient(_reply_json(raw))
        lines, raw_file = _live_check_run(client, tmp_path, monkeypatch)
        assert len(lines) == 1
        line = lines[0]
        assert line["code"] == "triage_not_in_form"
        assert line["flags"] is None and line["text"] is None
        assert "\"text\": null" in raw_file
        assert line["stop_reason"] == "end_turn" and line["call"] == "triage"

    def test_line13_the_live_check_reads_a_triage_in_form(self, tmp_path, monkeypatch):
        client = fakes.RecordingClient(_reply_json(json.dumps({"triage": TRIAGE})))
        lines, _ = _live_check_run(client, tmp_path, monkeypatch)
        assert lines[0]["code"] is None and lines[0]["text"]["triage"] == TRIAGE

    def test_line13_the_parse(self):
        from src.step3_triage_agent import (
            TRIAGE_NOT_IN_FORM_CODE, TriageNotInForm, parse_triage_json,
        )
        assert TRIAGE_NOT_IN_FORM_CODE == "triage_not_in_form"
        for raw in NOT_AN_OBJECT.values():
            with pytest.raises(TriageNotInForm):
                parse_triage_json("```json\n" + raw + "\n```")
        # An object with no "triage" and no JSON block read as before: None
        assert parse_triage_json("```json\n{\"other\": 1}\n```") is None
        assert parse_triage_json("No block here.") is None
        assert parse_triage_json("```json\n{not json\n```") is None


class Test10cCarriedItems:
    def test_line12_the_exact_half_sentence(self):
        readme = " ".join((ROOT / "README.md").read_text(encoding="utf-8").split())
        assert readme.count(HALF) == 1
        from streamlit.testing.v1 import AppTest
        at = AppTest.from_file(str(ROOT / "streamlit_app" / "views" / "how_its_built.py"),
                               default_timeout=180).run()
        assert not at.exception
        assert [m.value for m in at.markdown].count("- " + HALF) == 1

    def test_line14_no_truncated_review_reason(self, tmp_path, monkeypatch):
        for path in ("src/step4_output_writer.py", "streamlit_app/lib/audit.py",
                     "streamlit_app/views/close_scan.py", "main.py"):
            source = (ROOT / path).read_text(encoding="utf-8")
            assert "truncated" not in source.lower(), path
            assert "Consider raising MAX_TOKENS" not in source
            assert '"max_tokens"' not in source, path
        from config import ACCOUNT_THRESHOLDS, GLOBAL_THRESHOLD, MODIFIED_Z_CUTOFF, NEAR_ZERO
        from streamlit_app.lib.audit import build_audit_record
        eff = (ACCOUNT_THRESHOLDS, GLOBAL_THRESHOLD, MODIFIED_Z_CUTOFF, NEAR_ZERO)
        long = "word " * 200
        record = build_audit_record([], eff, "sha256:a", "sha256:b", 1500, 800,
                                    "max_tokens", narrative=long)
        assert record["requires_review"] is False
        import src.step4_output_writer as writer
        monkeypatch.setattr(writer, "OUTPUT_DIR", tmp_path)
        monkeypatch.setattr(writer, "AUDIT_LOG", tmp_path / "audit_log.jsonl")
        _, audit = writer.write_output(long, [], [], 1500, 800, "max_tokens")
        assert audit["requires_review"] is False

    def test_line14_a_cut_off_reply_still_ends_with_reply_cut_off(self, cli, capsys):
        from streamlit_app.lib.errors import model_failure_message
        outcome = fakes.reply([fakes.thinking_block()], stop_reason="max_tokens")
        code, stdout, lines, _, texts = cli(outcome, capsys)
        assert code == 1 and lines == [] and texts == []
        assert stdout.rstrip().endswith(model_failure_message("reply_cut_off"))

    def test_line15_the_readmes_rates_are_configs(self):
        import config
        readme = " ".join((ROOT / "README.md").read_text(encoding="utf-8").split())
        rates = config.MODEL_RATES_USD_PER_MTOK
        rin, rout = rates[config.MODEL]
        assert ("`{}` at USD {:g} per million input tokens and USD {:g} per million "
                "output tokens".format(config.MODEL, rin, rout)) in readme
        ein, eout = rates[config.EXAMPLE_MODEL]
        assert ("was written by `{}` and is costed at that model's rates, USD {:g} and "
                "USD {:g}".format(config.EXAMPLE_MODEL, ein, eout)) in readme


# =============================================================================
# 10d: the live check, prepared
# =============================================================================

class Test10dTheLiveCheck:
    def test_line16_the_new_prompt(self, tmp_path, monkeypatch):
        client = fakes.RecordingClient(fakes.reply([fakes.text_block(TEXT)]))
        lines, _ = _live_check_run(client, tmp_path, monkeypatch)
        # The triage's line first; Step 11's redraft follows it
        assert lines[0]["call"] == "triage" and lines[0]["flags"] == []
        system, user = _prompt()
        assert client.requests[0]["system"] == system
        assert client.requests[0]["messages"][0]["content"] == user
        assert BLOCKS["Marketing Spend"][2] in user

    def test_line16_the_branch_is_step10(self):
        # Step 11 moved the live check on to its own branch
        assert _live_check().BRANCH == "step11"
        source = (ROOT / "scripts" / "live_check.py").read_text(encoding="utf-8")
        assert "step9 head" not in source and "branch step9" not in source


# =============================================================================
# Everything
# =============================================================================

class TestEverything:
    def test_line19_the_check_is_unchanged(self):
        from src.hashing import file_sha256
        assert file_sha256(ROOT / "src" / "checks.py") == (
            "cf4b2daa5505a420fd572e3c0780b1545396509b94f126d0f49a1d37d5428aba")

    def test_line20_no_key_prefix_in_this_file(self):
        prefix = "-".join(("sk", "ant"))
        assert prefix not in (ROOT / "tests" / "test_step10.py").read_text(encoding="utf-8")
