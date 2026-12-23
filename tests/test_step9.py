"""Step 9: the P7 engineering kit on Project 3, line by line.

9a  the model, claude-sonnet-5-5: one function makes every model call, the
    request it sends, and every reply kind on both call paths (the command
    line and the Close scan page's Run AI triage);
9b  the figure check (src/checks.py, P7's, byte for byte) on the narrative
    and each triage entry: the stored example's flags (none), the seeded
    error, the box on the page, the command line and its text file, the
    PDF, the audit line and the sign-off record;
9c  hash lineage: one hash of an input file, the input files in the audit,
    the outputs and the sign-off record;
9d  the lock files and CI (the network guard and the count are in
    test_guard.py and test_counts.py);
9e  the README and the How it's built page;
9g  the short-output rule in words, the live check's text and seconds, and
    the words that were no longer true;
9h  the cost and time sentence built from the measured run, and money
    figures also registered as the prompt writes them;
and the owner's live check (scripts/live_check.py), run with fakes only.

No test reaches the network or needs a key: a fake client plays the model.
"""

import ast
import json
import re
import runpy
import shutil
from pathlib import Path

import anthropic
import pytest

from tests import step9_fakes as fakes

ROOT = Path(__file__).resolve().parent.parent
APP_DIR = ROOT / "streamlit_app"
HOME = APP_DIR / "Home.py"
SAMPLE_TRIAGE = ROOT / "data" / "sample_triage.json"

INPUTS = {
    "data/close_actuals.csv":
        "97875ae3b9aa9935fdaf86b416f0939decb437020742fa80c5cc8073243a4ceb",
    "data/account_history.csv":
        "21e99d6e6fb2d9c71003f227929d38c73925971727c3f1161ffbf7b5d509c0a6",
}
CHECKS_SHA256 = "cf4b2daa5505a420fd572e3c0780b1545396509b94f126d0f49a1d37d5428aba"
TEST_CHECKS_SHA256 = "b6d23f166d3c8120b3de365640bc412cc61d6a6682060ae6772c47f26b167adb"
HASHING_SHA256 = "c76f79d0ee93bb35e532085153c91cf52811dc79ac313d3a1a13748da907b9dd"

# The stored example's flags, exactly (the brief's 9b.8): none, on the
# narrative and on each triage entry
EXAMPLE_FLAGS = []
# The worked example's cost line, at claude-sonnet-4-6's rates, as before
EXAMPLE_COST_LINE = (
    "2,121 tokens (1,191 in + 930 out). Estimated cost about EUR 0.02 (about "
    "USD 0.02 at an assumed 1.08 USD/EUR). This is an estimate; your actual "
    "cost is billed by Anthropic.")

_CAPTURE = json.loads(SAMPLE_TRIAGE.read_text(encoding="utf-8"))
# A live triage: the captured one with its first sentence a little longer, so
# it is never the worked example's, and its JSON block; the check finds
# nothing in it
NARRATIVE = _CAPTURE["narrative"].replace(
    "Three accounts need attention:", "Three accounts need attention this close:")
TRIAGE = _CAPTURE["triage"]
TEXT = NARRATIVE + "\n\n```json\n" + json.dumps({"triage": TRIAGE}, indent=2) + "\n```"
FIRST, SECOND = TEXT[:400], TEXT[400:]
# The same triage with the wrong z-score in its narrative
SEEDED = TEXT.replace("spike with a z-score of 4.99", "spike with a z-score of 4.69")
SEEDED_REASON = "'4.69' matches no figure Python computed."
OUTCOMES = fakes.every_outcome(TEXT, FIRST, SECOND)
IDS = [name for name, *_ in OUTCOMES]
REQUEST_KEYS = {"model", "max_tokens", "messages", "output_config", "system"}


@pytest.fixture(autouse=True)
def _stand_in_key_accepted(monkeypatch):
    """The key gate takes the stand-in key as complete; every other key is
    judged by its real check."""
    from streamlit_app.lib import claude_client, key_gate
    real = claude_client.looks_like_anthropic_key
    monkeypatch.setattr(key_gate, "looks_like_anthropic_key", lambda key: (
        (key or "").strip().startswith(fakes.STAND_IN_KEY) or real(key)))


@pytest.fixture
def checked(monkeypatch):
    """Every triage the figure check reads while the test runs, as
    (narrative, triage entries)."""
    import src.figures
    calls = []
    real = src.figures.check_triage

    def check_triage(narrative, triage, run):
        calls.append((narrative, triage))
        return real(narrative, triage, run)

    monkeypatch.setattr(src.figures, "check_triage", check_triage)
    return calls


@pytest.fixture(scope="module")
def example():
    from streamlit_app.lib.example import load_example
    return load_example()


def _sample_run():
    """The sample close and history, flagged at the default thresholds, and
    the figures the check reads against."""
    from config import CLOSE_FILE, HISTORY_FILE
    from src import figures
    from src.step1_data_loader import load_close, load_history
    from src.step2_detection_engine import detect_anomalies
    close_df, history = load_close(CLOSE_FILE), load_history(HISTORY_FILE)
    flagged, _ = detect_anomalies(close_df, history)
    return flagged, figures.build(close_df, history, n_flagged=len(flagged))


def _flags_of(narrative, triage):
    from src import figures
    return [(f.kind, f.text, f.figure)
            for f in figures.check_triage(narrative, triage, _sample_run()[1])]


@pytest.fixture
def cli(tmp_path, monkeypatch, checked):
    """Runs main.py as the command line does, with a recording fake client and
    the outputs in a temporary folder. Returns (exit code, stdout, the audit
    lines, the client, the text files written)."""
    import src.step3_triage_agent as agent
    import src.step4_output_writer as writer
    out = tmp_path / "output"
    out.mkdir()
    monkeypatch.setattr(writer, "OUTPUT_DIR", out)
    monkeypatch.setattr(writer, "AUDIT_LOG", out / "audit_log.jsonl")

    def run(outcome, capsys):
        client = fakes.RecordingClient(outcome)
        monkeypatch.setattr(agent, "_default_client", lambda: client)
        code = 0
        try:
            runpy.run_path(str(ROOT / "main.py"), run_name="__main__")
        except SystemExit as stop:
            code = stop.code
        stdout = capsys.readouterr().out
        audit = out / "audit_log.jsonl"
        lines = ([json.loads(line) for line in audit.read_text(encoding="utf-8").splitlines()]
                 if audit.exists() else [])
        return code, stdout, lines, client, sorted(out.glob("*.txt"))
    return run


def _page(client, monkeypatch):
    """The Close scan page with the fake client behind the key gate and the
    stand-in key entered."""
    from streamlit.testing.v1 import AppTest
    monkeypatch.setattr(anthropic, "Anthropic", lambda api_key=None, **kwargs: client)
    at = AppTest.from_file(str(HOME), default_timeout=180).run()
    at.sidebar.text_input(key="byo_api_key").input(fakes.STAND_IN_KEY).run()
    at.switch_page("views/close_scan.py").run()
    assert not at.exception, at.exception
    return at


