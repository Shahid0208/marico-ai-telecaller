"""Builds the two submission decks as .pptx (python-pptx) and .pdf (reportlab) from one slide spec.

    pip install python-pptx reportlab
    python tools/build_slides.py      -> docs/presentation/*.pptx + *.pdf

Fonts: Arial in PowerPoint; Liberation Sans (metric-compatible with Arial) in the PDF.
"""
from __future__ import annotations

import os
from xml.sax.saxutils import escape

from lxml import etree
from pptx import Presentation
from pptx.chart.data import CategoryChartData
from pptx.dml.color import RGBColor
from pptx.enum.chart import XL_CHART_TYPE, XL_LABEL_POSITION
from pptx.enum.shapes import MSO_CONNECTOR, MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.oxml.ns import qn
from pptx.util import Emu, Inches, Pt
from reportlab.lib.colors import HexColor
from reportlab.lib.enums import TA_CENTER, TA_LEFT, TA_RIGHT
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas
from reportlab.platypus import Paragraph

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "docs", "presentation")
W, H = 13.333, 7.5

# ---- palette: deep coconut-palm green, marigold accent (Indian retail), white content slides
DARK, GREEN, ACCENT = "0E3B34", "0B6E4F", "E39B2D"
INK, MUTED, TINT, LINE, WHITE, PALE = "1F2A2E", "56656A", "EAF3EF", "CFDDD7", "FFFFFF", "BFD8CF"
WARN = "A63D2A"

FONT_DIR = "/usr/share/fonts/truetype/liberation"
pdfmetrics.registerFont(TTFont("Arial", f"{FONT_DIR}/LiberationSans-Regular.ttf"))
pdfmetrics.registerFont(TTFont("Arial-Bold", f"{FONT_DIR}/LiberationSans-Bold.ttf"))
pdfmetrics.registerFont(TTFont("Arial-Italic", f"{FONT_DIR}/LiberationSans-Italic.ttf"))
pdfmetrics.registerFont(TTFont("Courier New", f"{FONT_DIR}/LiberationMono-Regular.ttf"))
pdfmetrics.registerFont(TTFont("Courier New-Bold", f"{FONT_DIR}/LiberationMono-Bold.ttf"))
from reportlab.pdfbase.pdfmetrics import registerFontFamily  # noqa: E402

registerFontFamily("Arial", normal="Arial", bold="Arial-Bold", italic="Arial-Italic", boldItalic="Arial-Bold")
registerFontFamily("Courier New", normal="Courier New", bold="Courier New-Bold", italic="Courier New",
                   boldItalic="Courier New-Bold")

WARNINGS: list[str] = []


# ============================================================== spec helpers
def R(x, y, w, h, fill, shape="rect", radius=0.12, line=None, name=""):
    return {"k": "rect", "x": x, "y": y, "w": w, "h": h, "fill": fill, "shape": shape, "radius": radius,
            "line": line, "name": name}


def T(x, y, w, h, paras, size=14, color=INK, bold=False, align="l", valign="t", font="Arial", gap=4, name=""):
    if isinstance(paras, str):
        paras = [paras]
    return {"k": "text", "x": x, "y": y, "w": w, "h": h, "paras": paras, "size": size, "color": color,
            "bold": bold, "align": align, "valign": valign, "font": font, "gap": gap, "name": name}


def A(x1, y1, x2, y2, color=MUTED, width=2.0, arrow=True):
    return {"k": "line", "x1": x1, "y1": y1, "x2": x2, "y2": y2, "color": color, "width": width, "arrow": arrow}


def BAR(x, y, w, h, cats, vals, color=GREEN, title=""):
    return {"k": "bar", "x": x, "y": y, "w": w, "h": h, "cats": cats, "vals": vals, "color": color, "title": title}


def P(*runs, bullet=False, size=None, color=None, bold=None, align=None, after=None, italic=None):
    """Paragraph: runs are str or (text, {bold,color,size,italic})."""
    return {"runs": [r if isinstance(r, tuple) else (r, {}) for r in runs], "bullet": bullet, "size": size,
            "color": color, "bold": bold, "align": align, "after": after, "italic": italic}


def norm_para(p, el):
    if isinstance(p, str):
        p = P(p)
    d = dict(p)
    d["size"] = p["size"] or el["size"]
    d["color"] = p["color"] or el["color"]
    d["bold"] = el["bold"] if p["bold"] is None else p["bold"]
    d["align"] = p["align"] or el["align"]
    d["after"] = el["gap"] if p["after"] is None else p["after"]
    d["italic"] = bool(p["italic"])
    return d


# ============================================================== PPTX renderer
def _rgb(h):
    return RGBColor.from_string(h)


