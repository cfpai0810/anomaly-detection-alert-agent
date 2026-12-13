"""Step 10e on Project 3: the reviewer's verdict of 13 December, section 5,
item 1: the cost line from Step 10's live check (13 December 2026),
rebuilt as in 9h, on the Home page.

No test reaches the network or needs a key.
"""

from tests.test_step9 import (  # noqa: F401  (helpers)
    ROOT, _home_markdown, _rebuilt,
)


def _shipped():
    """Every shipped text file: the README, config.py, main.py, review.py and
    the files under src, streamlit_app and scripts."""
    places = [ROOT / "README.md", ROOT / "config.py", ROOT / "main.py", ROOT / "review.py"]
    places += [path for folder in ("src", "streamlit_app", "scripts")
               for path in sorted((ROOT / folder).rglob("*.py"))]
    return {path.relative_to(ROOT).as_posix(): path.read_text(encoding="utf-8")
            for path in places if path.exists()}


class Test10eItem1TheCostLine:
    def test_the_entry_is_the_step10_run(self):
        import config
        assert config.LIVE_CHECK == {"date": "13 December 2026",
                                     "model": "claude-sonnet-5-5", "input_tokens": 1806,
                                     "output_tokens": 1139, "seconds": 8.0}

    def test_the_home_cost_line_says_13_december_and_never_7(self):
        import config
        built = _rebuilt(config.LIVE_CHECK)
        shown = _home_markdown()
        (line,) = [v for v in shown if built in v]
        assert "13 December 2026" in line
        assert "about 1.5 US cents" in line and "took 8.0 seconds" in line
        assert not any("7 December 2026" in v for v in shown)

    def test_no_shipped_text_names_7_december(self):
        found = [name for name, text in _shipped().items() if "7 December 2026" in text]
        assert found == []


class TestEverything:
    def test_no_key_prefix_in_this_file(self):
        prefix = "-".join(("sk", "ant"))
        assert prefix not in (ROOT / "tests" / "test_step10e.py").read_text(encoding="utf-8")