def _live(outcome, monkeypatch):
    """The page with Run AI triage clicked at the default sensitivity."""
    client = fakes.RecordingClient(outcome)
    at = _page(client, monkeypatch)
    at.button(key="run_triage").click().run()
    assert not at.exception, at.exception
    return at, client


def _live_markdown(at):
    return [m.value for m in at.tabs[1].markdown]


def _boxes(values):
    return [v for v in values if "Figures and words to check" in v]


def _sign(at, name="A. Reviewer"):
    at.text_input(key="cs_reviewer").input(name).run()
    at.text_input(key="cs_sign").input("SIGN").run()
    at.button(key="cs_signoff").click().run()
    assert not at.exception


# =============================================================================
# 9a: the model
# =============================================================================

class Test9aTheModel:
    def test_line1_the_model_block(self):
        import config
        assert (config.MODEL, config.EFFORT, config.MAX_TOKENS) == (
            "claude-sonnet-5-5", "medium", 16000)

    def test_line2_no_file_names_a_model_but_config(self, example):
        named = re.compile(r"claude-(?:sonnet|opus|haiku)|\b(?:Sonnet|Opus|Haiku)\s+\d",
                           re.IGNORECASE)
        places = [ROOT / "main.py", ROOT / "review.py"] + [
            path for folder in ("src", "streamlit_app", "scripts")
            for path in sorted((ROOT / folder).rglob("*")) if path.is_file()]
        found = []
        for path in places:
            rel = path.relative_to(ROOT).as_posix()
            if "__pycache__" in rel or not path.exists():
                continue
            if named.search(path.read_text(encoding="utf-8", errors="replace")):
                found.append(rel)
        assert found == []
        # The worked example keeps the model that wrote it (config.py's EXAMPLE_MODEL)
        assert example["model"] == "claude-sonnet-4-6"

    def test_line3_one_place_calls_the_model(self):
        skip = {".git", "tests", "__pycache__", "venv", ".venv", "output", "generated"}
        found = []
        for path in ROOT.rglob("*"):
            if not path.is_file() or skip & set(path.relative_to(ROOT).parts):
                continue
            if path.suffix not in (".py", ".md", ".txt", ".toml", ".yml", ".yaml", ".cfg"):
                continue
            text = path.read_text(encoding="utf-8", errors="replace")
            found += [path.relative_to(ROOT).as_posix()] * text.count("messages.create")
        assert found == ["src/model_call.py"]

    @staticmethod
    def _request_is_the_kit(request):
        assert set(request) == REQUEST_KEYS
        assert request["model"] == "claude-sonnet-5-5"
        assert request["max_tokens"] == 16000
        assert request["output_config"] == {"effort": "medium"}
        assert not {"temperature", "top_p", "top_k", "thinking"} & set(request)
        assert [m["role"] for m in request["messages"]] == ["user"]

    def test_line4_the_request_on_the_command_line(self, cli, capsys):
        code, _, _, client, _ = cli(fakes.reply([fakes.text_block(TEXT)]), capsys)
        assert code == 0
        (request,) = client.requests
        self._request_is_the_kit(request)

    def test_line4_the_request_on_the_page(self, monkeypatch):
        _, client = _live(fakes.reply([fakes.text_block(TEXT)]), monkeypatch)
        (request,) = client.requests
        self._request_is_the_kit(request)

    @pytest.mark.parametrize("name, outcome, code, shown", OUTCOMES, ids=IDS)
    def test_line5_every_outcome_on_the_command_line(self, cli, capsys, checked, name,
                                                     outcome, code, shown):
        from src.step3_triage_agent import strip_json_block
        from streamlit_app.lib.errors import model_failure_message
        exit_code, stdout, lines, _, texts = cli(outcome, capsys)
        if code is None:
            assert exit_code == 0
            assert checked == [(strip_json_block(shown), TRIAGE)]
            (line,) = lines
            assert line["output_tokens"] == 612
            (text,) = texts
            written = text.read_text(encoding="utf-8")
            assert strip_json_block(shown) in written
            assert written.index(strip_json_block(shown)) < written.index(
                "FIGURES AND WORDS TO CHECK")
            assert stdout.index("CLOSE ANOMALY TRIAGE") < stdout.index(
                "FIGURES AND WORDS TO CHECK")
        else:
            # One plain line; nothing written, no model text, and the figure
            # check never runs on a text that does not exist
            assert exit_code == 1
            assert stdout.rstrip().endswith("[ERROR] " + model_failure_message(code))
            assert "Traceback" not in stdout
            assert "FIGURES AND WORDS TO CHECK" not in stdout
            assert lines == [] and texts == [] and checked == []

    @pytest.mark.parametrize("name, outcome, code, shown", OUTCOMES, ids=IDS)
    def test_line5_every_outcome_on_the_page(self, monkeypatch, checked, example, name,
                                             outcome, code, shown):
        from src.step3_triage_agent import strip_json_block
        from streamlit_app.lib.errors import model_failure_message
        at, _ = _live(outcome, monkeypatch)
        live = [call for call in checked if call[0] != example["narrative"]]
        boxes = _boxes(_live_markdown(at))
        if code is None:
            assert at.session_state["triage_state"]["narrative"] == strip_json_block(shown)
            assert live == [(strip_json_block(shown), TRIAGE)]
            assert len(boxes) == 2       # under the triage, and in the sign-off
            assert not at.error
        else:
            assert [e.value for e in at.error] == [model_failure_message(code)]
            assert "Traceback" not in at.error[0].value
            assert "triage_state" not in at.session_state
            assert live == [] and boxes == []
            assert "scan_audit" not in at.session_state

    def test_line5_each_code_has_one_plain_message(self):
        from streamlit_app.lib.errors import MODEL_FAILURE_MESSAGES
        for code in ("model_refused", "reply_cut_off", "unreadable_reply"):
            message = MODEL_FAILURE_MESSAGES[code]
            assert message and "{" not in message and "Traceback" not in message

    def test_line6_live_cost_at_two_and_ten_dollars(self, monkeypatch):
        from streamlit_app.lib.cost import estimate_cost
        cost = estimate_cost(1_000_000, 1_000_000, model="claude-sonnet-5-5")
        assert round(cost["usd"], 6) == 12.0
        assert round(estimate_cost(1_000_000, 0, model="claude-sonnet-4-6")["usd"], 6) == 3.0
        # A live run is costed at the rates of the model that served it
        at, _ = _live(fakes.reply([fakes.text_block(TEXT)], input_tokens=1_000_000,
                                  output_tokens=1_000_000), monkeypatch)
        captions = [c.value for c in at.tabs[1].caption]
        assert any("about USD 12.00" in c for c in captions)

    def test_line6_the_worked_example_cost_line_is_unchanged(self, example):
        from streamlit.testing.v1 import AppTest
        from streamlit_app.lib.cost import format_cost
        assert format_cost(example["tokens_in"], example["tokens_out"],
                           model=example["model"]) == EXAMPLE_COST_LINE
        at = AppTest.from_file(str(HOME), default_timeout=180).run()
        at.switch_page("views/close_scan.py").run()
        assert EXAMPLE_COST_LINE in [c.value for c in at.tabs[0].caption]