def pptx_render(slides, path, title):
    prs = Presentation()
    prs.slide_width, prs.slide_height = Inches(W), Inches(H)
    prs.core_properties.title = title
    prs.core_properties.author = "Marico AI Telecaller - candidate submission"
    blank = prs.slide_layouts[6]
    for sd in slides:
        s = prs.slides.add_slide(blank)
        s.background.fill.solid()
        s.background.fill.fore_color.rgb = _rgb(sd["bg"])
        for el in sd["els"]:
            k = el["k"]
            if k == "rect":
                shp_type = {"rect": MSO_SHAPE.RECTANGLE, "round": MSO_SHAPE.ROUNDED_RECTANGLE,
                            "oval": MSO_SHAPE.OVAL, "chevron": MSO_SHAPE.CHEVRON}[el["shape"]]
                sh = s.shapes.add_shape(shp_type, Inches(el["x"]), Inches(el["y"]), Inches(el["w"]), Inches(el["h"]))
                if el["shape"] == "round":
                    sh.adjustments[0] = min(0.5, el["radius"] / min(el["w"], el["h"]))
                sh.fill.solid()
                sh.fill.fore_color.rgb = _rgb(el["fill"])
                if el["line"]:
                    sh.line.color.rgb = _rgb(el["line"])
                    sh.line.width = Pt(1)
                else:
                    sh.line.fill.background()
                sh.shadow.inherit = False
                if el["name"]:
                    sh.name = el["name"]
            elif k == "text":
                tb = s.shapes.add_textbox(Inches(el["x"]), Inches(el["y"]), Inches(el["w"]), Inches(el["h"]))
                if el["name"]:
                    tb.name = el["name"]
                tf = tb.text_frame
                tf.word_wrap = True
                tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = 0
                tf.vertical_anchor = {"t": MSO_ANCHOR.TOP, "m": MSO_ANCHOR.MIDDLE, "b": MSO_ANCHOR.BOTTOM}[el["valign"]]
                for i, raw in enumerate(el["paras"]):
                    p = norm_para(raw, el)
                    para = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
                    para.alignment = {"l": PP_ALIGN.LEFT, "c": PP_ALIGN.CENTER, "r": PP_ALIGN.RIGHT}[p["align"]]
                    para.line_spacing = Pt(p["size"] * 1.2)
                    para.space_after = Pt(p["after"])
                    if p["bullet"]:
                        pPr = para._p.get_or_add_pPr()
                        ind = int(Pt(p["size"] * 1.1))
                        pPr.set("marL", str(ind))
                        pPr.set("indent", str(-ind))
                        bu = etree.SubElement(pPr, qn("a:buChar"))
                        bu.set("char", "•")
                    for text, ro in p["runs"]:
                        r = para.add_run()
                        r.text = text
                        f = r.font
                        f.name = el["font"]
                        f.size = Pt(ro.get("size", p["size"]))
                        f.bold = ro.get("bold", p["bold"])
                        f.italic = ro.get("italic", p["italic"])
                        f.color.rgb = _rgb(ro.get("color", p["color"]))
            elif k == "line":
                c = s.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, Inches(el["x1"]), Inches(el["y1"]),
                                           Inches(el["x2"]), Inches(el["y2"]))
                c.line.color.rgb = _rgb(el["color"])
                c.line.width = Pt(el["width"])
                if el["arrow"]:
                    ln = c.line._get_or_add_ln()
                    te = etree.SubElement(ln, qn("a:tailEnd"))
                    te.set("type", "triangle")
                    te.set("w", "med")
                    te.set("len", "med")
            elif k == "bar":
                cd = CategoryChartData()
                cd.categories = list(reversed(el["cats"]))
                cd.add_series("Retailers", list(reversed(el["vals"])))
                gf = s.shapes.add_chart(XL_CHART_TYPE.BAR_CLUSTERED, Inches(el["x"]), Inches(el["y"]),
                                        Inches(el["w"]), Inches(el["h"]), cd)
                ch = gf.chart
                ch.has_legend = False
                ch.has_title = False
                plot = ch.plots[0]
                plot.gap_width = 45
                plot.has_data_labels = True
                dl = plot.data_labels
                dl.position = XL_LABEL_POSITION.OUTSIDE_END
                dl.font.size = Pt(12)
                dl.font.name = "Arial"
                dl.font.color.rgb = _rgb(INK)
                ser = plot.series[0]
                ser.format.fill.solid()
                ser.format.fill.fore_color.rgb = _rgb(el["color"])
                ca = ch.category_axis
                ca.tick_labels.font.size = Pt(12)
                ca.tick_labels.font.name = "Arial"
                ca.tick_labels.font.color.rgb = _rgb(INK)
                ca.format.line.color.rgb = _rgb(LINE)
                va = ch.value_axis
                va.visible = False
                va.has_major_gridlines = False
        if sd.get("notes"):
            s.notes_slide.notes_text_frame.text = sd["notes"]
    prs.save(path)


# ============================================================== PDF renderer
def _y(y, h=0):
    return (H - y - h) * 72


def _markup(p, el):
    out = []
    for text, ro in p["runs"]:
        t = escape(text)
        if el["font"] == "Courier New":
            t = t.replace(" ", "&nbsp;")
        size = ro.get("size", p["size"])
        color = ro.get("color", p["color"])
        b = ro.get("bold", p["bold"])
        it = ro.get("italic", p["italic"])
        if b:
            t = f"<b>{t}</b>"
        if it:
            t = f"<i>{t}</i>"
        out.append(f'<font size="{size}" color="#{color}">{t}</font>')
    return "".join(out)


