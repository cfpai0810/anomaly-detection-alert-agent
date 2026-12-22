# =============================================================================
# lib/note_box.py: the reviewer's note on the page (Step 11)
# =============================================================================
# A saved note shows as its own block in the "Reviewer's note" section: the
# note's text as the reviewer wrote it, line breaks kept, then the line that
# says who added it and when (Note.line). The text and the name are the
# reviewer's own, so both are HTML escaped, and a dollar sign is kept from
# being read as the start of a formula, as in the figure box. The same in
# every project of the series.
# =============================================================================

import html


def _escape(text):
    """Text as the page prints it: HTML escaped, and a dollar sign kept from
    being read as the start of a formula."""
    return html.escape(str(text)).replace("$", "&#36;")


def note_html(note):
    """The saved note's block for a src/review_note.py Note: its text, then
    Note.line."""
    return (
        "<div class='sc-review-note' style='border-left:3px solid #D3D1C7;"
        "padding:4px 0 4px 12px;margin:8px 0 12px 0'>"
        "<div>{}</div><div style='font-size:0.85em;margin-top:6px'>{}</div>"
        "</div>".format(_escape(note.text).replace("\n", "<br>"),
                        _escape(note.line)))