# =============================================================================
# 9b: the figure check
# =============================================================================

class Test9bTheCheck:
    def test_line7_the_check_is_p7s_byte_for_byte(self):
        from src.hashing import file_sha256
        assert file_sha256(ROOT / "src" / "checks.py") == CHECKS_SHA256
        assert file_sha256(ROOT / "tests" / "test_checks.py") == TEST_CHECKS_SHA256

    def test_line8_the_stored_examples_flags(self, example):
        captured = json.loads(SAMPLE_TRIAGE.read_text(encoding="utf-8"))
        assert _flags_of(captured["narrative"], captured["triage"]) == EXAMPLE_FLAGS
        assert example["figure_flags"] == []

    def test_line9_the_seeded_error_is_flagged(self):
        captured = json.loads(SAMPLE_TRIAGE.read_text(encoding="utf-8"))
        text = captured["narrative"]
        assert text.count("z-score of 4.99") == 1
        found = _flags_of(text.replace("z-score of 4.99", "z-score of 4.69"),
                          captured["triage"])
        assert [f for f in found if f not in EXAMPLE_FLAGS] == [("numeric", "4.69", None)]

    def test_line9_each_triage_entry_is_checked(self):
        captured = json.loads(SAMPLE_TRIAGE.read_text(encoding="utf-8"))
        triage = [dict(entry) for entry in captured["triage"]]
        triage[1]["headline"] = triage[1]["headline"].replace("(EUR 45k)", "(EUR 54k)")
        assert _flags_of(captured["narrative"], triage) == [("numeric", "EUR 54k", None)]

    def test_line9_prior_month_direction_words_are_not_read(self):
        # The check knows budget, last year and forecast as comparators, so
        # a prior-month variance carries against=None (the brief's 9b.5)
        from src import figures
        assert figures.AGAINST == {"prior": None, "budget": "budget",
                                   "forecast": "forecast"}
        flagged, run = _sample_run()
        travel = [f for f in run.figures if f.name == "Travel & Ent"]
        assert {f.against for f in travel} == {None, "budget", "forecast"}
        assert not [f for f in travel if f.against is None and f.higher_is_better is not None]

    def test_line10_the_box_on_the_worked_example(self, example):
        from streamlit.testing.v1 import AppTest
        from streamlit_app.lib.figure_box import figure_box_html
        at = AppTest.from_file(str(HOME), default_timeout=180).run()
        at.switch_page("views/close_scan.py").run()
        values = [m.value for m in at.tabs[0].markdown]
        assert _boxes(values) == [figure_box_html([])]
        assert "The figure check found nothing to flag." in _boxes(values)[0]
        # Under the model's text: after the recommended actions
        actions = max(i for i, v in enumerate(values) if "RECOMMENDED ACTIONS" in v)
        assert values.index(_boxes(values)[0]) == actions + 1

    def test_line10_live_run_box_audit_and_signoff(self, monkeypatch):
        from streamlit_app.lib.figure_box import figure_box_html
        at, _ = _live(fakes.reply([fakes.text_block(SEEDED)]), monkeypatch)
        flags = at.session_state["triage_state"]["figure_flags"]
        assert [(f.kind, f.text, f.figure, f.reason) for f in flags] == [
            ("numeric", "4.69", None, SEEDED_REASON)]
        assert _live_markdown(at).count(figure_box_html(flags)) == 2
        (row,) = at.session_state["scan_audit"]
        assert row["figure_check"] == [{"kind": "numeric", "text": "4.69",
                                        "figure": None, "reason": SEEDED_REASON}]
        assert row["checks_sha256"] == CHECKS_SHA256
        assert row["model"] == fakes.SERVED and row["effort"] == "medium"
        _sign(at)
        (row,) = at.session_state["scan_audit"]
        assert row["status"] == "final"
        assert row["acknowledged_flags"] == row["figure_check"]

    def test_line10_the_command_line_its_text_file_and_review(self, cli, capsys,
                                                               monkeypatch):
        import review
        import src.step4_output_writer as writer
        from src.lineage import text_sha256
        from src.step3_triage_agent import strip_json_block
        code, stdout, (line,), _, (text,) = cli(
            fakes.reply([fakes.text_block(SEEDED)]), capsys)
        assert code == 0
        assert SEEDED_REASON in stdout
        written = text.read_text(encoding="utf-8")
        assert written.index("FIGURES AND WORDS TO CHECK") < written.index(SEEDED_REASON)
        assert [f["text"] for f in line["figure_check"]] == ["4.69"]
        assert line["checks_sha256"] == CHECKS_SHA256
        assert line["model"] == fakes.SERVED and line["effort"] == "medium"
        # review.py is the command line's sign-off; every disposition is
        # filled in first, so it asks nothing
        csv_path = Path(line["csv_file"])
        table = writer.read_anomalies_csv(csv_path)
        table["disposition"] = "investigate"
        csv_path.write_bytes(table.to_csv(index=False).encode("utf-8")
                             + writer.csv_hash_footer().encode("utf-8"))
        monkeypatch.setattr(review, "AUDIT_LOG", writer.AUDIT_LOG)
        review.mark_reviewed("A. Reviewer")
        signed = json.loads(writer.AUDIT_LOG.read_text(encoding="utf-8").splitlines()[-1])
        assert signed["dispositions_filled"] == signed["dispositions_total"] == 3
        assert signed["acknowledged_flags"] == line["figure_check"]
        assert signed["input_files"] == INPUTS
        assert signed["signed_text_sha256"] == text_sha256(
            writer.triage_text(strip_json_block(SEEDED), TRIAGE))
        assert SEEDED_REASON in capsys.readouterr().out

    def test_line11_no_figure_name_is_a_short_word(self):
        from src import figures
        flagged, run = _sample_run()
        names = {f.name.lower() for f in run.figures}
        assert not names & set(figures.SHORT_WORDS)
        assert figures.SHORT_WORDS == ("a", "an", "as", "at", "by", "in", "is", "it", "of",
                                       "on", "or", "the", "to")
        # "Travel and Ent", as the stored triage writes it, is a name too
        assert "travel and ent" in names

    def test_the_check_never_changes_the_text(self):
        from src import figures
        captured = json.loads(SAMPLE_TRIAGE.read_text(encoding="utf-8"))
        before = json.dumps(captured, sort_keys=True)
        figures.check_triage(captured["narrative"], captured["triage"], _sample_run()[1])
        assert json.dumps(captured, sort_keys=True) == before


# =============================================================================
# 9c: hashes
# =============================================================================

