# =============================================================================
# step4_output_writer.py: Layer 5: Output Writing and Audit Trail
# =============================================================================
# Responsibilities:
#   - write_output():          write the triage narrative + audit record
#   - write_pdf():             controller review pack (added Step 5)
#   - export_anomalies_csv():  the disposition artefact (added Step 6)
#   - Step 9: the figure check's flags after the triage and in a PDF section;
#     the input files with their SHA-256 in the audit, the PDF and the CSV
#
# Knows about: file paths, audit logs, timestamps, PDF, CSV
# Does NOT know about: Claude, detection maths
# =============================================================================

import json
import re
from pathlib import Path
import io
from datetime import datetime, timezone

from reportlab.lib.pagesizes import A4
from reportlab.lib.units     import cm
from reportlab.lib           import colors
from reportlab.lib.styles    import ParagraphStyle
from reportlab.lib.enums     import TA_CENTER, TA_RIGHT
from reportlab.platypus      import (
    SimpleDocTemplate, Paragraph, Spacer,
    HRFlowable, Table, TableStyle, KeepTogether
)

from config import (
    OUTPUT_DIR, AUDIT_LOG, CLOSE_FILE, HISTORY_FILE,
    DEFAULT_ENTITY, CLOSE_PERIOD, MODEL, EFFORT, BENCHMARKS,
    CURRENCY_SYMBOL, CURRENCY_CODE,
)
from src import figures, hashing, lineage
from src.review_note import EARLIER_HEADING, NOTE_HEADING
from src.signoff import pdf_name

# ── Page geometry and palette (same system as Projects 1 and 2) ───────────────
PAGE_W = A4[0] - 4 * cm

DARK_BLUE  = colors.HexColor("#1A3A5C")
MID_BLUE   = colors.HexColor("#2D6A9F")
LIGHT_BLUE = colors.HexColor("#EAF2FB")
FLAG_RED   = colors.HexColor("#A32D2D")
FLAG_BG    = colors.HexColor("#FFF0F0")
AMBER      = colors.HexColor("#854F0B")
AMBER_BG   = colors.HexColor("#FAEEDA")
GREEN      = colors.HexColor("#1D6B0F")
GREEN_BG   = colors.HexColor("#EAF3DE")
BODY_DARK  = colors.HexColor("#1A1A19")
MUTED      = colors.HexColor("#898781")
RULE_COLOR = colors.HexColor("#D3D1C7")
ROW_ALT    = colors.HexColor("#F8F7F2")
TBL_HEADER = colors.HexColor("#E6F1FB")

S_BODY    = ParagraphStyle("Body",   fontName="Helvetica", fontSize=10,
                textColor=BODY_DARK, leading=15)
S_META    = ParagraphStyle("Meta",   fontName="Helvetica", fontSize=8,
                textColor=MUTED, leading=12, alignment=TA_CENTER)
S_CARD    = ParagraphStyle("Card",   fontName="Helvetica", fontSize=9,
                textColor=BODY_DARK, leading=13)
S_NARR    = ParagraphStyle("Narr",   fontName="Helvetica", fontSize=9,
                textColor=BODY_DARK, leading=13)
S_ACCT    = ParagraphStyle("Acct",   fontName="Helvetica-Bold", fontSize=10,
                textColor=DARK_BLUE, leading=13)
S_HEAD    = ParagraphStyle("Head",   fontName="Helvetica-Bold", fontSize=9,
                textColor=MID_BLUE, leading=12)
S_TBL     = ParagraphStyle("Tbl",    fontName="Helvetica", fontSize=8,
                textColor=BODY_DARK, leading=10)
S_TBL_HDR = ParagraphStyle("TblHdr", fontName="Helvetica-Bold", fontSize=8,
                textColor=DARK_BLUE, leading=10)
S_TBL_NUM = ParagraphStyle("TblNum", fontName="Helvetica", fontSize=8,
                textColor=BODY_DARK, leading=10, alignment=TA_RIGHT)
S_STATUS  = ParagraphStyle("Status", fontName="Helvetica-Bold", fontSize=10,
                textColor=DARK_BLUE, leading=13)
S_NOTE_LINE = ParagraphStyle("NoteLine", fontName="Helvetica", fontSize=8,
                textColor=MUTED, leading=13)

PRIORITY_COLORS = {
    "HIGH":   (FLAG_RED, FLAG_BG),
    "MEDIUM": (AMBER,    AMBER_BG),
    "LOW":    (GREEN,    GREEN_BG),
}


def _normalise_account(name):
    """Normalise an account name for tolerant matching: lowercase, collapse
    whitespace, and treat '&' and 'and' as equivalent. Handles the case
    where the model rewords 'Travel & Ent' as 'Travel and Ent'."""
    import re as _re
    n = str(name).lower().strip()
    n = n.replace("&", " and ")
    n = _re.sub(r"\s+", " ", n)
    return n


def _build_triage_lookup(triage_json):
    """Build an account -> triage dict keyed by normalised name, so lookups
    tolerate the model rewording account names."""
    lookup = {}
    if triage_json:
        for t in triage_json:
            key = _normalise_account(t.get("account", ""))
            lookup[key] = t
    return lookup


def file_sha256(path):
    """The audit's older close_hash and history_hash form: 'sha256:' and the
    SHA-256 of the file's raw bytes, from src/hashing.py, the one hash of an
    input file (Step 9c)."""
    return "sha256:" + hashing.file_sha256(path)


