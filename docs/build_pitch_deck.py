"""Build the TrustFlow AI hackathon pitch deck (docs/TrustFlow_AI_Pitch.pptx).

Run:  python docs/build_pitch_deck.py
"""

from __future__ import annotations

from pathlib import Path

from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.util import Emu, Inches, Pt

# Palette (matches the app: slate + blue/indigo fintech SaaS)
NAVY = RGBColor(0x0B, 0x12, 0x20)
INK = RGBColor(0x0F, 0x17, 0x2A)
TEXT2 = RGBColor(0x47, 0x55, 0x69)
MUTED = RGBColor(0x64, 0x74, 0x8B)
LINE = RGBColor(0xE2, 0xE8, 0xF0)
SOFT = RGBColor(0xF1, 0xF5, 0xF9)
BLUE = RGBColor(0x25, 0x63, 0xEB)
BLUE_SOFT = RGBColor(0xEF, 0xF6, 0xFF)
INDIGO = RGBColor(0x4F, 0x46, 0xE5)
RED = RGBColor(0xDC, 0x26, 0x26)
RED_SOFT = RGBColor(0xFE, 0xF2, 0xF2)
GREEN = RGBColor(0x05, 0x96, 0x69)
GREEN_SOFT = RGBColor(0xEC, 0xFD, 0xF5)
AMBER = RGBColor(0xB4, 0x53, 0x09)
WHITE = RGBColor(0xFF, 0xFF, 0xFF)
LIGHT = RGBColor(0xCB, 0xD5, 0xE1)

FONT = "Segoe UI"
W, H = Inches(13.333), Inches(7.5)

prs = Presentation()
prs.slide_width, prs.slide_height = W, H
BLANK = prs.slide_layouts[6]


def rect(slide, x, y, w, h, fill, line=None, shape=MSO_SHAPE.RECTANGLE, radius=None):
    s = slide.shapes.add_shape(shape, x, y, w, h)
    s.fill.solid()
    s.fill.fore_color.rgb = fill
    if line is None:
        s.line.fill.background()
    else:
        s.line.color.rgb = line
        s.line.width = Pt(1)
    s.shadow.inherit = False
    if radius is not None and shape == MSO_SHAPE.ROUNDED_RECTANGLE:
        s.adjustments[0] = radius
    return s


def text(slide, x, y, w, h, runs, size=16, color=INK, bold=False, align=PP_ALIGN.LEFT,
         anchor=MSO_ANCHOR.TOP, spacing=1.1):
    """runs: str, or list of paragraphs; each paragraph is str or list of (text, {opts})."""
    tb = slide.shapes.add_textbox(x, y, w, h)
    tf = tb.text_frame
    tf.word_wrap = True
    tf.margin_left = tf.margin_right = Emu(0)
    tf.margin_top = tf.margin_bottom = Emu(0)
    tf.vertical_anchor = anchor
    paras = runs if isinstance(runs, list) else [runs]
    for i, para in enumerate(paras):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.alignment = align
        p.line_spacing = spacing
        parts = para if isinstance(para, list) else [(para, {})]
        for t, opt in parts:
            r = p.add_run()
            r.text = t
            f = r.font
            f.name = FONT
            f.size = Pt(opt.get("size", size))
            f.bold = opt.get("bold", bold)
            f.color.rgb = opt.get("color", color)
        if isinstance(para, list) and para and para[0][1].get("space_after") is not None:
            p.space_after = Pt(para[0][1]["space_after"])
    return tb


def pill(slide, x, y, w, h, label, fill, fg, size=12, bold=True, line=None):
    s = rect(slide, x, y, w, h, fill, line=line, shape=MSO_SHAPE.ROUNDED_RECTANGLE, radius=0.5)
    tf = s.text_frame
    tf.margin_left = tf.margin_right = Inches(0.08)
    tf.margin_top = tf.margin_bottom = Emu(0)
    tf.vertical_anchor = MSO_ANCHOR.MIDDLE
    p = tf.paragraphs[0]
    p.alignment = PP_ALIGN.CENTER
    r = p.add_run()
    r.text = label
    r.font.name, r.font.size, r.font.bold = FONT, Pt(size), bold
    r.font.color.rgb = fg
    return s