class Test9cHashes:
    def test_line12_one_hash_of_an_input_file(self):
        from src.hashing import file_sha256
        assert file_sha256(ROOT / "src" / "hashing.py") == HASHING_SHA256
        offenders = []
        places = [ROOT / "main.py", ROOT / "review.py", ROOT / "config.py"] + [
            p for folder in ("src", "streamlit_app", "scripts")
            for p in (ROOT / folder).rglob("*.py")]
        for path in places:
            rel = path.relative_to(ROOT).as_posix()
            if rel == "src/hashing.py" or not path.exists():
                continue
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if not isinstance(node, ast.Call):
                    continue
                name = getattr(node.func, "attr", getattr(node.func, "id", ""))
                if name in ("file_digest",) or (name == "new" and node.args and getattr(
                        node.args[0], "value", None) == "sha256"):
                    offenders.append(rel)
                if name == "sha256":
                    # A hash of a text is fine: its argument is the text, encoded
                    arg = node.args[0] if node.args else None
                    encoded = (isinstance(arg, ast.Call)
                               and getattr(arg.func, "attr", "") == "encode")
                    if not encoded:
                        offenders.append(rel)
        assert offenders == []

    def test_line13_a_sample_run_on_the_command_line(self, cli, capsys):
        code, _, (line,), _, _ = cli(fakes.reply([fakes.text_block(TEXT)]), capsys)
        assert code == 0
        assert line["input_files"] == INPUTS
        # The older fields keep their meaning and their values
        assert line["close_hash"] == "sha256:" + INPUTS["data/close_actuals.csv"]
        assert line["history_hash"] == "sha256:" + INPUTS["data/account_history.csv"]

    def test_line13_the_page_gives_the_same_hashes(self, cli, capsys, monkeypatch):
        _, _, (line,), _, _ = cli(fakes.reply([fakes.text_block(TEXT)]), capsys)
        at, _ = _live(fakes.reply([fakes.text_block(TEXT)]), monkeypatch)
        (row,) = at.session_state["scan_audit"]
        assert row["input_files"] == line["input_files"] == INPUTS
        assert (row["close_hash"], row["history_hash"]) == (
            line["close_hash"], line["history_hash"])

    def test_the_app_takes_no_upload(self):
        # 9c.3: P3 reads its two sample files and takes no upload, so every
        # hash of an input file is of a file on disk
        for path in APP_DIR.rglob("*.py"):
            assert "file_uploader" not in path.read_text(encoding="utf-8"), path

    def test_line14_one_byte_changes_only_its_own_hash(self, tmp_path):
        from src import lineage
        copies = []
        for rel in INPUTS:
            copy = tmp_path / Path(rel).name
            shutil.copyfile(ROOT / rel, copy)
            copies.append(copy)
        before = lineage.input_files(copies)
        assert list(before.values()) == list(INPUTS.values())
        target = copies[1]
        data = bytearray(target.read_bytes())
        data[-2] = data[-2] ^ 1
        target.write_bytes(bytes(data))
        after = lineage.input_files(copies)
        assert [k for k in before if before[k] != after[k]] == [lineage.path_key(target)]

    def test_line14_one_character_changes_only_the_signed_hash(self):
        from src import lineage
        signed = lineage.signoff_links(flags=[{"text": "x"}], input_files_used=INPUTS,
                                       signed_text=TEXT)
        other = lineage.signoff_links(flags=[{"text": "x"}], input_files_used=INPUTS,
                                      signed_text=TEXT.replace("timing", "Timing", 1))
        assert [k for k in signed if signed[k] != other[k]] == ["signed_text_sha256"]

    def test_the_signoff_record_links_it_up(self, monkeypatch):
        from src import lineage
        from src.step3_triage_agent import strip_json_block
        from src.step4_output_writer import triage_text
        at, _ = _live(fakes.reply([fakes.text_block(TEXT)]), monkeypatch)
        _sign(at)
        (row,) = at.session_state["scan_audit"]
        assert row["input_files"] == INPUTS
        assert row["signed_text_sha256"] == lineage.text_sha256(
            triage_text(strip_json_block(TEXT), TRIAGE))
        assert row["acknowledged_flags"] == []

    def test_the_outputs_carry_the_hashes_and_the_flags(self):
        from src import figures, lineage
        from src.step4_output_writer import (
            build_csv_bytes, build_pdf_bytes, read_anomalies_csv,
        )
        from tests.test_pipeline import _extract_pdf_text
        flagged, run = _sample_run()
        narrative = SEEDED.split("\n\n```json")[0]
        flags = figures.check_triage(narrative, TRIAGE, run)
        pdf = _extract_pdf_text(build_pdf_bytes(
            narrative, flagged, TRIAGE, 1, 1, figure_flags=flags, input_files=INPUTS))
        for rel, sha in INPUTS.items():
            assert "{} SHA-256 {}".format(rel, lineage.short(sha)) in pdf
            assert sha not in pdf
        assert "FIGURES AND WORDS TO CHECK" in pdf
        assert SEEDED_REASON in pdf
        csv = build_csv_bytes(flagged, TRIAGE).decode("utf-8")
        for rel, sha in INPUTS.items():
            assert re.search(r"^{},{}\r?$".format(re.escape(rel), sha), csv, re.MULTILINE)
        assert len(read_anomalies_csv(csv.encode("utf-8"))) == len(flagged)


# =============================================================================
# 9d: the lock files and CI
# =============================================================================

class Test9dSuiteAndCI:
    def test_line15_the_lock_files_are_exact_pins(self):
        pin = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*==[0-9][^\s;]*$")
        for name in ("requirements.txt", "requirements-dev.txt"):
            for line in (ROOT / name).read_text(encoding="utf-8").splitlines():
                line = line.strip()
                assert (not line or line.startswith("#") or line.startswith("-r ")
                        or pin.match(line)), (name, line)

    def test_line16_ci_runs_on_both_pythons_without_secrets(self):
        workflow = (ROOT / ".github" / "workflows" / "tests.yml").read_text(encoding="utf-8")
        assert "python-version: [\"3.13\", \"3.14\"]" in workflow
        assert "permissions:\n  contents: read" in workflow
        assert "push:" in workflow and "pull_request:" in workflow
        assert "secrets" not in workflow
        assert "pip install -r requirements.txt -r requirements-dev.txt" in workflow


class Test9dTheRealKeyCheck:
    """The key gate's own format check, unpatched. The stand-in key never
    starts with a real key's prefix, and the autouse fixtures let it through
    key_gate only; here claude_client's function runs as the app runs it."""

    def test_the_prefix_is_pinned_by_its_parts(self):
        from streamlit_app.lib import claude_client
        assert claude_client.KEY_PREFIX == "-".join(("sk", "ant", ""))

    def test_the_real_check_accepts_a_whole_key_and_rejects_the_rest(self, monkeypatch):
        # The prefix is a stand-in, so no test key starts with the real one;
        # the function reads it at each call
        from streamlit_app.lib import claude_client
        monkeypatch.setattr(claude_client, "KEY_PREFIX", "stand-in-")
        check = claude_client.looks_like_anthropic_key
        assert check("stand-in-" + "x" * 90) is True
        assert check("  stand-in-" + "x" * 90 + "  ") is True
        # Too short with the right prefix (the length rule), the wrong
        # prefix, and no key at all
        for key in ("stand-in-x", "other-" + "x" * 90, "", None):
            assert not check(key), key