def pdf_render(slides, path, title, deck):
    c = canvas.Canvas(path, pagesize=(W * 72, H * 72))
    c.setTitle(title)
    for si, sd in enumerate(slides, 1):
        c.setFillColor(HexColor("#" + sd["bg"]))
        c.rect(0, 0, W * 72, H * 72, stroke=0, fill=1)
        for el in sd["els"]:
            k = el["k"]
            if k == "rect":
                c.setFillColor(HexColor("#" + el["fill"]))
                if el["line"]:
                    c.setStrokeColor(HexColor("#" + el["line"]))
                    c.setLineWidth(1)
                stroke = 1 if el["line"] else 0
                x, y, w, h = el["x"] * 72, _y(el["y"], el["h"]), el["w"] * 72, el["h"] * 72
                if el["shape"] == "round":
                    c.roundRect(x, y, w, h, min(el["radius"] * 72, min(w, h) / 2), stroke=stroke, fill=1)
                elif el["shape"] == "oval":
                    c.ellipse(x, y, x + w, y + h, stroke=stroke, fill=1)
                elif el["shape"] == "chevron":
                    d = h / 2 * 0.6  # approximates PowerPoint's default chevron notch
                    pth = c.beginPath()
                    pth.moveTo(x, y + h)
                    pth.lineTo(x + w - d, y + h)
                    pth.lineTo(x + w, y + h / 2)
                    pth.lineTo(x + w - d, y)
                    pth.lineTo(x, y)
                    pth.lineTo(x + d, y + h / 2)
                    pth.close()
                    c.drawPath(pth, stroke=stroke, fill=1)
                else:
                    c.rect(x, y, w, h, stroke=stroke, fill=1)
            elif k == "text":
                paras = []
                total = 0.0
                for raw in el["paras"]:
                    p = norm_para(raw, el)
                    st = ParagraphStyle("s", fontName=el["font"], fontSize=p["size"], leading=p["size"] * 1.2,
                                        textColor=HexColor("#" + p["color"]),
                                        alignment={"l": TA_LEFT, "c": TA_CENTER, "r": TA_RIGHT}[p["align"]])
                    if p["bullet"]:
                        st.leftIndent = p["size"] * 1.1
                        st.bulletIndent = 0
                        st.bulletFontName = el["font"]
                        st.bulletFontSize = p["size"]
                    para = Paragraph(_markup(p, el), st, bulletText="•" if p["bullet"] else None)
                    _, ph = para.wrap(el["w"] * 72, 10000)
                    paras.append((para, ph, p["after"]))
                    total += ph + p["after"]
                total -= paras[-1][2] if paras else 0
                if total > el["h"] * 72 + 1:
                    first = el["paras"][0]
                    label = first if isinstance(first, str) else "".join(r[0] for r in norm_para(first, el)["runs"])
                    WARNINGS.append(f"{deck} slide {si}: text overflows box by {(total - el['h'] * 72) / 72:.2f}in "
                                    f"-> '{label[:50]}'")
                top = _y(el["y"]) / 1  # top edge in points from bottom
                if el["valign"] == "m":
                    top -= (el["h"] * 72 - total) / 2
                elif el["valign"] == "b":
                    top -= el["h"] * 72 - total
                cur = top
                for para, ph, after in paras:
                    para.drawOn(c, el["x"] * 72, cur - ph)
                    cur -= ph + after
            elif k == "line":
                c.setStrokeColor(HexColor("#" + el["color"]))
                c.setLineWidth(el["width"])
                x1, y1, x2, y2 = el["x1"] * 72, _y(el["y1"]), el["x2"] * 72, _y(el["y2"])
                c.line(x1, y1, x2, y2)
                if el["arrow"]:
                    import math
                    ang = math.atan2(y2 - y1, x2 - x1)
                    s_ = 4 + el["width"] * 2
                    c.setFillColor(HexColor("#" + el["color"]))
                    pth = c.beginPath()
                    pth.moveTo(x2, y2)
                    pth.lineTo(x2 - s_ * math.cos(ang - 0.45), y2 - s_ * math.sin(ang - 0.45))
                    pth.lineTo(x2 - s_ * math.cos(ang + 0.45), y2 - s_ * math.sin(ang + 0.45))
                    pth.close()
                    c.drawPath(pth, stroke=0, fill=1)
            elif k == "bar":
                n = len(el["cats"])
                label_w = 1.35
                plot_w = el["w"] - label_w - 0.5
                row = el["h"] / n
                vmax = max(el["vals"])
                for i, (cat, v) in enumerate(zip(el["cats"], el["vals"])):
                    yy = el["y"] + i * row
                    bh = row * 0.69
                    c.setFillColor(HexColor("#" + INK))
                    c.setFont("Arial", 12)
                    c.drawRightString((el["x"] + label_w - 0.1) * 72, _y(yy + row / 2) - 4, cat)
                    c.setFillColor(HexColor("#" + el["color"]))
                    bw = plot_w * v / vmax
                    c.rect((el["x"] + label_w) * 72, _y(yy + (row - bh) / 2, bh), bw * 72, bh * 72, stroke=0, fill=1)
                    c.setFillColor(HexColor("#" + INK))
                    c.drawString((el["x"] + label_w + bw + 0.08) * 72, _y(yy + row / 2) - 4, str(v))
        c.showPage()
    c.save()