def header(slide, kicker, title, page):
    rect(slide, 0, 0, W, H, WHITE)
    rect(slide, 0, 0, Inches(0.12), H, BLUE)
    text(slide, Inches(0.7), Inches(0.5), Inches(11), Inches(0.35), kicker.upper(), size=12, color=BLUE, bold=True)
    text(slide, Inches(0.7), Inches(0.85), Inches(12), Inches(0.9), title, size=28, bold=True)
    text(slide, Inches(0.7), Inches(7.0), Inches(6), Inches(0.3), "TrustFlow AI  ·  Infer-a-Thon 2026, Track 1", size=10, color=MUTED)
    text(slide, Inches(11.6), Inches(7.0), Inches(1.0), Inches(0.3), str(page), size=10, color=MUTED, align=PP_ALIGN.RIGHT)


def card(slide, x, y, w, h, title, body, accent=BLUE, fill=WHITE, title_size=16, body_size=13):
    rect(slide, x, y, w, h, fill, line=LINE, shape=MSO_SHAPE.ROUNDED_RECTANGLE, radius=0.06)
    rect(slide, x + Inches(0.25), y + Inches(0.28), Inches(0.45), Inches(0.06), accent)
    text(slide, x + Inches(0.25), y + Inches(0.48), w - Inches(0.5), Inches(0.5), title, size=title_size, bold=True)
    text(slide, x + Inches(0.25), y + Inches(0.98), w - Inches(0.5), h - Inches(1.1), body, size=body_size, color=TEXT2, spacing=1.18)


def table(slide, x, y, col_w, rows, header_fill=INK, row_h=Inches(0.48), size=12.5, first_bold=True):
    n_rows, n_cols = len(rows), len(rows[0])
    shp = slide.shapes.add_table(n_rows, n_cols, x, y, sum(col_w, Emu(0)), row_h * n_rows)
    tbl = shp.table
    for ci, cw in enumerate(col_w):
        tbl.columns[ci].width = cw
    for ri, row in enumerate(rows):
        tbl.rows[ri].height = row_h
        for ci, val in enumerate(row):
            cell = tbl.cell(ri, ci)
            cell.fill.solid()
            cell.fill.fore_color.rgb = header_fill if ri == 0 else (WHITE if ri % 2 else SOFT)
            cell.margin_left = cell.margin_right = Inches(0.12)
            cell.vertical_anchor = MSO_ANCHOR.MIDDLE
            tf = cell.text_frame
            tf.word_wrap = True
            p = tf.paragraphs[0]
            r = p.add_run()
            r.text = str(val)
            r.font.name = FONT
            r.font.size = Pt(size if ri else size - 0.5)
            r.font.bold = ri == 0 or (first_bold and ci == 0)
            r.font.color.rgb = WHITE if ri == 0 else (INK if ci == 0 else TEXT2)
    return tbl


# ---------- 1. Title ----------
s = prs.slides.add_slide(BLANK)
rect(s, 0, 0, W, H, NAVY)
rect(s, Inches(-2), Inches(-3), Inches(9), Inches(9), INDIGO, shape=MSO_SHAPE.OVAL).fill.fore_color.brightness = -0.35
s.shapes[-1].fill.fore_color.rgb = RGBColor(0x1E, 0x1B, 0x4B)
rect(s, Inches(9), Inches(3.5), Inches(7), Inches(7), RGBColor(0x0F, 0x24, 0x52), shape=MSO_SHAPE.OVAL)
mark = rect(s, Inches(0.9), Inches(1.0), Inches(0.7), Inches(0.7), BLUE, shape=MSO_SHAPE.ROUNDED_RECTANGLE, radius=0.25)
text(s, Inches(1.8), Inches(1.08), Inches(6), Inches(0.6), "TrustFlow AI", size=26, color=WHITE, bold=True)
text(s, Inches(0.9), Inches(2.4), Inches(11), Inches(1.8),
     ["Catch every supplier mismatch", "before you pay."], size=50, color=WHITE, bold=True, spacing=1.0)