# =============================================================================
# 9e: the docs
# =============================================================================

class Test9eDocs:
    def test_line18_the_readme_says_what_changed(self):
        readme = " ".join((ROOT / "README.md").read_text(encoding="utf-8").split())
        for said in ("claude-sonnet-5-5", "effort medium", "6 December 2026",
                     "Figures and words to check",
                     "flags for the reviewer and never blocks", "P7's check, byte for byte",
                     "Numbers spelt out in words are not read",
                     "A number binds to the nearest figure name in its clause",
                     "need a favourable and an adverse movement",
                     "direction words against the prior month are not checked",
                     "input_files", "signed_text_sha256",
                     "CI runs the suite on Python 3.13 and 3.14"):
            assert said in readme, said

    def test_line18_how_its_built_says_what_changed(self):
        from streamlit.testing.v1 import AppTest
        at = AppTest.from_file(str(APP_DIR / "views" / "how_its_built.py"),
                               default_timeout=60).run()
        assert not at.exception
        text = " ".join(" ".join(m.value for m in at.markdown).split())
        for said in ("claude-sonnet-5-5", "effort medium", "6 December 2026",
                     "Figures and words to check", "never blocks",
                     "P7's check, byte for byte", "Numbers spelt out in words are not read",
                     "direction words against the prior month are not checked",
                     "SHA-256", "Python 3.13 and 3.14"):
            assert said in text, said




# =============================================================================
# Section 7: the owner's live check (scripts/live_check.py), with fakes only
# =============================================================================

def _live_check():
    """scripts/live_check.py as a module; each test replaces its git calls."""
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "live_check", ROOT / "scripts" / "live_check.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _git_says(branch="step11", head="1" * 40, changed=""):
    answers = {("rev-parse", "--abbrev-ref", "HEAD"): branch,
               ("rev-parse", "HEAD"): head,
               ("status", "--porcelain", "--untracked-files=no"): changed}
    return lambda *args: answers[args]


def _never_built():
    pytest.fail("a client was built")


LIVE_LINE_KEYS = {"app", "call", "model_asked", "model_served", "stop_reason", "effort",
                  "input_tokens", "output_tokens", "code", "flags", "input_files",
                  "text", "seconds"}
# The key prefix, by its parts, so no file in the branch holds it whole
KEY_PREFIX = "-".join(("sk", "ant"))


def _live_check_run(client, tmp_path, monkeypatch, ticks=None):
    """main() at the expected head with the fake client given: (lines, raw file).
    ticks, when given, are the clock's readings, in turn."""
    import dotenv
    from types import SimpleNamespace
    monkeypatch.setattr(dotenv, "load_dotenv", dotenv.load_dotenv)
    check = _live_check()
    monkeypatch.setattr(check, "_git", _git_says())
    monkeypatch.setattr(check, "build_client", lambda: client)
    if ticks is not None:
        clock = iter(ticks)
        monkeypatch.setattr(check, "time", SimpleNamespace(monotonic=lambda: next(clock)))
    out = tmp_path / "results.jsonl"
    assert check.main(["--expect-head", "1" * 40, "--out", str(out)]) == 0
    raw = out.read_text(encoding="utf-8")
    return [json.loads(line) for line in raw.splitlines()], raw


class TestLiveCheckGates:
    @pytest.mark.parametrize("git, said", [
        (dict(branch="main"), "not step11"),
        (dict(head="2" * 40), "the head is"),
        (dict(changed=" M config.py"), "a tracked file has changed"),
    ], ids=["another branch", "another head", "a changed file"])
    def test_it_stops_before_anything_is_sent(self, git, said, tmp_path, monkeypatch,
                                              capsys):
        import dotenv
        monkeypatch.setattr(dotenv, "load_dotenv", dotenv.load_dotenv)
        check = _live_check()
        monkeypatch.setattr(check, "_git", _git_says(**git))
        monkeypatch.setattr(check, "build_client", _never_built)
        out = tmp_path / "results.jsonl"
        assert check.main(["--expect-head", "1" * 40, "--out", str(out)]) == 2
        printed = capsys.readouterr().out
        assert "Nothing was sent" in printed and said in printed
        assert not out.exists()

    def test_the_results_file_sits_outside_the_clone(self, tmp_path, monkeypatch, capsys):
        import dotenv
        monkeypatch.setattr(dotenv, "load_dotenv", dotenv.load_dotenv)
        check = _live_check()
        monkeypatch.setattr(check, "_git", _git_says())
        monkeypatch.setattr(check, "build_client", _never_built)
        assert check.main(["--expect-head", "1" * 40,
                           "--out", str(ROOT / "results.jsonl")]) == 2
        assert "inside the clone" in capsys.readouterr().out
        assert not (ROOT / "results.jsonl").exists()
        assert check.out_problem(tmp_path / "results.jsonl") is None

    def test_the_client_is_anthropics_api_with_no_retries(self, monkeypatch):
        check = _live_check()
        monkeypatch.setenv("ANTHROPIC_API_KEY", "stand-in")
        monkeypatch.setenv("ANTHROPIC_BASE_URL", "http://127.0.0.1:9")
        client = check.build_client()
        assert str(client.base_url).rstrip("/") == "https://api.anthropic.com"
        assert client.max_retries == 0
        monkeypatch.setenv("ANTHROPIC_API_KEY", "")
        with pytest.raises(SystemExit, match="Nothing was sent"):
            check.build_client()

    def test_it_names_no_model_and_reads_the_key_from_the_environment_only(self):
        source = (ROOT / "scripts" / "live_check.py").read_text(encoding="utf-8")
        assert "claude-" not in source
        assert source.count("ANTHROPIC_API_KEY") == 3
        assert 'os.environ.get("ANTHROPIC_API_KEY"' in source
        assert "getenv" not in source and "environ[" not in source

    def test_no_env_file_is_read(self, monkeypatch):
        import dotenv
        monkeypatch.setattr(dotenv, "load_dotenv", dotenv.load_dotenv)
        _live_check()._no_env_file()
        assert dotenv.load_dotenv() is False