def input_paths():
    """The two input files every scan reads, in the order it reads them."""
    return [CLOSE_FILE, HISTORY_FILE]


def run_input_files():
    """input_files for a run (Step 9c): each input file's path, as the audit
    keys it, mapped to the SHA-256 of its raw bytes."""
    return lineage.input_files(input_paths())


def triage_text(narrative, triage_json):
    """The text a sign-off signs (Step 9c): the narrative, then the triage
    entries as JSON, as the model wrote them. Its SHA-256 is the audit
    line's triage_sha256 and the sign-off record's signed_text_sha256."""
    return "{}\n\n{}".format(narrative or "", json.dumps(
        list(triage_json or []), indent=2, ensure_ascii=False))


# Below this many words a triage is suspiciously short (Step 9g). The rule
# reads the words shown, not the output tokens: on the model in config.py
# the output tokens include its thinking, so a short triage written after
# long thinking would pass a token floor. 110 words is three quarters of
# the 150-token floor used before, rounded to ten.
LOW_WORD_FLOOR = 110


def word_count(text):
    """The words in a text as shown (Step 9g): each run of characters between
    whitespace that holds at least one letter or digit. A bullet, a rule or a
    heading's # marks are not words; "EUR", "14,200" and "(+38.2%)" are."""
    return sum(1 for word in (text or "").split()
               if any(char.isalnum() for char in word))


def triage_words(narrative, triage_json):
    """The words a triage shows (Step 9g): the narrative's, plus each triage
    entry's headline, story and hypothesis (figures.TRIAGE_FIELDS), the
    texts the figure check reads."""
    return word_count(narrative) + sum(
        word_count(str(entry.get(field) or ""))
        for entry in (triage_json or []) for field in figures.TRIAGE_FIELDS)


def is_short(narrative, triage_json, floor=LOW_WORD_FLOOR):
    """The short-output rule, shared by the command line, the audit line and
    the page's session audit (Step 9g): fewer than floor words shown."""
    return triage_words(narrative, triage_json) < floor


def box_text(figure_flags):
    """The figure check's flags as the command line and the text file show
    them, after the triage (Step 9b)."""
    return "\n".join([figures.BOX_TITLE.upper()] + [
        "  - " + line for line in figures.box_lines(figure_flags)])


CSV_FOOTER_HEADER = "input_file,sha256"


def csv_hash_footer(input_files=None):
    """The CSV's input files (Step 9c): a blank line, then each input file
    with its full SHA-256, after the table."""
    files = input_files if input_files is not None else run_input_files()
    return "\n{}\n".format(CSV_FOOTER_HEADER) + "".join(
        "{},{}\n".format(path, sha) for path, sha in files.items())


def read_anomalies_csv(source):
    """The anomalies table of a CSV this module wrote (a path or its bytes),
    without the input files after it: what review.py counts."""
    import pandas as pd
    if isinstance(source, (bytes, bytearray)):
        text = bytes(source).decode("utf-8")
    else:
        text = Path(source).read_text(encoding="utf-8")
    lines = text.splitlines(keepends=True)
    for i, line in enumerate(lines):
        if line.strip().rstrip(",") == CSV_FOOTER_HEADER:
            lines = lines[:i]
            break
    return pd.read_csv(io.StringIO("".join(lines))).dropna(how="all")


def pdf_text(value):
    """Escape data, model or reviewer text for a reportlab Paragraph, which
    reads its text as markup: & first, then < and >. Without this a stray
    "<" or "&" in model text stops the PDF from building."""
    return str(value).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def format_money(value, signed=False):
    """An amount with the currency symbol and the sign before the symbol:
    -€30,000, never €-30,000. With signed=True a rise shows a plus sign."""
    amount = round(value)
    sign = "-" if amount < 0 else ("+" if signed else "")
    return "{}{}{:,.0f}".format(sign, CURRENCY_SYMBOL, abs(amount))


def clean_markdown(text):
    """Strip markdown artefacts before PDF rendering. Escapes the text first
    (pdf_text), then turns **bold** into the PDF's own bold markup."""
    text = pdf_text(text)
    text = re.sub(r'\*\*([^*]+)\*\*', r'<b>\1</b>', text)
    text = re.sub(r'^#{1,3}\s*', '', text, flags=re.MULTILINE)
    text = re.sub(r'^---+\s*$',   '', text, flags=re.MULTILINE)
    return text.strip()


