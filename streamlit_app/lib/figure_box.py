# =============================================================================
# lib/figure_box.py: the "Figures and words to check" box (Step 9b)
# =============================================================================
# Under the model's text, on the worked example and on a live run, the page
# shows the figure check's flags in one box: one line per flag, giving the
# flag's own reason, or one line saying nothing was flagged. The box is for
# the reviewer: the check never blocks and never changes the text.
# =============================================================================

import html

from src import figures


def _escape(text):
    """Text as the page prints it: HTML escaped, and a dollar sign kept from
    being read as the start of a formula."""
    return html.escape(str(text)).replace("$", "&#36;")


def figure_box_html(flags):
    """The box's HTML for a list of flags (src/checks.py's Flag)."""
    lines = figures.box_lines(flags)
    if flags:
        body = "<ul style='margin:6px 0 0 0'>{}</ul>".format(
            "".join("<li>{}</li>".format(_escape(line)) for line in lines))
    else:
        body = "<p style='margin:6px 0 0 0'>{}</p>".format(_escape(lines[0]))
    return (
        "<div class='sc-figure-check' style='border:1px solid #D3D1C7;"
        "border-radius:8px;padding:12px 16px;margin:8px 0 12px 0'>"
        "<div style='font-weight:700'>{}</div>{}</div>".format(
            _escape(figures.BOX_TITLE), body))