class TestLiveCheckLines:
    def test_one_line_for_the_triage_with_its_text_and_no_key(self, tmp_path,
                                                              monkeypatch):
        monkeypatch.setenv("ANTHROPIC_API_KEY", "stand-in")
        client = fakes.RecordingClient(fakes.reply([fakes.thinking_block(),
                                                    fakes.text_block(TEXT)]))
        lines, raw = _live_check_run(client, tmp_path, monkeypatch)
        # One line for the triage, then Step 11's redraft of it
        assert [l["call"] for l in lines] == ["triage", "redraft"]
        assert len(client.requests) == 2
        assert set(client.requests[0]) == REQUEST_KEYS
        line = lines[0]
        assert set(line) == LIVE_LINE_KEYS
        assert (line["app"], line["call"], line["model_asked"], line["model_served"],
                line["stop_reason"], line["effort"], line["input_tokens"],
                line["output_tokens"], line["code"], line["flags"]) == (
            "P3", "triage", "claude-sonnet-5-5", fakes.SERVED, "end_turn", "medium",
            1742, 612, None, [])
        assert line["input_files"] == INPUTS
        # The triage the page and the command line show; never the thinking
        assert line["text"] == {"narrative": NARRATIVE.strip(), "triage": TRIAGE}
        assert "Stand-in reasoning" not in raw
        assert isinstance(line["seconds"], float) and line["seconds"] >= 0
        assert "stand-in" not in raw
        assert KEY_PREFIX not in raw and "request_id" not in raw

    def test_a_seeded_error_shows_in_the_line(self, tmp_path, monkeypatch):
        client = fakes.RecordingClient(fakes.reply([fakes.text_block(SEEDED)]))
        lines, raw = _live_check_run(client, tmp_path, monkeypatch)
        assert [flag["text"] for flag in lines[0]["flags"]] == ["4.69"]

    @pytest.mark.parametrize("name, outcome, code, shown", OUTCOMES[2:], ids=IDS[2:])
    def test_a_failure_is_one_line_with_its_code(self, name, outcome, code, shown,
                                                 tmp_path, monkeypatch):
        lines, raw = _live_check_run(fakes.RecordingClient(outcome), tmp_path, monkeypatch)
        assert len(lines) == 1
        assert lines[0]["code"] == code and lines[0]["flags"] is None
        assert lines[0]["input_files"] == INPUTS
        # A failure shows no text: the line's text is null
        assert lines[0]["text"] is None and "\"text\": null" in raw
        assert isinstance(lines[0]["seconds"], float)


class TestLiveCheck9g:
    """9g.2: each line gains the triage the app shows (null for a failure)
    and the call's seconds; no line holds a request id or the key prefix."""

    def test_a_fake_replys_text_is_in_its_line(self, tmp_path, monkeypatch):
        entry = {"account": "Marketing Spend", "priority": "HIGH",
                 "headline": "A stand-in headline.", "story": "A stand-in story.",
                 "hypothesis": "A stand-in hypothesis."}
        shown = "A stand-in narrative of a few words."
        reply_text = shown + "\n\n```json\n" + json.dumps({"triage": [entry]}) + "\n```"
        client = fakes.RecordingClient(fakes.reply([fakes.thinking_block(),
                                                    fakes.text_block(reply_text)]))
        lines, raw = _live_check_run(client, tmp_path, monkeypatch)
        assert lines[0]["text"] == {"narrative": shown, "triage": [entry]}

    def test_the_text_is_what_the_page_and_the_command_line_show(
            self, tmp_path, monkeypatch, cli, capsys):
        outcome = fakes.reply([fakes.thinking_block(), fakes.text_block(TEXT)])
        lines, _ = _live_check_run(fakes.RecordingClient(outcome), tmp_path, monkeypatch)
        text = lines[0]["text"]
        at, _ = _live(outcome, monkeypatch)
        state = at.session_state["triage_state"]
        assert text["narrative"] == state["narrative"]
        assert all(entry in text["triage"] for entry in state["matched"].values())
        assert state["signed_text"].endswith(json.dumps(text["triage"], indent=2,
                                                        ensure_ascii=False))
        code, stdout, _, _, _ = cli(outcome, capsys)
        assert code == 0 and text["narrative"] in stdout

    @pytest.mark.parametrize("name, outcome, code, shown", OUTCOMES[2:], ids=IDS[2:])
    def test_a_failures_line_has_null_text(self, name, outcome, code, shown, tmp_path,
                                           monkeypatch):
        lines, raw = _live_check_run(fakes.RecordingClient(outcome), tmp_path, monkeypatch)
        assert lines[0]["code"] == code and lines[0]["text"] is None

    def test_seconds_to_one_decimal_place(self, tmp_path, monkeypatch):
        client = fakes.RecordingClient(fakes.reply([fakes.text_block(TEXT)]))
        lines, raw = _live_check_run(client, tmp_path, monkeypatch,
                                     ticks=[100.0, 112.34])
        assert lines[0]["seconds"] == 12.3 and '"seconds": 12.3' in raw

    def test_no_line_holds_a_request_id(self, tmp_path, monkeypatch):
        reply = fakes.reply([fakes.text_block(TEXT)])
        reply._request_id = "req_stand_in_0001"     # as the SDK's reply carries one
        lines, raw = _live_check_run(fakes.RecordingClient(reply), tmp_path, monkeypatch)
        assert "req_stand_in_0001" not in raw and "request_id" not in raw
        assert not any("request" in key for key in lines[0])

    def test_the_key_prefix_is_never_in_the_file(self, tmp_path, monkeypatch):
        monkeypatch.setenv("ANTHROPIC_API_KEY", "stand-in")
        lines, raw = _live_check_run(
            fakes.RecordingClient(fakes.reply([fakes.text_block(TEXT)])),
            tmp_path, monkeypatch)
        assert raw.count(KEY_PREFIX) == 0 and "stand-in" not in raw


# =============================================================================
# 9g.1: the short-output rule reads the words shown, not the output tokens
# =============================================================================

def _words(count):
    """A triage narrative of exactly count words, with no figure in it."""
    return " ".join(["steady"] * count)


# (words, output tokens, short): the verdict's cases. On claude-sonnet-5-5
# the output tokens include the thinking, so only the words can say short.
SHORT_CASES = [(40, 1500, True), (300, 1500, False), (40, 100, True)]
SHORT_IDS = ["40 words, 1,500 tokens", "300 words, 1,500 tokens", "40 words, 100 tokens"]


def _short_reply(words, tokens):
    return fakes.reply([fakes.thinking_block(), fakes.text_block(_words(words))],
                       output_tokens=tokens)