def write_output(triage, flagged, flags, tok_in, tok_out, stop_reason, *,
                 model=MODEL, figure_flags=None, input_files=None,
                 triage_json=None):
    """
    Write the triage narrative to a timestamped text file and append one
    JSONL audit record. Two SHA256 hashes (close + history) mean it is
    always possible to tell which input changed between runs.

    Step 9: model is the model that served the call. figure_flags, the
    figure check's flags on the triage, follow the narrative in the text
    file and go in the audit line as figure_check with checks_sha256.
    input_files ({path: SHA-256}; None hashes the two input files) and the
    triage's own SHA-256 (triage_sha256, of the narrative and triage_json)
    go in the audit line too.

    Step 9g: requires_review reads the triage's words (is_short), not
    tok_out. A reply cut off at the token limit never reaches here: the
    model call ends it as reply_cut_off and nothing is written, so the stop
    reason is no reason here (Step 10c).
    """
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    now     = datetime.now(timezone.utc)
    ts_file = now.strftime("%Y-%m-%d_%H-%M-%S")
    ts_log  = now.isoformat()

    out_path = OUTPUT_DIR / "close_triage_{}.txt".format(ts_file)
    header = (
        "CLOSE ANOMALY TRIAGE - GENERATED OUTPUT\n"
        "{sep}\n"
        "Generated:  {ts}\n"
        "Entity:     {entity}\n"
        "Period:     {period}\n"
        "Flagged:    {n} accounts\n"
        "Model:      {model}\n"
        "Tokens:     {ti:,} in / {to:,} out\n"
        "{sep}\n\n"
    ).format(
        sep="=" * 64, ts=ts_log, entity=DEFAULT_ENTITY, period=CLOSE_PERIOD,
        n=len(flagged), model=model, ti=tok_in, to=tok_out,
    )
    body = header + triage
    if figure_flags is not None:
        body += "\n\n" + box_text(figure_flags) + "\n"
    out_path.write_text(body, encoding="utf-8")
    if input_files is None:
        input_files = run_input_files()

    close_hash = file_sha256(CLOSE_FILE)
    history_hash = file_sha256(HISTORY_FILE)

    requires_review = (
        len(flagged) > 0
        or len(flags) > 0
        or is_short(triage, triage_json)
    )

    audit = {
        "run_id":           ts_log,
        "project":          "anomaly-detection-alert-agent",
        "entity":           DEFAULT_ENTITY,
        "close_period":     CLOSE_PERIOD,
        "accounts_flagged": len(flagged),
        "flagged_accounts": [f["account"] for f in flagged],
        "close_hash":       close_hash,
        "history_hash":     history_hash,
        "output_file":      str(out_path),
        "pdf_file":         None,
        "csv_file":         None,
        "model":            model,
        "effort":           EFFORT,
        "input_files":      dict(input_files),
        "triage_sha256":    lineage.text_sha256(triage_text(triage, triage_json)),
        "input_tokens":     tok_in,
        "output_tokens":    tok_out,
        "stop_reason":      stop_reason,
        "detection_flags":  flags,
        "human_reviewed":   False,
        "requires_review":  requires_review,
    }
    if figure_flags is not None:
        audit.update(figures.figure_check_record(figure_flags))
    with open(AUDIT_LOG, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(audit) + "\n")

    print("\n[OK] Output written")
    print("     Triage:    {}".format(out_path.name))
    print("     Audit log: {}".format(AUDIT_LOG.name))
    print("     Close hash:   {}...".format(close_hash[:30]))
    print("     History hash: {}...".format(history_hash[:30]))
    print("     Requires human review: {}".format(requires_review))
    if is_short(triage, triage_json):
        print("     Reason: the triage is unusually short ({} words, under "
              "{})".format(triage_words(triage, triage_json), LOW_WORD_FLOOR))
    return out_path, audit


def _cover_block(entity, period, n_flagged, ts, tok_in, tok_out):
    rows = [
        [Paragraph(
            '<font color="white"><b>MONTH-END CLOSE ANOMALY REVIEW</b></font>',
            ParagraphStyle("CT", fontName="Helvetica-Bold", fontSize=15,
                textColor=colors.white, alignment=TA_CENTER))],
        [Paragraph(
            '<font color="#AACCEE">{}  ·  Close {}  ·  {} accounts flagged</font>'.format(
                pdf_text(entity), pdf_text(period), n_flagged),
            ParagraphStyle("CS", fontName="Helvetica", fontSize=9,
                textColor=colors.HexColor("#AACCEE"), alignment=TA_CENTER))],
        [Paragraph(
            '<font color="#6699BB">Generated {}  ·  {:,}/{:,} tokens  ·  AI triage</font>'.format(
                ts[:10], tok_in, tok_out),
            ParagraphStyle("CM", fontName="Helvetica", fontSize=8,
                textColor=colors.HexColor("#6699BB"), alignment=TA_CENTER))],
    ]
    t = Table(rows, colWidths=[PAGE_W])
    t.setStyle(TableStyle([
        ("BACKGROUND",    (0, 0), (-1, -1), DARK_BLUE),
        ("TOPPADDING",    (0, 0), (0, 0),   16),
        ("BOTTOMPADDING", (0, 0), (0, 0),   5),
        ("TOPPADDING",    (0, 1), (0, 1),   3),
        ("BOTTOMPADDING", (0, 1), (0, 1),   3),
        ("TOPPADDING",    (0, 2), (0, 2),   3),
        ("BOTTOMPADDING", (0, 2), (0, 2),   14),
        ("LEFTPADDING",   (0, 0), (-1, -1), 20),
        ("RIGHTPADDING",  (0, 0), (-1, -1), 20),
    ]))
    return t


def _section_header(title):
    t = Table([[Paragraph(
        '<font color="white"><b>{}</b></font>'.format(title),
        ParagraphStyle("SH", fontName="Helvetica-Bold", fontSize=11,
            textColor=colors.white, leading=14))]], colWidths=[PAGE_W])
    t.setStyle(TableStyle([
        ("BACKGROUND",    (0, 0), (-1, -1), MID_BLUE),
        ("LEFTPADDING",   (0, 0), (-1, -1), 10),
        ("RIGHTPADDING",  (0, 0), (-1, -1), 10),
        ("TOPPADDING",    (0, 0), (-1, -1), 7),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
    ]))
    return t