text(s, Inches(0.9), Inches(4.35), Inches(10.5), Inches(0.9),
     "A proactive transaction agent for shopkeepers and suppliers. It checks every order from purchase to payment, "
     "finds shortages, wrong products, price changes and duplicate payments on its own, and explains them in plain language.",
     size=17, color=LIGHT, spacing=1.25)
x = Inches(0.9)
for lbl in ("Superlinked SIE", "LangGraph", "English · Tamil · Tanglish", "Human approval on every payout"):
    wpx = Inches(0.25 + 0.115 * len(lbl))
    pill(s, x, Inches(5.75), wpx, Inches(0.42), lbl, RGBColor(0x1E, 0x29, 0x3B), LIGHT, size=12, bold=False,
         line=RGBColor(0x33, 0x41, 0x55))
    x += wpx + Inches(0.15)
text(s, Inches(0.9), Inches(6.75), Inches(8), Inches(0.35), "Infer-a-Thon 2026  ·  Track 1: Business Transaction Resolution",
     size=12, color=MUTED)

# ---------- 2. Problem ----------
s = prs.slides.add_slide(BLANK)
header(s, "The problem", "Small shops lose money in the gaps between documents", 2)
text(s, Inches(0.7), Inches(1.75), Inches(12), Inches(0.8),
     "A shopkeeper's order is spread across WhatsApp chats, PDF invoices, paper delivery slips and UPI screenshots. "
     "Nobody compares them line by line, so mistakes are found late, or never.", size=16, color=TEXT2, spacing=1.2)
cw, gap, y0 = Inches(2.85), Inches(0.22), Inches(2.85)
items = [
    ("Short deliveries", "Ordered 10 boxes, 8 arrived. The invoice still bills 10.", RED),
    ("Wrong products", "Ordered Parle-G biscuits. Tata Salt was delivered.", RED),
    ("Silent price changes", "Agreed ₹180 a crate. The invoice says ₹205.", AMBER),
    ("Double payments", "The same invoice paid twice over UPI.", AMBER),
]
for i, (t, b, a) in enumerate(items):
    card(s, Inches(0.7) + (cw + gap) * i, y0, cw, Inches(2.2), t, b, accent=a)
rect(s, Inches(0.7), Inches(5.4), Inches(11.95), Inches(1.25), BLUE_SOFT, line=RGBColor(0xBF, 0xDB, 0xFE),
     shape=MSO_SHAPE.ROUNDED_RECTANGLE, radius=0.1)
text(s, Inches(1.0), Inches(5.55), Inches(11.4), Inches(1.0),
     [[("Existing tools wait to be asked. ", {"bold": True, "color": INK}),
       ("Accounting apps and helpdesks need clean English forms and a ticket. They cannot read a Tamil voice note or a blurry "
        "delivery slip, and they never raise the problem on their own.", {})]],
     size=15, color=TEXT2, spacing=1.2, anchor=MSO_ANCHOR.MIDDLE)

# ---------- 3. Solution ----------
s = prs.slides.add_slide(BLANK)
header(s, "The solution", "TrustFlow AI checks the whole chain on its own", 3)
steps = ["Purchase Order", "Supplier Order", "Goods Received", "Invoice", "Payment"]
sw, sg, sy = Inches(2.05), Inches(0.42), Inches(2.0)
for i, st in enumerate(steps):
    sx = Inches(0.7) + (sw + sg) * i
    bad = st in ("Goods Received", "Invoice")
    pill(s, sx, sy, sw, Inches(0.7), st, RED_SOFT if bad else BLUE_SOFT, RED if bad else BLUE, size=14,
         line=RGBColor(0xFE, 0xCA, 0xCA) if bad else RGBColor(0xBF, 0xDB, 0xFE))
    if i < len(steps) - 1:
        text(s, sx + sw + Inches(0.08), sy + Inches(0.12), Inches(0.3), Inches(0.5), "→", size=22, color=MUTED)
text(s, Inches(0.7), Inches(2.85), Inches(12), Inches(0.4),
     "Every step is compared with the one before it. A mismatch becomes a finding with evidence, rupee impact and a next action.",
     size=14, color=TEXT2)