# ============================================================== shared slide parts
def content_slide(title, subtitle, els, notes, page, deck_name):
    base = [
        T(0.6, 0.42, 12.1, 0.62, title, size=34, bold=True, color=DARK, name="Title"),
        T(0.6, 1.08, 12.1, 0.4, subtitle, size=17, color=MUTED, name="Subtitle"),
        T(0.6, 7.0, 9.0, 0.3, deck_name, size=10, color=MUTED, name="Footer"),
        T(11.73, 7.0, 1.0, 0.3, str(page), size=10, color=MUTED, align="r", name="Page number"),
    ]
    return {"bg": WHITE, "els": base + els, "notes": notes}


def num_circle(x, y, n, d=0.46, fill=GREEN, color=WHITE, size=15):
    return [R(x, y, d, d, fill, shape="oval"), T(x, y, d, d, str(n), size=size, bold=True, color=color, align="c",
                                                  valign="m")]


# ============================================================== DECK 1: solution presentation (5 slides)
def deck_solution():
    name = "Marico AI Telecaller  |  Solution presentation"
    slides = []

    # ---- 1. title / what we built
    els = [
        T(0.8, 0.75, 11.5, 0.35, "MARICO AI SALES TRANSFORMATION TASKFORCE  |  BUILD CHALLENGE", size=14, bold=True,
          color=ACCENT),
        T(0.8, 1.3, 11.5, 0.9, "AI Telecaller for General Trade", size=48, bold=True, color=WHITE),
        T(0.8, 2.35, 10.6, 1.0, "An AI sales representative that calls each due retailer in their language, "
          "recommends what their shelf actually needs, and books only orders the distributor can ship.",
          size=20, color=PALE),
    ]
    stats = [("19 / 19", "Call_Scenarios passed as automated tests"),
             ("31", "tests, incl. scripted attacks on the guardrails"),
             ("10", "retailer languages greeted; Hinglish ordering"),
             ("0", "tools that let the model grant a discount")]
    cw, gap, x0, y0 = 2.75, 0.3, 0.8, 4.05
    for i, (big, lab) in enumerate(stats):
        x = x0 + i * (cw + gap)
        els += [R(x, y0, cw, 1.9, "155247", shape="round", radius=0.14, name=f"Stat card {i + 1}"),
                T(x + 0.25, y0 + 0.22, cw - 0.5, 0.8, big, size=40, bold=True, color=ACCENT),
                T(x + 0.25, y0 + 1.05, cw - 0.5, 0.7, lab, size=14, color=WHITE)]
    els.append(T(0.8, 6.45, 11.8, 0.4, "Working prototype: voice web demo  ·  CLI  ·  daily call planner  ·  "
                 "OMS-ready order output  ·  source on GitHub", size=14, color=PALE))
    slides.append({"bg": DARK, "els": els, "notes": (
        "The problem: human telecallers reach a limited number of retailers, conversations are transactional, and "
        "cross-sell is missed. We built a working agent, not a concept: it verifies the retailer, opens with their own "
        "replenishment needs, takes the order in Hinglish or English, validates every line against the mapped "
        "distributor's stock, offers one relevant cross-sell, reads back and books only after an explicit yes. "
        "All 19 scenarios in the workbook pass as automated tests.")})

    # ---- 2. architecture
    els = []
    flow = [("Retailer", "on the phone, in their language"),
            ("Voice gateway", "speech-to-text with confidence, text-to-speech"),
            ("Conversation engine", "Claude Opus 5.5 tool use; offline Hinglish engine as fallback"),
            ("Tool & guardrail layer", "CallSession + OrderState: the only way to act"),
            ("Marico systems", "DMS stock & prices, OMS orders, CRM tickets")]
    bw, bh, gx, x0, y0 = 2.2, 1.75, 0.27, 0.6, 1.72
    for i, (t, d) in enumerate(flow):
        x = x0 + i * (bw + gx)
        fill, tc, dc = (GREEN, WHITE, "DDEFE8") if i in (2, 3) else (TINT, DARK, MUTED)
        els += [R(x, y0, bw, bh, fill, shape="round", radius=0.12, name=f"Flow {t}"),
                T(x + 0.16, y0 + 0.14, bw - 0.32, 0.55, t, size=15, bold=True, color=tc, valign="b"),
                T(x + 0.16, y0 + 0.8, bw - 0.32, 0.85, d, size=13, color=dc)]
        if i < len(flow) - 1:
            els.append(A(x + bw + 0.03, y0 + bh / 2, x + bw + gx - 0.03, y0 + bh / 2, color=MUTED, width=2))
    cards = [
        ("Explainable business logic",
         ["When to call: 80% of the order cycle elapsed, inside the preferred window, never if do-not-call",
          "What: due SKUs in stock, ranked by due-ness × value",
          "How much: blend of last order and cycle need, capped by trend and stock",
          "One cross-sell after the retailer's own items"]),
        ("Guardrails enforced in code",
         ["No quantity above distributor stock; no out-of-stock SKU",
          "No history before identity is verified",
          "Confirm only after a full read-back and the retailer's next 'yes'",
          "Unclear speech cannot change the order; no discount tool"]),
        ("Every call produces records",
         ["OMS order JSON: retailer, distributor, SKU, qty, value, status",
          "Callbacks, escalations, complaints, do-not-call",
          "Insights: lost demand, stock shortfall, competitor promos",
          "Transcript + event log for audit"]),
    ]
    cw, y1 = 3.9, 3.75
    for i, (h, items) in enumerate(cards):
        x = 0.6 + i * (cw + 0.2)
        els += [R(x, y1, cw, 2.95, WHITE, shape="round", radius=0.12, line=LINE, name=f"Card {h}"),
                T(x + 0.22, y1 + 0.18, cw - 0.44, 0.4, h, size=15, bold=True, color=GREEN),
                T(x + 0.22, y1 + 0.62, cw - 0.44, 2.25, [P(t, bullet=True) for t in items], size=13, gap=5)]
    slides.append(content_slide("Solution architecture",
                                "Claude runs the conversation; deterministic code owns every commercial commitment",
                                els, (
        "Language is the hard, open-ended part, so Claude handles it. Commitments are not left to a model: it can only "
        "act through tools backed by CallSession and OrderState, which check SKU, stock, quantity, identity and the "
        "read-back-before-confirm rule. The same tools power an offline rule-based engine, which keeps the demo "
        "reliable and is the reference the LLM is tested against."), 2, name))

    # ---- 3. technology stack (table)
    rows = [
        ("Layer", "Prototype (built and running)", "Production"),
        ("Voice & telephony", "Browser mic and speaker; hands-free mode", "CPaaS SIP trunks, media streams, multi-vendor"),
        ("Speech-to-text", "Web Speech API (hi-IN, en-IN, ta-IN …) + confidence", "Streaming Indic ASR with SKU vocabulary"),
        ("Text-to-speech", "Web Speech voices per language", "Neural Indic TTS; cached fixed phrases"),
        ("Language model", "Claude Opus 5.5, tool use, prompt caching", "Fast model for live turns, Opus for QA"),
        ("Conversation logic", "Tool contract + offline Hinglish engine", "Same contract; offline engine as fallback"),
        ("Recommendations", "Explainable rules (Python)", "Rules baseline vs forecasting, A/B tested"),
        ("Data & services", "Excel behind one data module; stdlib HTTP", "DMS/OMS/CRM APIs, Redis, Kafka, K8s"),
    ]
    cols = [(0.6, 2.75), (3.35, 4.85), (8.2, 4.53)]
    y, rh = 1.75, 0.6
    els = []
    for ri, row in enumerate(rows):
        fill = DARK if ri == 0 else (TINT if ri % 2 else WHITE)
        els.append(R(0.6, y, 12.13, rh if ri else 0.52, fill, name=f"Row {ri}"))
        for ci, (cx, cwid) in enumerate(cols):
            color = WHITE if ri == 0 else (DARK if ci == 0 else INK)
            els.append(T(cx + 0.16, y, cwid - 0.3, rh if ri else 0.52, row[ci], size=14,
                         bold=(ri == 0 or ci == 0), color=color, valign="m"))
        y += rh if ri else 0.52
    els.append(T(0.6, y + 0.18, 12.1, 0.35, "Python 3 · openpyxl · Anthropic SDK · HTML/JS voice UI · unittest. "
                 "No other runtime dependencies.", size=13, color=MUTED))
    slides.append(content_slide("Technology stack",
                                "Runs today on light tooling; every layer has a production swap behind the same contract",
                                els, (
        "Everything in the middle column is built and runs. The prototype needs only openpyxl, plus the Anthropic "
        "SDK for LLM mode. The browser provides speech recognition and synthesis, so no telephony account is needed "
        "to demo. For production, the speech, telephony and data layers are swapped out; the tool contract and "
        "guardrails stay identical. Model choice is gated by the scenario suite."), 3, name))

    # ---- 4. key integrations
    integ = [
        ("DMS: distributor inventory", "Stock check per line; reserve on confirm; fair-share if short"),
        ("Retailer master & SFA", "Identity, language, call window, purchase history, do-not-call flag"),
        ("OMS", "Confirmed order pushed as JSON with an idempotent order_id"),
        ("CRM & sales-rep queue", "Callbacks, escalations and complaints with priority and owner"),
        ("Telephony & compliance", "CPaaS calling, DND/NCPR scrub, recording and AI disclosure"),
        ("Analytics lake", "Lost demand, stock shortfalls, competitor promotions, call KPIs"),
    ]
    els = []
    y = 1.78
    for i, (h, d) in enumerate(integ):
        els += num_circle(0.6, y + 0.04, i + 1)
        els += [T(1.25, y, 6.0, 0.36, h, size=16, bold=True, color=DARK),
                T(1.25, y + 0.37, 6.0, 0.42, d, size=14, color=INK)]
        y += 0.84
    code = ('{ "order_id": "ORD-97EBF18610",\n'
            '  "retailer_id": "R023",\n'
            '  "distributor_id": "D003",\n'
            '  "channel": "AI_TELECALL",\n'
            '  "lines": [\n'
            '    { "sku_id": "P002", "qty": 12,\n'
            '      "unit_price": 84, "value": 1008 },\n'
            '    { "sku_id": "P006", "qty": 10,\n'
            '      "unit_price": 168, "value": 1680 } ],\n'
            '  "order_value": 2688,\n'
            '  "price_basis": "Distributor_Billing_Price",\n'
            '  "stock_snapshot_date": "2026-11-20",\n'
            '  "confirmation_status":\n'
            '      "CONFIRMED_BY_RETAILER" }')
    els += [R(7.65, 1.78, 5.08, 4.77, DARK, shape="round", radius=0.14, name="OMS payload card"),
            T(7.95, 1.98, 4.5, 0.35, "OMS payload produced by every confirmed call", size=14, bold=True, color=ACCENT),
            T(7.95, 2.45, 4.6, 4.2, [P(l) for l in code.split("\n")], size=12, color="E6F2EE",
              font="Courier New", gap=0)]
    slides.append(content_slide("Key integrations",
                                "Six interfaces plug the agent into Marico's existing sales stack",
                                els, (
        "In the prototype all six sit behind one data module and output files; in production each becomes an API. "
        "The most important is live distributor stock with reservation. In the synthetic data, due demand already "
        "exceeds stock on 92 distributor-SKU lines, so first-come-first-served calling would starve later retailers."),
        4, name))

    # ---- 5. a call end to end + exceptions
    steps = [("Verify", "Confirms the store before revealing any history"),
             ("Pitch", "'Pichhli baar 500 ml ke 12 liye the' – due items only"),
             ("Capture", "Packs, colloquial quantities, changes; stock-checked"),
             ("Cross-sell", "One relevant suggestion; 'no' accepted at once"),
             ("Read back", "Every line and the total, in the retailer's language"),
             ("Book", "Order JSON only after an explicit yes")]
    els = []
    sw, x0, y0 = 2.0, 0.6, 1.75
    for i, (h, d) in enumerate(steps):
        x = x0 + i * (sw + 0.026)
        els += [R(x, y0, sw + 0.12, 0.62, GREEN if i % 2 == 0 else DARK, shape="chevron", name=f"Step {h}"),
                T(x + 0.32, y0, sw - 0.4, 0.62, f"{i + 1}  {h}", size=15, bold=True, color=WHITE, valign="m"),
                T(x + 0.1, y0 + 0.8, sw - 0.15, 0.95, d, size=13, color=INK)]
    els += [R(0.6, 3.75, 5.6, 2.93, TINT, shape="round", radius=0.14, name="Dialogue card"),
            T(0.85, 3.92, 5.2, 0.35, "From the generated transcripts (offline engine)", size=14, bold=True, color=GREEN),
            T(0.85, 4.36, 5.2, 2.25, [
                P(("Retailer: ", {"bold": True}), "500 ml ke 15 aur 200 ml ke 10 de dijiye."),
                P(("Agent: ", {"bold": True, "color": GREEN}), "200 ml ke 10 pieces note kar liya. 500 ml ke abhi sirf "
                  "11 pieces available hain. Kya 11 bhej doon?"),
                P(("Retailer: ", {"bold": True}), "Saffola Gold bhi, 10 litre bhej dena."),
                P(("Agent: ", {"bold": True, "color": GREEN}), "Saffola Gold 1 litre ke 10 packs note kar liya …"),
                P(("Retailer: ", {"bold": True}), "200 ml 12 kar do."),
                P(("Agent: ", {"bold": True, "color": GREEN}), "Updated order: … Total Rs 4,624. Ab confirm kar doon?"),
            ], size=13, gap=6)]
    exc = [("Busy", "callback at stated time"), ("Out of stock", "same-pack alternative"),
           ("2 boxes", "asks for pieces, never guesses"), ("Discount", "no promise; rep offered"),
           ("Complaint", "ticket + escalation"), ("Wrong person", "no data disclosed"),
           ("Unclear speech", "repeats back first"), ("Don't call", "do-not-call flagged")]
    els.append(T(6.5, 3.75, 6.2, 0.35, "Exceptions handled (all covered by tests)", size=15, bold=True, color=DARK))
    for i, (h, d) in enumerate(exc):
        cx, cy = 6.5 + (i % 2) * 3.13, 4.22 + (i // 2) * 0.64
        els += [R(cx, cy, 3.0, 0.54, WHITE, shape="round", radius=0.1, line=LINE, name=f"Exception {h}"),
                T(cx + 0.15, cy, 2.8, 0.54, [P((h + ": ", {"bold": True, "color": WARN}), d)], size=13, valign="m")]
    slides.append(content_slide("One call, end to end",
                                "Personalised, validated and logged at every step; proven on all 19 scenarios",
                                els, (
        "Walk the six steps, then point to the real transcript: the agent kept the valid 200 ml line, refused to "
        "over-sell the 500 ml beyond the 11 in stock, and read 10 litres of Saffola Gold as ten 1-litre packs per the "
        "data rules. Every exception in the challenge's surprise list is handled and covered by an automated test. "
        "Live demo: python server.py, then pick any retailer from the call plan."), 5, name))
    return slides


# ============================================================== DECK 2: scalability (3 slides)
def deck_scale():
    name = "Marico AI Telecaller  |  Scalability approach"
    slides = []

    # ---- 1. phased roadmap
    phases = [
        ("Pilot", "~5k", "outlets", ["1 distributor, 1 city", "Hindi / Hinglish", "Humans review every escalation"],
         ["Order accuracy ≥ 99% (audited)", "Conversion ≥ human baseline", "Complaints ≤ baseline"]),
        ("Regional", "50k", "outlets", ["2–3 states, ~20 distributors", "3–4 languages", "Fast model on live turns"],
         ["p95 turn latency < 1.5 s", "Escalations < 10% of calls", "Cost per order below target"]),
        ("National", "5 lakh", "outlets / day", ["All states, 10+ languages", "Multi-vendor telephony & ASR",
                                                  "24×7 monitoring & on-call"],
         ["Redundancy drills passed", "Distributor stock SLA met", "Retailer CSAT ≥ target"]),
    ]
    els = []
    cw, x0, y0 = 3.85, 0.6, 1.75
    for i, (ph, big, unit, scope, gate) in enumerate(phases):
        x = x0 + i * (cw + 0.29)
        els += [R(x, y0, cw, 4.25, TINT if i < 2 else DARK, shape="round", radius=0.14, name=f"Phase {ph}"),
                T(x + 0.3, y0 + 0.25, cw - 0.6, 0.35, f"PHASE {i}  ·  {ph.upper()}", size=14, bold=True,
                  color=GREEN if i < 2 else ACCENT),
                T(x + 0.3, y0 + 0.65, cw - 0.6, 0.75, [P(big, size=40, bold=True), P(" " + unit, size=16)],
                  color=DARK if i < 2 else WHITE),
                T(x + 0.3, y0 + 1.5, cw - 0.6, 1.2, [P(s, bullet=True) for s in scope], size=14,
                  color=INK if i < 2 else WHITE, gap=4),
                T(x + 0.3, y0 + 2.75, cw - 0.6, 0.3, "Exit gate", size=13, bold=True,
                  color=GREEN if i < 2 else ACCENT),
                T(x + 0.3, y0 + 3.08, cw - 0.6, 1.1, [P(g, bullet=True) for g in gate], size=13,
                  color=INK if i < 2 else PALE, gap=3)]
        if i < 2:
            els.append(A(x + cw + 0.04, y0 + 2.1, x + cw + 0.25, y0 + 2.1, color=GREEN, width=2.5))
    # fix big-number line to be on one line: number + unit as runs
    for e in els:
        if e["k"] == "text" and len(e["paras"]) == 2 and isinstance(e["paras"][0], dict) and e["paras"][0]["size"] == 40:
            big, unit = e["paras"][0]["runs"][0][0], e["paras"][1]["runs"][0][0]
            e["paras"] = [P((big, {"size": 40, "bold": True}), (unit, {"size": 16}))]
    els += [R(0.6, 6.2, 12.13, 0.62, DARK, shape="round", radius=0.12, name="Constant band"),
            T(0.85, 6.2, 11.7, 0.62, [P(("Constant across phases: ", {"bold": True, "color": ACCENT}),
                                        "the same tool contract, guardrails and scenario regression suite gate "
                                        "every release.")], size=14, color=WHITE, valign="m")]
    slides.append(content_slide("Pilot to 5 lakh retailers in three gates",
                                "Each phase widens scope only after measured exit criteria are met",
                                els, (
        "Start narrow where Hindi/Hinglish coverage is strongest, prove accuracy and conversion against human "
        "telecalling in an A/B test, then widen. The gates are about accuracy and trust first, cost second. The "
        "product that scales is the same one demoed today: same tools, same guardrails, same tests."), 1, name))

    # ---- 2. platform at scale
    stats = [("5 lakh", "connected calls per day"),
             ("~4,200", "peak concurrent calls (40% of retailers prefer 17:00–19:00)"),
             ("< 1.5 s", "voice turn budget: ASR 0.3 + LLM 0.7 + TTS 0.2 s"),
             ("~Rs 5", "per connected call vs Rs 15–20 for a human (assumption)")]
    els = []
    for i, (big, lab) in enumerate(stats):
        x, y = 0.6 + (i % 2) * 2.95, 1.75 + (i // 2) * 2.05
        els += [R(x, y, 2.8, 1.9, TINT, shape="round", radius=0.14, name=f"Stat {big}"),
                T(x + 0.22, y + 0.18, 2.4, 0.7, big, size=34, bold=True, color=GREEN),
                T(x + 0.22, y + 0.92, 2.4, 0.9, lab, size=13, color=INK)]
    comps = [("Nightly planner", "Due ratio, recommendations, priority per outlet; DND scrub"),
             ("Dialler & pacing", "Peak levelling, 3 attempts/day, callbacks at stated time"),
             ("Stateless call workers", "Autoscaled on active calls; session state in Redis"),
             ("Tool & guardrail service", "Stock reservation and fair-share allocation; validation"),
             ("Event bus → OMS · CRM · lake", "Orders, tickets and insights flow asynchronously"),
             ("QA loop", "Every call transcribed and scored; failures become regression tests")]
    els.append(T(6.75, 1.75, 6.0, 0.35, "How the platform scales", size=16, bold=True, color=DARK))
    y = 2.2
    for i, (h, d) in enumerate(comps):
        els += num_circle(6.75, y + 0.02, i + 1, d=0.42, size=14)
        els += [T(7.35, y, 5.4, 0.32, h, size=15, bold=True, color=DARK),
                T(7.35, y + 0.33, 5.4, 0.4, d, size=13, color=INK)]
        y += 0.77
    els.append(T(0.6, 5.95, 5.6, 0.8, "Load model: 2.5 min average call, 10:00–19:00 calling, window mix from "
                 "Retailer_Preferences. Costs are planning assumptions to validate in the pilot.", size=12,
                 color=MUTED))
    slides.append(content_slide("A platform sized for 4,200 concurrent calls",
                                "Batch planning at night, stateless real-time calling by day, asynchronous systems behind",
                                els, (
        "5 lakh calls at 2.5 minutes is about 12.5 lakh talk-minutes a day. 40% of retailers prefer 17:00 to 19:00, "
        "so peak concurrency is about 4,200 calls; design for 5,000 channels and shift low-priority calls off-peak. "
        "Per-call cost is dominated by telephony and speech, not the LLM, if a fast model handles live turns. All "
        "cost figures are assumptions to be replaced with pilot measurements."), 2, name))

    # ---- 3. languages & geographies
    langs = [("Hindi", 30), ("Tamil", 15), ("Gujarati", 10), ("Marathi", 10), ("Telugu", 10), ("Kannada", 5),
             ("Malayalam", 5), ("Bengali", 5), ("Odia", 5), ("Assamese", 5)]
    els = [T(0.6, 1.75, 5.2, 0.35, "Retailers by preferred language (synthetic data, n = 100)", size=14, bold=True,
             color=DARK),
           BAR(0.6, 2.2, 5.2, 4.55, [l for l, _ in langs], [v for _, v in langs], color=GREEN)]
    kits = [("Per-language launch kit",
             ["ASR vocabulary: SKU names, local numerals, peti / khokha / dabba",
              "Native-speaker review of prompts and read-back phrasing",
              "Scenario suite run in that language before go-live",
              "TTS voice choice; cached greetings and read-backs"]),
            ("Per-geography launch kit",
             ["Distributor DMS onboarding with a stock-freshness SLA",
              "Case-pack conversions added to master data",
              "Local calling windows, festivals and holidays",
              "Regional schemes visible to the agent, read-only"])]
    y = 1.75
    for h, items in kits:
        els += [R(6.3, y, 6.43, 2.35, TINT, shape="round", radius=0.14, name=h),
                T(6.55, y + 0.17, 6.0, 0.35, h, size=16, bold=True, color=GREEN),
                T(6.55, y + 0.6, 6.0, 1.7, [P(t, bullet=True) for t in items], size=14, gap=4)]
        y += 2.5
    els.append(T(6.3, 6.75, 6.43, 0.25, "Rollout follows retailer density: Hindi belt first, then south and west.", size=12, color=MUTED))
    slides.append(content_slide("Scaling across languages and geographies",
                                "Language is a launch kit, not a rebuild: the logic, tools and tests stay the same",
                                els, (
        "The prototype already greets in all ten languages in the data and runs full calls in Hindi or Hinglish and "
        "English offline; Claude mode can converse in each language. What changes per language is speech "
        "recognition vocabulary, phrasing review and a translated run of the scenario suite. What changes per "
        "geography is distributor onboarding and master data such as case packs, which the current master lacks, "
        "so the agent asks rather than guesses."), 3, name))
    return slides


def build():
    os.makedirs(OUT, exist_ok=True)
    for slides, base, title, tag in ((deck_solution(), "Solution_Presentation", "AI Telecaller - Solution Presentation",
                                      "solution"),
                                     (deck_scale(), "Scalability_Approach", "AI Telecaller - Scalability Approach",
                                      "scale")):
        pptx_render(slides, os.path.join(OUT, base + ".pptx"), title)
        pdf_render(slides, os.path.join(OUT, base + ".pdf"), title, tag)
        print("wrote", base, len(slides), "slides")
    for w in WARNINGS:
        print("WARNING", w)


if __name__ == "__main__":
    build()