def _anomaly_card(flag, triage_lookup):
    """One card per flagged account: header with priority badge, variance
    table, and the agent's assessment. Returns a KeepTogether flowable so a
    card never splits across a page break."""
    account     = flag["account"]
    actual      = flag["actual"]
    comparisons = flag["comparisons"]
    volatility  = flag["volatility"]

    t = triage_lookup.get(_normalise_account(account), {})
    priority   = t.get("priority", "").upper() or "REVIEW"
    assessment = t.get("assessment", "")
    hypothesis = t.get("hypothesis", "")
    confidence = t.get("confidence", "")

    tc, bg = PRIORITY_COLORS.get(priority, (MUTED, ROW_ALT))

    hdr = Table([[
        Paragraph(
            '<b>{}</b>  <font size="8" color="#898781">actual {}</font>'.format(
                pdf_text(account), format_money(actual)),
            ParagraphStyle("h", fontName="Helvetica", fontSize=11,
                textColor=DARK_BLUE, leading=14)),
        Paragraph('<b>{}</b>'.format(pdf_text(priority)),
            ParagraphStyle("p", fontName="Helvetica-Bold", fontSize=9,
                textColor=tc, alignment=TA_RIGHT, leading=12)),
    ]], colWidths=[PAGE_W - 3*cm, 3*cm])
    hdr.setStyle(TableStyle([
        ("BACKGROUND",    (0, 0), (-1, -1), bg),
        ("LEFTPADDING",   (0, 0), (-1, -1), 8),
        ("RIGHTPADDING",  (0, 0), (-1, -1), 8),
        ("TOPPADDING",    (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ("VALIGN",        (0, 0), (-1, -1), "MIDDLE"),
    ]))

    rows = [[
        Paragraph("<b>vs</b>", S_TBL_HDR),
        Paragraph("<b>Benchmark</b>", S_TBL_HDR),
        Paragraph("<b>Change</b>", S_TBL_HDR),
        Paragraph("<b>%</b>", S_TBL_HDR),
        Paragraph("<b>Material</b>", S_TBL_HDR),
    ]]
    for bench in BENCHMARKS:
        c = comparisons[bench]
        pct = "{:+.1%}".format(c["pct"]) if c["pct"] is not None else "n/a"
        mat = "yes" if c["material"] else "-"
        rows.append([
            Paragraph(bench, S_TBL),
            Paragraph("{:,.0f}".format(c["benchmark_value"]), S_TBL_NUM),
            Paragraph("{:+,.0f}".format(c["dollar"]), S_TBL_NUM),
            Paragraph(pct, S_TBL_NUM),
            Paragraph(mat, S_TBL),
        ])
    vt = Table(rows, colWidths=[2*cm, 3*cm, 3*cm, 2.5*cm, PAGE_W - 10.5*cm])
    vt.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), TBL_HEADER),
        ("LINEBELOW",  (0, 0), (-1, 0), 0.75, MID_BLUE),
        ("LINEBELOW",  (0, 1), (-1, -1), 0.25, RULE_COLOR),
        ("TOPPADDING", (0, 0), (-1, -1), 3),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
        ("LEFTPADDING", (0, 0), (-1, -1), 6),
        ("RIGHTPADDING", (0, 0), (-1, -1), 6),
    ]))

    if assessment or hypothesis:
        note_text = ""
        if assessment:
            note_text += '<font color="#2D6A9F"><b>{}</b></font>. '.format(
                pdf_text(assessment.capitalize()))
        if hypothesis:
            note_text += '<b>Likely cause:</b> ' + clean_markdown(hypothesis) + " "
        extras = []
        if confidence:
            extras.append("confidence {}".format(pdf_text(confidence)))
        extras.append("volatility {}".format(pdf_text(volatility)))
        note_text += '<font color="#898781">({})</font>'.format(", ".join(extras))
        note = Paragraph(note_text, S_CARD)
    else:
        note = Paragraph(
            '<font color="#898781">volatility {}</font>'.format(pdf_text(volatility)), S_CARD)

    return KeepTogether([hdr, Spacer(1, 0.1*cm), vt, Spacer(1, 0.12*cm),
                         note, Spacer(1, 0.35*cm)])