cw = Inches(3.85)
card(s, Inches(0.7), Inches(3.55), cw, Inches(2.6), "1. Detect on its own",
     "A deterministic scanner runs after every upload and change. It never waits for the shopkeeper to ask.", accent=BLUE)
card(s, Inches(0.7) + cw + Inches(0.2), Inches(3.55), cw, Inches(2.6), "2. Explain with evidence",
     "Each finding links the exact PO, supplier order, delivery, invoice and payment, with expected vs actual values.",
     accent=INDIGO)
card(s, Inches(0.7) + (cw + Inches(0.2)) * 2, Inches(3.55), cw, Inches(2.6), "3. Resolve safely",
     "The AI assistant suggests a credit note, replacement or refund hold. Nothing that moves money runs without approval.",
     accent=GREEN)
text(s, Inches(0.7), Inches(6.35), Inches(12), Inches(0.4),
     [[("On the demo data: ", {"bold": True, "color": INK}),
       ("14 findings across 9 transactions, found with zero questions asked.", {})]], size=14, color=TEXT2)

# ---------- 4. What it catches ----------
s = prs.slides.add_slide(BLANK)
header(s, "Proactive findings", "What TrustFlow AI catches without being asked", 4)
rows = [
    ["Issue", "Where it shows up", "Demo example", "Impact"],
    ["Short delivery", "Invoice vs Goods Received", "INV-1024: billed 10 boxes, received 8", "₹240"],
    ["Wrong product", "Goods Received vs PO", "INV-1030: Tata Salt instead of Parle-G", "₹2,160"],
    ["Supplier changed the price", "Supplier Order vs PO", "SO-605: ₹205/crate vs agreed ₹180", "₹250"],
    ["Invoice overcharge", "Invoice vs PO (rate limit)", "INV-1028: +13.9%, limit is 1%", "₹250"],
    ["Duplicate payment", "Payment vs Payment", "PAY-903B: INV-1026 paid twice", "₹2,400"],
    ["Unconfirmed order", "Supplier Order status", "SO-604 never confirmed", "₹2,400"],
    ["No delivery record", "Invoice vs Goods Received", "INV-1027 billed, nothing logged", "₹2,400"],
    ["Overdue / unpaid", "Invoice vs Payments", "INV-1027 past due date", "₹2,400"],
]
table(s, Inches(0.7), Inches(1.85), [Inches(2.7), Inches(3.1), Inches(4.9), Inches(1.25)], rows, row_h=Inches(0.5), size=13)
text(s, Inches(0.7), Inches(6.5), Inches(12), Inches(0.4),
     "Severity is scored from the rupee impact and the category. Repeated scans never create duplicate findings.",
     size=13, color=MUTED)

# ---------- 5. SIE usage ----------
s = prs.slides.add_slide(BLANK)
header(s, "Built on Superlinked SIE", "Seven SIE models do the reading, matching and checking", 5)
rows = [
    ["Job", "SIE call", "Model"],
    ["Pull invoice numbers, quantities, vendors from messy text", "extract", "fastino/gliner2-large-v1"],
    ["Classify the dispute type", "extract (Decide)", "fastino/GLiNER2.5-Decide"],
    ["Match messy product names (Tamil, Tanglish, typos)", "encode", "BAAI/bge-m3"],
    ["Re-rank product candidates", "score", "tencent/R3-rerank-0.6b"],
    ["Check every outgoing message before it is sent", "extract (Guard)", "fastino/gliguard-LLMGuardrails-300M"],
    ["Transcribe Tamil and English voice notes", "audio", "openai/whisper-large-v3-turbo"],
    ["Read photographed delivery slips", "vision chat", "Qwen/Qwen3.5-4B"],
]
table(s, Inches(0.7), Inches(1.85), [Inches(6.0), Inches(2.0), Inches(3.95)], rows, row_h=Inches(0.52), size=13)
text(s, Inches(0.7), Inches(6.2), Inches(12), Inches(0.6),
     "Models were picked by measured tests on Tamil, Tanglish and English product queries. If SIE is offline, a local "
     "RapidFuzz + TF-IDF fallback keeps the app running.", size=13, color=MUTED, spacing=1.2)