class Test9gShortOutput:
    def test_the_floor_and_the_word_rule(self):
        from src.step4_output_writer import (
            LOW_WORD_FLOOR, is_short, triage_words, word_count,
        )
        assert LOW_WORD_FLOOR == 110
        # A word is a whitespace-separated run with a letter or a digit in it
        assert word_count("## SUMMARY\n- Marketing Spend of EUR 14,200 (+38.2%) -- ok") == 8
        assert word_count("") == word_count(None) == 0
        # The narrative plus each entry's headline, story and hypothesis;
        # no other field counts
        entry = {"account": "Not Counted Here", "priority": "HIGH",
                 "headline": "three more words", "story": "", "hypothesis": None}
        assert triage_words("Two words", [entry]) == 5
        assert triage_words("Two words", None) == 2
        assert is_short(_words(109), None) and not is_short(_words(110), None)
        assert not is_short(_words(100), [{"story": _words(10)}])

    @pytest.mark.parametrize("words, tokens, short", SHORT_CASES, ids=SHORT_IDS)
    def test_the_shared_decision_reads_words(self, words, tokens, short):
        from streamlit_app.lib.audit import build_audit_record
        from src.step4_output_writer import is_short
        assert is_short(_words(words), None) is short
        # With no account flagged, only the words decide, whatever the tokens
        eff = ({}, 2000, 3.5, 100)
        record = build_audit_record([], eff, "sha256:a", "sha256:b", 1742, tokens,
                                    "end_turn", narrative=_words(words))
        assert record["requires_review"] is short

    @pytest.mark.parametrize("words, tokens, short", SHORT_CASES, ids=SHORT_IDS)
    def test_on_the_command_line(self, cli, capsys, words, tokens, short):
        code, stdout, (line,), _, _ = cli(_short_reply(words, tokens), capsys)
        assert code == 0
        assert line["output_tokens"] == tokens
        # Three accounts are flagged on the sample, so review is required, as
        # it always was; the short warning and reason follow the words alone
        assert line["requires_review"] is True
        warned = "[WARN] Unusually short triage (40 words, under 110)."
        reason = "Reason: the triage is unusually short (40 words, under 110)"
        assert (warned in stdout) is short and (reason in stdout) is short
        if not short:
            assert "nusually short" not in stdout

    @pytest.mark.parametrize("words, tokens, short", SHORT_CASES, ids=SHORT_IDS)
    def test_on_the_page(self, monkeypatch, words, tokens, short):
        import streamlit_app.lib.audit as audit
        real, seen = audit.build_audit_record, []

        def spy(*args, **kwargs):
            seen.append((args, kwargs))
            return real(*args, **kwargs)

        monkeypatch.setattr(audit, "build_audit_record", spy)
        at, _ = _live(_short_reply(words, tokens), monkeypatch)
        (row,) = at.session_state["scan_audit"]
        assert row["tokens_out"] == tokens and row["requires_review"] is True
        # The page gives the rule the triage it shows; with no account
        # flagged, its record would be decided by the words alone
        ((args, kwargs),) = seen
        assert kwargs["narrative"] == _words(words) and kwargs["triage_json"] is None
        assert real([], *args[1:], **kwargs)["requires_review"] is short

    def test_the_stored_worked_example_is_as_today(self, example):
        from config import ACCOUNT_THRESHOLDS, GLOBAL_THRESHOLD, MODIFIED_Z_CUTOFF, NEAR_ZERO
        from src.step4_output_writer import is_short, triage_words, word_count
        from streamlit_app.lib.audit import build_audit_record
        # 504 words (384 in the narrative, 120 in the entries), well over the
        # floor; its flagged accounts ask for review, as they did
        assert word_count(example["narrative"]) == 384
        assert triage_words(example["narrative"], example["triage"]) == 504
        assert not is_short(example["narrative"], example["triage"])
        eff = (ACCOUNT_THRESHOLDS, GLOBAL_THRESHOLD, MODIFIED_Z_CUTOFF, NEAR_ZERO)
        args = ("sha256:a", "sha256:b", example["tokens_in"], example["tokens_out"],
                example["stop_reason"])
        kwargs = dict(narrative=example["narrative"], triage_json=example["triage"])
        assert build_audit_record(example["flagged"], eff, *args, **kwargs)[
            "requires_review"] is True
        assert build_audit_record([], eff, *args, **kwargs)["requires_review"] is False

    def test_the_stored_worked_example_on_the_page(self):
        # The worked example tab shows the stored triage as it did: no short
        # warning, and no run in the session audit
        from streamlit.testing.v1 import AppTest
        at = AppTest.from_file(str(HOME), default_timeout=180).run()
        at.switch_page("views/close_scan.py").run()
        assert not at.exception
        shown = ([m.value for m in at.tabs[0].markdown]
                 + [c.value for c in at.tabs[0].caption]
                 + [w.value for w in at.tabs[0].warning])
        assert not any("nusually short" in value for value in shown)
        runs = at.session_state["scan_audit"] if "scan_audit" in at.session_state else []
        assert runs == []


# =============================================================================
# 9g.3: the words that were no longer true
# =============================================================================

def _prose(path):
    """A page's or README's words with adjacent string literals joined and
    whitespace collapsed, so a phrase split across source lines is found."""
    text = path.read_text(encoding="utf-8")
    text = re.sub(r"[\"']\s*\n\s*[\"']", "", text)
    return " ".join(text.split()).lower()


class Test9gWords:
    def test_no_page_or_readme_says_it_does_not_check_the_numbers(self):
        places = [ROOT / "README.md"] + sorted(APP_DIR.rglob("*.py"))
        found = [path.relative_to(ROOT).as_posix() for path in places
                 if "does not check the numbers" in _prose(path)]
        assert found == []

    def test_how_its_built_says_words(self):
        said = _prose(APP_DIR / "views" / "how_its_built.py")
        assert ("set when accounts are flagged, or when the triage is suspiciously "
                "short (under 110 words, counted in the narrative and the triage "
                "entries shown). a reply cut off at the token limit is never "
                "shown") in said
        assert "truncated" not in said


# =============================================================================
# 9h.1: claims from the measured run, never typed by hand
# =============================================================================

# The owner's live check, as the verdict's section 2 table gives it: since
# Step 10e, the Step 10 check of 13 December 2026
LIVE_CHECK = {"date": "13 December 2026", "model": "claude-sonnet-5-5",
              "input_tokens": 1806, "output_tokens": 1139, "seconds": 8.0}
LIVE_SENTENCE = ("On the sample, a run on 13 December 2026 used 1,806 input and "
                 "1,139 output tokens (thinking included), about 1.5 US cents at "
                 "claude-sonnet-5-5's rates, and the model took 8.0 seconds.")
# A cost or time figure: US cents, a sub-unit amount of money, or seconds
COST_OR_TIME = re.compile(r"US cents|\d\s*cents?\b|(?:EUR|USD|US\$|\$|\u20ac)\s?0\.\d|"
                          r"\d+(?:\.\d+)?\s*seconds?\b", re.IGNORECASE)


def _rebuilt(entry, what="a run"):
    """The cost and time sentence, rebuilt here from a live check's entry and
    config.py's rates: the cents exact in Decimal, rounded half up to one
    decimal place; the seconds as measured, to one decimal place."""
    from decimal import ROUND_HALF_UP, Decimal
    from config import MODEL_RATES_USD_PER_MTOK
    rate_in, rate_out = MODEL_RATES_USD_PER_MTOK[entry["model"]]
    cents = ((Decimal(entry["input_tokens"]) * Decimal(str(rate_in))
              + Decimal(entry["output_tokens"]) * Decimal(str(rate_out)))
             / Decimal(10000)).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
    return ("On the sample, {} on {} used {:,} input and {:,} output tokens "
            "(thinking included), about {} US cents at {}'s rates, and the model "
            "took {:.1f} seconds.".format(what, entry["date"], entry["input_tokens"],
                                          entry["output_tokens"], cents, entry["model"],
                                          entry["seconds"]))