def update_audit_pdf(pdf_path):
    """Record the PDF path in the most recent audit record."""
    if not AUDIT_LOG.exists():
        return
    lines = AUDIT_LOG.read_text(encoding="utf-8").strip().split("\n")
    if not lines or not lines[-1].strip():
        return
    last = json.loads(lines[-1])
    last["pdf_file"] = str(pdf_path)
    lines[-1] = json.dumps(last)
    AUDIT_LOG.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _threshold_summary_box(account_thresholds, global_threshold, z_cutoff,
                           near_zero):
    """Build a small table showing the effective thresholds for this scan."""
    rows = [[
        Paragraph("<b>Scope</b>", S_TBL_HDR),
        Paragraph("<b>% band</b>", S_TBL_HDR),
        Paragraph("<b>Floor ({})</b>".format(CURRENCY_CODE), S_TBL_HDR),
        Paragraph("<b>Big move ({})</b>".format(CURRENCY_CODE), S_TBL_HDR),
    ]]
    rows.append([
        Paragraph("Global default", S_TBL),
        Paragraph("{:.1%}".format(global_threshold["pct_band"]), S_TBL_NUM),
        Paragraph("{:,.0f}".format(global_threshold["min_dollar_floor"]), S_TBL_NUM),
        Paragraph("{:,.0f}".format(global_threshold["big_dollar"]), S_TBL_NUM),
    ])
    for account in sorted(account_thresholds):
        at = account_thresholds[account]
        rows.append([
            Paragraph(pdf_text(account), S_TBL),
            Paragraph("{:.1%}".format(at["pct_band"]), S_TBL_NUM),
            Paragraph("{:,.0f}".format(at["min_dollar_floor"]), S_TBL_NUM),
            Paragraph("{:,.0f}".format(at["big_dollar"]), S_TBL_NUM),
        ])
    col_widths = [4 * cm, 2.5 * cm, 3 * cm, PAGE_W - 9.5 * cm]
    tbl = Table(rows, colWidths=col_widths)
    tbl.setStyle(TableStyle([
        ("BACKGROUND",    (0, 0), (-1, 0), TBL_HEADER),
        ("LINEBELOW",     (0, 0), (-1, 0), 0.75, MID_BLUE),
        ("LINEBELOW",     (0, 1), (-1, -1), 0.25, RULE_COLOR),
        ("TOPPADDING",    (0, 0), (-1, -1), 3),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
        ("LEFTPADDING",   (0, 0), (-1, -1), 6),
        ("RIGHTPADDING",  (0, 0), (-1, -1), 6),
    ]))
    z_note = Paragraph(
        '<font color="#898781">Modified z-score cutoff: {:.1f}. '
        'Near-zero floor: {}{:,.0f}.</font>'.format(z_cutoff, CURRENCY_SYMBOL, near_zero),
        S_CARD)
    heading = Paragraph("<b>Effective thresholds for this scan</b>", S_HEAD)
    return [heading, Spacer(1, 0.15 * cm), tbl, Spacer(1, 0.1 * cm), z_note]