# ---------- 6. Messy input example ----------
s = prs.slides.add_slide(BLANK)
header(s, "SIE in action", "From a misheard Tamil voice note to the right dispute", 6)
flow = [
    ("Voice note", "Shopkeeper speaks Tamil: \"INV 1030, ordered Parle-G, got Tata Salt\"", SOFT, INK),
    ("Whisper (SIE)", "Transcribes it, but mishears: \"பார்லைசி\" and \"டாட்டாவுப் போனைப்\"", SOFT, INK),
    ("extract (SIE)", "Finds vendor Kaveri, invoice INV-1030, claim type: wrong product, and both products", BLUE_SOFT, BLUE),
    ("encode + score (SIE)", "Ordered → Parle-G Gold (0.83).  Received → Tata Salt 1kg (0.73)", BLUE_SOFT, BLUE),
    ("Dispute", "Wrong product, ₹2,160. Routed to Kaveri's supply contact. Replacement order awaits approval", GREEN_SOFT, GREEN),
]
fy = Inches(1.85)
for i, (t, b, fill, fg) in enumerate(flow):
    yy = fy + Inches(0.92) * i
    pill(s, Inches(0.7), yy, Inches(2.6), Inches(0.68), t, fill, fg, size=14)
    text(s, Inches(3.55), yy + Inches(0.17), Inches(9.1), Inches(0.5), b, size=15, color=TEXT2)
text(s, Inches(0.7), Inches(6.5), Inches(12), Inches(0.4),
     "Even when speech-to-text gets the words wrong, SIE's multilingual matching still finds the right products.",
     size=13, color=MUTED)

# ---------- 7. Architecture ----------
s = prs.slides.add_slide(BLANK)
header(s, "How it works", "A simple pipeline with a human in the loop", 7)
cols = [
    ("Intake", "WhatsApp text, voice notes, photos, PDF invoices, bank CSVs", BLUE),
    ("Understand", "SIE extract, Whisper, vision OCR; readability check refuses unreadable slips", INDIGO),
    ("Match & scan", "SIE encode + score link records; scanner compares PO → SO → GRN → Invoice → Payment", INDIGO),
    ("Investigate", "LangGraph agent applies supplier agreement rules and weighs both sides' evidence", BLUE),
    ("Act safely", "SIE guard checks messages; approval gate; mock APIs issue CN- / REP- / RFD- refs", GREEN),
]
cw, cg = Inches(2.27), Inches(0.15)
for i, (t, b, a) in enumerate(cols):
    card(s, Inches(0.7) + (cw + cg) * i, Inches(1.95), cw, Inches(3.3), t, b, accent=a, title_size=16, body_size=12.5)
rect(s, Inches(0.7), Inches(5.5), Inches(11.95), Inches(1.15), SOFT, line=LINE, shape=MSO_SHAPE.ROUNDED_RECTANGLE, radius=0.1)
text(s, Inches(1.0), Inches(5.62), Inches(11.4), Inches(0.95),
     [[("Floating AI assistant on every page: ", {"bold": True, "color": INK}),
       ("ask why something was flagged, challenge a finding, add context or a photo, and get suggested next actions. "
        "Stack: Flask, SQLAlchemy (SQLite), LangGraph, Superlinked SIE.", {})]],
     size=14, color=TEXT2, spacing=1.2, anchor=MSO_ANCHOR.MIDDLE)

# ---------- 8. Trust ----------
s = prs.slides.add_slide(BLANK)
header(s, "Trust and safety", "Designed so the AI never moves money on its own", 8)
items = [
    ("Human approval", "Credit notes, replacements and refunds all wait for the shopkeeper's approval.", GREEN),
    ("Refuses to guess", "Blurry slips or unclear products trigger a clarification question, not a made-up answer.", AMBER),
    ("Message guard", "Every outgoing buyer and supplier message passes the SIE guardrail model first.", INDIGO),
    ("Full audit trail", "Every agent step, approval and finding change is logged and cannot be edited.", BLUE),
    ("Two-sided evidence", "If the supplier's evidence conflicts with the shopkeeper's, the case is escalated.", RED),
    ("Private by default", "Sign-in required. Phone numbers, city and GSTIN are masked in every response.", INK),
]
cw, ch = Inches(3.85), Inches(2.1)
for i, (t, b, a) in enumerate(items):
    r, c = divmod(i, 3)
    card(s, Inches(0.7) + (cw + Inches(0.2)) * c, Inches(1.9) + (ch + Inches(0.25)) * r, cw, ch, t, b, accent=a,
         body_size=13)