def _source(path):
    """A page's or README's text with adjacent string literals joined and
    whitespace collapsed, case kept."""
    text = re.sub(r"[\"']\s*\n\s*[\"']", "", path.read_text(encoding="utf-8"))
    return " ".join(text.split())


def _no_other_cost_or_time_figure(built, rendered):
    """Every page's source and the README hold no cost or time figure but the
    built sentences (lib/cost.py is the builder itself), and neither does
    the rendered text given."""
    # The scan finds the kinds of line Step 9 typed by hand
    for typed in ("costs about 1.9 US cents", "costs about 2 US cents",
                  "Approximately EUR 0.02.", "Under 15 seconds."):
        assert COST_OR_TIME.search(typed), typed
    places = [ROOT / "README.md"] + [path for path in sorted(APP_DIR.rglob("*.py"))
                                     if path != APP_DIR / "lib" / "cost.py"]
    found = {}
    for path in places:
        said = _source(path)
        if path.name == "README.md":
            # A README is static, so a built sentence there is text (P1's test
            # holds it to the sentence built now). A page builds its sentence,
            # so a copy typed on a page is found.
            for sentence in built:
                said = said.replace(sentence, "")
        hits = COST_OR_TIME.findall(said)
        if hits:
            found[path.relative_to(ROOT).as_posix()] = hits
    assert found == {}
    for value in rendered:
        for sentence in built:
            value = value.replace(sentence, "")
        assert not COST_OR_TIME.search(value), value


def _home_markdown():
    from streamlit.testing.v1 import AppTest
    at = AppTest.from_file(str(APP_DIR / "Home.py"), default_timeout=180).run()
    assert not at.exception
    return [m.value for m in at.markdown]


class Test9hClaimsFromTheMeasuredRun:
    def test_live_check_is_the_measured_run(self):
        import config
        assert config.LIVE_CHECK == LIVE_CHECK

    def test_the_sentence_is_rebuilt_from_live_check_and_the_rates(self):
        import config
        from streamlit_app.lib.cost import live_check_cents, live_check_sentence
        assert str(live_check_cents(config.LIVE_CHECK)) == "1.5"
        assert live_check_sentence(config.LIVE_CHECK) == _rebuilt(config.LIVE_CHECK)
        assert _rebuilt(config.LIVE_CHECK) == LIVE_SENTENCE

    def test_the_cents_round_half_up_at_one_place(self):
        """The rule in all five apps: the cents exact in Decimal, then half up
        to one decimal place. 1,250 input tokens at USD 2 per million are
        exactly 0.25 US cents: half up gives 0.3, half to even would give 0.2."""
        from decimal import Decimal
        import config
        from streamlit_app.lib.cost import live_check_cents, live_check_sentence
        half = dict(config.LIVE_CHECK, input_tokens=1250, output_tokens=0)
        assert live_check_cents(half) == Decimal("0.3")
        assert live_check_cents(dict(half, input_tokens=1249)) == Decimal("0.2")
        assert "about 0.3 US cents" in live_check_sentence(half)
        assert live_check_sentence(half) == _rebuilt(half)

    def test_the_home_page_gives_the_built_sentence(self):
        import config
        shown = [v for v in _home_markdown() if _rebuilt(config.LIVE_CHECK) in v]
        assert shown == ["What it costs. Each run makes one call to Claude Sonnet to "
                         "triage the flagged anomalies. " + _rebuilt(config.LIVE_CHECK)]

    def test_no_other_cost_or_time_figure_on_a_page_or_in_the_readme(self):
        import config
        _no_other_cost_or_time_figure([_rebuilt(config.LIVE_CHECK)], _home_markdown())
        home = _source(APP_DIR / "Home.py")
        assert "1.8 US cents" not in home and "three US dollars" not in home


# =============================================================================
# 9h.2: figures as the prompt writes them
# =============================================================================

def _half_close():
    """The sample close with Marketing Spend's actual at an exact half,
    143,000.50 (45,000.50 over budget): the prompt writes them half to even,
    as 143,000 and +45,000; the check alone would round them half up."""
    from config import CLOSE_FILE, HISTORY_FILE
    from src import figures
    from src.step1_data_loader import load_close, load_history
    from src.step2_detection_engine import detect_anomalies
    close_df, history = load_close(CLOSE_FILE), load_history(HISTORY_FILE)
    close_df.loc[close_df["account"] == "Marketing Spend", "actual"] = 143000.5
    flagged, _ = detect_anomalies(close_df, history)
    return flagged, figures.build(close_df, history, n_flagged=len(flagged))


HALF_TEXT = "Marketing Spend closed at EUR 143,000, a gap of EUR 45,000 to budget."


class Test9hFiguresAsThePromptWritesThem:
    def test_the_prompt_writes_half_to_even(self):
        from src.step3_triage_agent import build_prompt
        flagged, _ = _half_close()
        _, prompt = build_prompt(flagged, "Valencia Operations", "2026-06")
        assert "ACCOUNT: Marketing Spend (actual EUR 143,000)" in prompt
        assert "vs budget (" in prompt and ": budget EUR 98,000, +45,000, " in prompt

    def test_a_figure_written_as_the_prompt_writes_it_gives_no_flag(self):
        from src import figures
        _, run = _half_close()
        assert figures.check(HALF_TEXT, run) == []
        assert figures.check("Marketing Spend closed at EUR 143,001.", run) == []

    def test_without_the_prompts_value_it_would_be_flagged(self):
        from decimal import Decimal
        from src.checks import check_text
        _, run = _half_close()
        kept = [f for f in run.figures if f.value not in (Decimal("143000"), Decimal("45000"))]
        assert [(f.text, f.figure) for f in check_text(
            HALF_TEXT, kept, currency=run.currency, labels=run.labels)] == [
            ("EUR 143,000", "Marketing Spend"), ("EUR 45,000", "Marketing Spend")]

    def test_only_an_exact_half_adds_a_figure(self):
        from decimal import Decimal
        from src.checks import COUNT, MONEY, PERCENT
        from src.figures import PROMPT_MONEY_FORMAT, _values
        assert PROMPT_MONEY_FORMAT == ".0f"
        assert _values(143000.5, MONEY, 2) == (Decimal("143000.5"), Decimal("143000"))
        assert _values(-45000.5, MONEY, 2) == (Decimal("-45000.5"), Decimal("-45000"))
        assert _values(143001.5, MONEY, 2) == (Decimal("143001.5"),)
        assert _values(143000, MONEY, 2) == (Decimal("143000"),)
        assert _values(12.5, PERCENT, 4) == (Decimal("12.5"),)
        assert _values(3.5, COUNT, 4) == (Decimal("3.5"),)

    def test_the_stored_examples_flags_do_not_change(self, example):
        captured = json.loads(SAMPLE_TRIAGE.read_text(encoding="utf-8"))
        assert _flags_of(captured["narrative"], captured["triage"]) == EXAMPLE_FLAGS
        assert example["figure_flags"] == []