def _methodology_box(effective_thresholds=None):
    """Explain the detection criteria: what makes an account an anomaly."""
    intro = Paragraph(
        "An account is flagged for review when <b>either</b> test below is met. "
        "Detection is deterministic: the same close data always produces the same flags.",
        S_BODY)

    rows = [
        [Paragraph("<b>Test</b>", S_TBL_HDR),
         Paragraph("<b>What it catches</b>", S_TBL_HDR),
         Paragraph("<b>How it works</b>", S_TBL_HDR)],
        [Paragraph("<b>Materiality</b>", S_TBL),
         Paragraph("Large variances vs prior month, budget, or forecast", S_TBL),
         Paragraph("Flagged if the percentage clears the account band <b>and</b> the "
                   "{} change clears the floor, <b>or</b> the {} change is very "
                   "large on its own. Thresholds are per account: tighter for Revenue "
                   "and Personnel, looser for discretionary costs.".format(
                       CURRENCY_CODE, CURRENCY_CODE), S_TBL)],
        [Paragraph("<b>Unusual for<br/>the account</b>", S_TBL),
         Paragraph("A value out of character with the account's own history", S_TBL),
         Paragraph("A modified z-score (median and MAD, stable on small samples) versus "
                   "the trailing 12 months. A normally stable account that moves at all "
                   "is flagged, because any change to a fixed line is worth checking.", S_TBL)],
    ]
    t = Table(rows, colWidths=[2.6*cm, 4.2*cm, PAGE_W - 6.8*cm])
    t.setStyle(TableStyle([
        ("BACKGROUND",    (0, 0), (-1, 0),  TBL_HEADER),
        ("LINEBELOW",     (0, 0), (-1, 0),  0.75, MID_BLUE),
        ("LINEBELOW",     (0, 1), (-1, -1), 0.25, RULE_COLOR),
        ("TOPPADDING",    (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ("LEFTPADDING",   (0, 0), (-1, -1), 6),
        ("RIGHTPADDING",  (0, 0), (-1, -1), 6),
        ("VALIGN",        (0, 0), (-1, -1), "TOP"),
    ]))

    note = Paragraph(
        "<font color='#898781'>Near-zero bases are handled safely: no percentage is "
        "computed against a tiny or zero benchmark, so a small account cannot produce a "
        "misleading large percentage. The AI triage that follows adds judgement "
        "(priority, timing versus permanent, a likely cause) but never removes a flag.</font>",
        S_CARD)

    elements = [intro, Spacer(1, 0.2*cm), t, Spacer(1, 0.15*cm), note]

    if effective_thresholds is not None:
        et_at, et_gt, et_zc, et_nz = effective_thresholds
        elements.append(Spacer(1, 0.3 * cm))
        elements.extend(_threshold_summary_box(et_at, et_gt, et_zc, et_nz))

    return elements


def _narrative_highlights(triage_narrative):
    """Pull the opening summary sentence and the RECOMMENDED ACTIONS line
    from the triage narrative. The per-account detail already lives in the
    cards, so the notes section shows only these two highlights. Both come
    back as the model wrote them; the caller cleans them once for the PDF."""
    lines = [l.strip() for l in triage_narrative.split("\n") if l.strip()]

    summary = ""
    for line in lines:
        # first real sentence: not a markdown title, a rule, a section
        # marker or an account header such as **Travel & Ent [HIGH]**
        if line.startswith("#") or re.fullmatch(r"-{3,}", line):
            continue
        if line.upper() not in ("ANOMALY TRIAGE",) and not line.rstrip("*").endswith("]"):
            summary = line
            break

    rec = ""
    m = re.search(r'RECOMMENDED ACTIONS[:*\s]*(.+)', triage_narrative, re.IGNORECASE)
    if m:
        rec = m.group(1).strip()

    return summary, rec


def _with_full_stop(text):
    """End a sentence with one full stop, whether or not the model wrote one."""
    return text.rstrip().rstrip(".") + "."


def _triage_narrative_section(triage_json, summary):
    """
    Build the elaborate AI triage section from the structured triage. One
    three-line block per account:
      1. account name, headline number, priority badge
      2. assessment (colour-coded: red permanent, amber timing) + the story
         (which benchmark tells the real story)
      3. likely cause + confidence
    The bottom rule is colour-coded by priority for quick visual scanning.
    Built from the JSON, not from parsing prose, so it is reliable.
    """
    elements = []

    if summary:
        elements.append(Paragraph("<b>Summary.</b> " + clean_markdown(summary), S_BODY))
        elements.append(Spacer(1, 0.3 * cm))

    prio_order = {"HIGH": 0, "MEDIUM": 1, "LOW": 2}
    ordered = sorted(triage_json,
                     key=lambda x: prio_order.get(str(x.get("priority", "")).upper(), 3))

    for t in ordered:
        account    = t.get("account", "")
        priority   = str(t.get("priority", "REVIEW")).upper()
        assessment = str(t.get("assessment", "")).strip()
        headline   = clean_markdown(str(t.get("headline", "")).strip())
        story      = clean_markdown(str(t.get("story", "")).strip())
        hypothesis = clean_markdown(str(t.get("hypothesis", "")).strip())
        confidence = str(t.get("confidence", "")).strip()

        tc, bg = PRIORITY_COLORS.get(priority, (MUTED, ROW_ALT))
        assess_color = "#A32D2D" if assessment.lower() == "permanent" else "#854F0B"
        row_bg = bg if priority == "HIGH" else LIGHT_BLUE

        left  = Paragraph(pdf_text(account), S_ACCT)
        head  = Paragraph(headline, S_HEAD)
        badge = Table([[Paragraph(
            '<font color="white"><b>{}</b></font>'.format(pdf_text(priority)),
            ParagraphStyle("bdg", fontName="Helvetica-Bold", fontSize=8,
                textColor=colors.white, alignment=TA_CENTER, leading=10))]],
            colWidths=[1.9*cm])
        badge.setStyle(TableStyle([
            ("BACKGROUND",    (0, 0), (-1, -1), tc),
            ("TOPPADDING",    (0, 0), (-1, -1), 3),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
        ]))

        line2_bits = []
        if assessment:
            line2_bits.append('<font color="{}"><b>{}</b></font>'.format(
                assess_color, _with_full_stop(pdf_text(assessment.capitalize()))))
        if story:
            line2_bits.append(_with_full_stop(story))
        line2 = Paragraph(" ".join(line2_bits), S_NARR)

        line3_bits = []
        if hypothesis:
            line3_bits.append("<b>Likely cause:</b> " + _with_full_stop(hypothesis))
        if confidence:
            line3_bits.append('<font color="#898781">Confidence {}</font>'.format(
                _with_full_stop(pdf_text(confidence))))
        line3 = Paragraph(" ".join(line3_bits), S_NARR)

        row = Table(
            [[left, head, badge], [line2, "", ""], [line3, "", ""]],
            colWidths=[PAGE_W - 5.9*cm, 4*cm, 1.9*cm])
        row.setStyle(TableStyle([
            ("BACKGROUND",    (0, 0), (-1, -1), row_bg),
            ("SPAN",          (0, 1), (2, 1)),
            ("SPAN",          (0, 2), (2, 2)),
            ("VALIGN",        (0, 0), (-1, 0), "MIDDLE"),
            ("ALIGN",         (1, 0), (1, 0), "RIGHT"),
            ("TOPPADDING",    (0, 0), (-1, 0), 5),
            ("BOTTOMPADDING", (0, 0), (-1, 0), 3),
            ("TOPPADDING",    (0, 1), (-1, 1), 0),
            ("BOTTOMPADDING", (0, 1), (-1, 1), 3),
            ("TOPPADDING",    (0, 2), (-1, 2), 0),
            ("BOTTOMPADDING", (0, 2), (-1, 2), 6),
            ("LEFTPADDING",   (0, 0), (-1, -1), 8),
            ("RIGHTPADDING",  (0, 0), (-1, -1), 8),
            ("LINEBELOW",     (0, -1), (-1, -1), 1, tc),
        ]))
        elements.append(KeepTogether([row, Spacer(1, 0.18 * cm)]))

    return elements


def _build_pdf_story(triage_narrative, flagged, triage_json, tok_in, tok_out,
                     effective_thresholds=None, status_line=None, *,
                     model=MODEL, figure_flags=None, input_files=None, note=None,
                     earlier=None):
    """Assemble the list of ReportLab flowables for the review PDF.

    status_line is the web page's sign-off status (pdf_status_line in
    src/signoff.py), printed under the cover block. None, the default,
    prints nothing, so the CLI's PDF stays as it was.

    Step 9: model is the model that served the triage, in the footer. The
    figure check's flags (figure_flags) print in a short section after the
    AI triage, and the input files print with the first 12 characters of
    each SHA-256 (input_files; None hashes the two input files).

    Step 11: note, when given, is the reviewer's note on the web page's live
    triage (src/review_note.py's Note), printed after the AI triage, in the
    DRAFT and the FINAL PDF alike. The narrative, triage and figure_flags
    are then the draft the reviewer signs (or would sign now); earlier, when
    it lists any, is every other draft (lib/redraft.py's earlier), printed
    after the note under EARLIER_HEADING, each marked not signed."""
    now    = datetime.now(timezone.utc)
    ts_log = now.isoformat()

    triage_lookup = _build_triage_lookup(triage_json)

    prio_order = {"HIGH": 0, "MEDIUM": 1, "LOW": 2}
    def card_key(f):
        p = triage_lookup.get(_normalise_account(f["account"]), {}).get("priority", "").upper()
        return prio_order.get(p, 3)
    ordered = sorted(flagged, key=card_key)

    story = []
    story.append(_cover_block(DEFAULT_ENTITY, CLOSE_PERIOD, len(flagged),
                              ts_log, tok_in, tok_out))
    story.append(Spacer(1, 0.4 * cm))
    if status_line is not None:
        # The reviewer's name is in it: escaped, never read as markup
        story.append(Paragraph(pdf_text(status_line), S_STATUS))
        story.append(Spacer(1, 0.3 * cm))

    summary, _ = _narrative_highlights(triage_narrative)
    story.append(_section_header("AI TRIAGE ASSESSMENT"))
    story.append(Spacer(1, 0.25 * cm))
    if triage_json:
        for element in _triage_narrative_section(triage_json, summary):
            story.append(element)
    elif summary:
        story.append(Paragraph("<b>Summary.</b> " + clean_markdown(summary), S_BODY))
    story.append(Spacer(1, 0.25 * cm))

    # The reviewer's note (the web page's live triage only, Step 11): the
    # reviewer's words, in the standard fonts' characters and escaped
    if note is not None:
        story.append(_section_header(pdf_text(NOTE_HEADING.upper())))
        story.append(Spacer(1, 0.2 * cm))
        story.append(Paragraph(
            pdf_text(pdf_name(note.text)).replace("\n", "<br/>"), S_BODY))
        story.append(Spacer(1, 0.1 * cm))
        story.append(Paragraph(pdf_text(pdf_name(note.line)), S_NOTE_LINE))
        story.append(Spacer(1, 0.25 * cm))

    # The drafts not signed (Step 11): each draft's label and "not signed",
    # its text (the narrative, then the triage entries as the model wrote
    # them), then its flags, or the line that says nothing was flagged
    if earlier:
        story.append(_section_header(pdf_text(EARLIER_HEADING.upper())))
        story.append(Spacer(1, 0.2 * cm))
        for item in earlier:
            story.append(Paragraph("<b>{}</b>, {}".format(
                pdf_text(item["label"]), pdf_text(item["status"])), S_BODY))
            story.append(Spacer(1, 0.1 * cm))
            for para in item["text"].split("\n\n"):
                if para.strip():
                    story.append(Paragraph(
                        pdf_text(para.strip()).replace("\n", "<br/>"), S_NOTE_LINE))
                    story.append(Spacer(1, 0.1 * cm))
            for line in item["flags"] or [figures.NOTHING_TO_FLAG]:
                story.append(Paragraph(pdf_text(line), S_NOTE_LINE))
            story.append(Spacer(1, 0.25 * cm))

    # The figure check on the triage (Step 9b)
    if figure_flags is not None:
        story.append(_section_header(figures.BOX_TITLE.upper()))
        story.append(Spacer(1, 0.2 * cm))
        for line in figures.box_lines(figure_flags):
            story.append(Paragraph(pdf_text(line), S_BODY))
            story.append(Spacer(1, 0.1 * cm))
        story.append(Spacer(1, 0.25 * cm))

    story.append(_section_header("VARIANCE DETAIL BY ACCOUNT"))
    story.append(Spacer(1, 0.25 * cm))
    for f in ordered:
        story.append(_anomaly_card(f, triage_lookup))

    story.append(_section_header("HOW ACCOUNTS ARE FLAGGED"))
    story.append(Spacer(1, 0.2 * cm))
    for element in _methodology_box(effective_thresholds):
        story.append(element)
    story.append(Spacer(1, 0.4 * cm))

    # The input files, each with the first 12 characters of its SHA-256
    # (Step 9c); the audit line and the CSV carry them in full
    story.append(_section_header("INPUT FILES"))
    story.append(Spacer(1, 0.2 * cm))
    for path, sha in (input_files if input_files is not None
                      else run_input_files()).items():
        story.append(Paragraph("{}  SHA-256 {}".format(
            pdf_text(path), lineage.short(sha)), S_BODY))
    story.append(Spacer(1, 0.4 * cm))

    story.append(HRFlowable(width="100%", thickness=0.5, color=RULE_COLOR))
    story.append(Spacer(1, 0.15 * cm))
    story.append(Paragraph(
        "AI Anomaly Detection and Alert Agent  ·  {}  ·  {}  ·  "
        "Detection is deterministic; triage is an AI hypothesis for human review.".format(
            pdf_text(model), ts_log[:10]),
        S_META))

    return story


def _build_pdf_doc(target):
    """Create a SimpleDocTemplate writing to *target* (path string or buffer)."""
    return SimpleDocTemplate(
        target, pagesize=A4,
        rightMargin=2*cm, leftMargin=2*cm, topMargin=2*cm, bottomMargin=2*cm,
        title="Close Anomaly Review - {}".format(CLOSE_PERIOD),
        author="AI Anomaly Detection and Alert Agent",
    )


def write_pdf(triage_narrative, flagged, triage_json, tok_in, tok_out, *,
              model=MODEL, figure_flags=None, input_files=None):
    """
    Build the controller review pack and write it to OUTPUT_DIR. Step 9:
    model, figure_flags and input_files as in _build_pdf_story.
    """
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    now      = datetime.now(timezone.utc)
    ts_file  = now.strftime("%Y-%m-%d_%H-%M-%S")
    pdf_path = OUTPUT_DIR / "close_review_{}.pdf".format(ts_file)

    story = _build_pdf_story(triage_narrative, flagged, triage_json,
                             tok_in, tok_out, model=model,
                             figure_flags=figure_flags, input_files=input_files)
    doc = _build_pdf_doc(str(pdf_path))
    doc.build(story)
    update_audit_pdf(pdf_path)

    print("[OK] PDF written")
    print("     PDF:  {}".format(pdf_path.name))
    print("     Size: {:.1f} KB".format(pdf_path.stat().st_size / 1024))
    return pdf_path


def build_pdf_bytes(triage_narrative, flagged, triage_json, tok_in, tok_out,
                    effective_thresholds=None, status_line=None, *,
                    model=MODEL, figure_flags=None, input_files=None, note=None,
                    earlier=None):
    """Build the review PDF in memory and return the bytes. The web page
    passes its sign-off status_line (DRAFT or FINAL); without one the PDF
    has no status line, as the CLI's. Step 9: model, figure_flags and
    input_files as in _build_pdf_story; Step 11: and the reviewer's note,
    and the drafts not signed (earlier)."""
    story = _build_pdf_story(triage_narrative, flagged, triage_json,
                             tok_in, tok_out, effective_thresholds,
                             status_line, model=model,
                             figure_flags=figure_flags, input_files=input_files,
                             note=note, earlier=earlier)
    buf = io.BytesIO()
    doc = _build_pdf_doc(buf)
    doc.build(story)
    return buf.getvalue()


def update_audit_csv(csv_path):
    """Record the CSV path in the most recent audit record."""
    if not AUDIT_LOG.exists():
        return
    lines = AUDIT_LOG.read_text(encoding="utf-8").strip().split("\n")
    if not lines or not lines[-1].strip():
        return
    last = json.loads(lines[-1])
    last["csv_file"] = str(csv_path)
    lines[-1] = json.dumps(last)
    AUDIT_LOG.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _build_csv_rows(flagged, triage_json):
    """Build the anomaly CSV rows as a list of dicts."""
    triage_lookup = _build_triage_lookup(triage_json)
    rows = []
    for f in flagged:
        account = f["account"]
        t       = triage_lookup.get(_normalise_account(account), {})
        c       = f["comparisons"]

        def pct_str(bench, comps=c):
            p = comps[bench]["pct"]
            return "" if p is None else "{:.1%}".format(p)

        rows.append({
            "account":             account,
            "actual":              f["actual"],
            "vs_prior_eur":        c["prior"]["dollar"],
            "vs_prior_pct":        pct_str("prior"),
            "vs_budget_eur":       c["budget"]["dollar"],
            "vs_budget_pct":       pct_str("budget"),
            "vs_forecast_eur":     c["forecast"]["dollar"],
            "vs_forecast_pct":     pct_str("forecast"),
            "material_benchmarks": "+".join(f["material_benchmarks"]) if f["material_benchmarks"] else "",
            "volatility":          f["volatility"],
            "agent_priority":      t.get("priority", ""),
            "agent_assessment":    t.get("assessment", ""),
            "agent_headline":      t.get("headline", ""),
            "agent_story":         t.get("story", ""),
            "agent_hypothesis":    t.get("hypothesis", ""),
            "agent_confidence":    t.get("confidence", ""),
            "disposition":         "",
            "reviewed_by":         "",
        })
    return rows


def export_anomalies_csv(flagged, triage_json, input_files=None):
    """
    Export the anomaly list with a disposition column: the governance
    artefact the controller works from. Step 9c: the same bytes as
    build_csv_bytes, so the input files follow the table.
    """
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    now      = datetime.now(timezone.utc)
    ts_file  = now.strftime("%Y-%m-%d_%H-%M-%S")
    csv_path = OUTPUT_DIR / "anomalies_{}.csv".format(ts_file)

    csv_path.write_bytes(build_csv_bytes(flagged, triage_json, input_files))
    update_audit_csv(csv_path)

    print("[OK] Anomalies CSV exported")
    print("     CSV:  {}".format(csv_path.name))
    print("     Rows: {} (disposition column blank for controller)".format(
        len(flagged)))
    return csv_path


def build_csv_bytes(flagged, triage_json, input_files=None):
    """Build the anomalies CSV in memory and return UTF-8 bytes. Step 9c:
    after the table, a blank line and the input files with their full
    SHA-256, so the CSV carries the same hashes as the audit line
    (input_files; None hashes the two input files). read_anomalies_csv
    reads the table back without them."""
    import pandas as pd
    rows = _build_csv_rows(flagged, triage_json)
    table = pd.DataFrame(rows).to_csv(index=False)
    # The footer's rows end as the table's do
    newline = "\r\n" if table.endswith("\r\n") else "\n"
    footer = csv_hash_footer(input_files).replace("\n", newline)
    return (table + footer).encode("utf-8")