# ---------- 9. Demo & run ----------
s = prs.slides.add_slide(BLANK)
header(s, "Try it", "Run the demo in two minutes", 9)
rect(s, Inches(0.7), Inches(1.9), Inches(6.2), Inches(3.0), NAVY, shape=MSO_SHAPE.ROUNDED_RECTANGLE, radius=0.05)
text(s, Inches(1.0), Inches(2.15), Inches(5.7), Inches(2.6),
     [[("pip install -r requirements.txt", {})], [("copy .env.example .env", {})],
      [("# add SIE_API_KEY (optional, offline fallback works)", {"color": MUTED})],
      [("python run.py serve", {})], [("", {})],
      [("open  http://127.0.0.1:5000", {"color": RGBColor(0x93, 0xC5, 0xFD)})]],
     size=15, color=WHITE, spacing=1.35)
rect(s, Inches(7.2), Inches(1.9), Inches(5.45), Inches(1.4), BLUE_SOFT, line=RGBColor(0xBF, 0xDB, 0xFE),
     shape=MSO_SHAPE.ROUNDED_RECTANGLE, radius=0.08)
text(s, Inches(7.5), Inches(2.05), Inches(5), Inches(1.2),
     [[("Demo sign-in", {"bold": True, "color": BLUE, "size": 13})],
      [("Username  ", {"color": TEXT2}), ("karthick", {"bold": True})],
      [("Password  ", {"color": TEXT2}), ("test", {"bold": True})]], size=16, spacing=1.25)
text(s, Inches(7.2), Inches(3.55), Inches(5.45), Inches(1.6),
     [[("Demo path", {"bold": True, "size": 15})],
      [("1. Overview: 14 findings raised automatically", {})],
      [("2. AI Insights: open INV-1030 wrong product", {})],
      [("3. Assistant: \"Why is INV-1028 flagged?\"", {})],
      [("4. Disputes: voice note → approve replacement", {})]], size=14, color=TEXT2, spacing=1.3)
rect(s, Inches(0.7), Inches(5.3), Inches(11.95), Inches(1.3), GREEN_SOFT, line=RGBColor(0xA7, 0xF3, 0xD0),
     shape=MSO_SHAPE.ROUNDED_RECTANGLE, radius=0.1)
text(s, Inches(1.0), Inches(5.42), Inches(11.4), Inches(1.1),
     [[("24 automated tests pass ", {"bold": True, "color": GREEN}),
       ("(python -m unittest discover -s tests): payment matching, proactive scanning, the 5 hackathon scenarios, "
        "SIE primitives and the guard model, and the assistant's challenge flow.", {})]],
     size=14, color=TEXT2, spacing=1.2, anchor=MSO_ANCHOR.MIDDLE)

# ---------- 10. Close ----------
s = prs.slides.add_slide(BLANK)
rect(s, 0, 0, W, H, NAVY)
rect(s, Inches(8.5), Inches(-2), Inches(7), Inches(7), RGBColor(0x1E, 0x1B, 0x4B), shape=MSO_SHAPE.OVAL)
text(s, Inches(0.9), Inches(2.2), Inches(11), Inches(1.4), "TrustFlow AI", size=54, color=WHITE, bold=True)
text(s, Inches(0.9), Inches(3.45), Inches(10.5), Inches(1.2),
     "Finds the problem before the shopkeeper does, shows the proof, and lets a human decide.",
     size=22, color=LIGHT, spacing=1.2)
text(s, Inches(0.9), Inches(5.2), Inches(10), Inches(0.5), "Thank you", size=18, color=RGBColor(0x93, 0xC5, 0xFD), bold=True)

out = Path(__file__).resolve().parent / "TrustFlow_AI_Pitch.pptx"
prs.save(out)
print(f"Saved {out}")
