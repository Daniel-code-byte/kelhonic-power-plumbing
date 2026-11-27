"""
Branded PDF documents (ReportLab — pure Python, no system libraries).

Every document carries: company name and logo/mark, document reference,
issue date, client details, financial details, an authorised signature
block and terms. Registration numbers, tax PINs and bank details are only
printed if an administrator has entered them — never invented.
"""
from io import BytesIO
from pathlib import Path

from django.conf import settings
from django.utils import timezone
from reportlab.lib import colors
from reportlab.lib.enums import TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Image, KeepTogether, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from apps.core.models import WebsiteSetting
from apps.core.money import format_money

NAVY = colors.HexColor("#102B50")
COPPER = colors.HexColor("#E7A94B")
LINE = colors.HexColor("#DDE3EA")
MUTED = colors.HexColor("#586577")
LIGHT = colors.HexColor("#F5F7FA")

_styles = getSampleStyleSheet()
S = {
    "body": ParagraphStyle("body", parent=_styles["Normal"], fontName="Helvetica", fontSize=9, leading=12, textColor=colors.HexColor("#17263C")),
    "small": ParagraphStyle("small", parent=_styles["Normal"], fontName="Helvetica", fontSize=8, leading=10, textColor=MUTED),
    "h1": ParagraphStyle("h1", fontName="Helvetica-Bold", fontSize=18, leading=22, textColor=NAVY),
    "h2": ParagraphStyle("h2", fontName="Helvetica-Bold", fontSize=10.5, leading=14, textColor=NAVY, spaceBefore=8, spaceAfter=4),
    "right": ParagraphStyle("right", fontName="Helvetica", fontSize=9, leading=12, alignment=TA_RIGHT),
    "cell": ParagraphStyle("cell", fontName="Helvetica", fontSize=8.5, leading=11),
    "cellb": ParagraphStyle("cellb", fontName="Helvetica-Bold", fontSize=8.5, leading=11, textColor=colors.white),
}


def _p(text, style="body"):
    from django.utils.html import escape

    return Paragraph(escape(str(text or "")).replace("\n", "<br/>"), S[style])


def _logo(site):
    path = None
    if site.logo:
        try:
            path = site.logo.path
        except (ValueError, NotImplementedError):
            path = None
    if path and Path(path).exists():
        img = Image(path)
        ratio = img.imageWidth / float(img.imageHeight or 1)
        img.drawHeight, img.drawWidth = 16 * mm, 16 * mm * ratio
        return img
    default = Path(settings.BASE_DIR) / "static" / "images" / "logo.png"
    if default.exists():
        img = Image(str(default))
        img.drawHeight, img.drawWidth = 15 * mm, 15 * mm * img.imageWidth / float(img.imageHeight or 1)
        img.hAlign = "LEFT"
        return img
    # Fallback: typographic mark
    t = Table([[_p("K", "h1")]], colWidths=[14 * mm], rowHeights=[14 * mm])
    t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), COPPER), ("ALIGN", (0, 0), (-1, -1), "CENTER"),
                           ("VALIGN", (0, 0), (-1, -1), "MIDDLE")]))
    return t


def _header_footer(site, doc_label):
    def draw(canvas, doc):
        canvas.saveState()
        canvas.setFillColor(NAVY)
        canvas.rect(0, A4[1] - 6 * mm, A4[0], 6 * mm, stroke=0, fill=1)
        canvas.setFillColor(COPPER)
        canvas.rect(0, A4[1] - 7.2 * mm, A4[0] / 2, 1.2 * mm, stroke=0, fill=1)
        canvas.setFont("Helvetica", 7.5)
        canvas.setFillColor(MUTED)
        contact = " · ".join(x for x in [site.primary_phone, site.primary_email] if x)
        canvas.drawString(18 * mm, 13 * mm, f"{site.company_name} — a subsidiary of {site.parent_company}")
        canvas.drawString(18 * mm, 9.5 * mm, contact)
        canvas.drawRightString(A4[0] - 18 * mm, 9.5 * mm, f"{doc_label} · page {doc.page}")
        canvas.restoreState()

    return draw


def _build(story, doc_label):
    site = WebsiteSetting.load()
    buf = BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm, topMargin=16 * mm,
                            bottomMargin=18 * mm, title=doc_label, author=site.company_name)
    cb = _header_footer(site, doc_label)
    doc.build(story, onFirstPage=cb, onLaterPages=cb)
    return buf.getvalue()


def _company_block(site, title, ref_rows):
    left = [_logo(site), Spacer(1, 3), _p(site.company_name, "h2"),
            _p(f"A subsidiary of {site.parent_company}", "small")]
    for line in [site.primary_phone, site.secondary_phone, site.primary_email, site.support_email]:
        if line:
            left.append(_p(line, "small"))
    if site.registration_number:
        left.append(_p(f"Registration no. {site.registration_number}", "small"))
    right = [_p(title, "h1"), Spacer(1, 4)]
    meta = Table([[_p(k, "small"), _p(v, "right")] for k, v in ref_rows], colWidths=[32 * mm, 48 * mm])
    meta.setStyle(TableStyle([("LINEBELOW", (0, 0), (-1, -1), 0.4, LINE), ("BOTTOMPADDING", (0, 0), (-1, -1), 3)]))
    right.append(meta)
    t = Table([[left, right]], colWidths=[94 * mm, 80 * mm])
    t.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP")]))
    return t


def _client_block(label, client, extra=None):
    lines = [client.name]
    if client.organisation:
        lines.append(client.organisation)
    for v in [client.physical_address, ", ".join(x for x in [client.city, client.county_state, client.country.name] if x),
              client.phone, client.email]:
        if v:
            lines.append(v)
    if getattr(client, "kra_pin", ""):
        lines.append(f"KRA PIN: {client.kra_pin}")
    if client.registration_details:
        lines.append(client.registration_details)
    block = [_p(label, "h2"), _p("\n".join(lines))]
    if extra:
        block += [Spacer(1, 4)] + [_p(f"{k}: {v}", "small") for k, v in extra]
    return block


def _items_table(items, currency):
    data = [[_p("#", "cellb"), _p("Description", "cellb"), _p("Qty", "cellb"), _p("Unit", "cellb"),
             _p("Unit price", "cellb"), _p("Amount", "cellb")]]
    for i, it in enumerate(items, 1):
        data.append([_p(i, "cell"), _p(it.description, "cell"), _p(f"{it.quantity:,.2f}", "cell"), _p(it.unit, "cell"),
                     _p(format_money(it.unit_price, currency), "cell"), _p(format_money(it.line_total, currency), "cell")])
    t = Table(data, colWidths=[8 * mm, 72 * mm, 16 * mm, 16 * mm, 31 * mm, 31 * mm], repeatRows=1)
    t.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), NAVY), ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, LIGHT]), ("LINEBELOW", (0, 0), (-1, -1), 0.4, LINE),
        ("ALIGN", (2, 1), (-1, -1), "RIGHT"), ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]))
    return t


def _totals(rows, currency):
    data = []
    for label, value, bold in rows:
        st = "h2" if bold else "body"
        data.append([_p(label, st), Paragraph(format_money(value, currency), S["right"] if not bold else
                                             ParagraphStyle("rb", parent=S["right"], fontName="Helvetica-Bold", fontSize=11))])
    t = Table(data, colWidths=[45 * mm, 45 * mm], hAlign="RIGHT")
    t.setStyle(TableStyle([("LINEABOVE", (0, -1), (-1, -1), 1, NAVY), ("BOTTOMPADDING", (0, 0), (-1, -1), 3)]))
    return t


def _signature(prepared=None, approved=None, client_column=True):
    def cell(label, person):
        name = (person.get_full_name() or person.username) if person else ""
        return [Spacer(1, 18), _p("_" * 38, "small"), _p(label, "small"), _p(name, "body")]

    cells = [cell("Prepared by", prepared), cell("Authorised signature", approved)]
    if client_column:
        cells.append(cell("Client acceptance", None))
    t = Table([cells], colWidths=[58 * mm] * len(cells))
    return KeepTogether([Spacer(1, 10), _p("Authorisation", "h2"), t])


def _terms(title, text):
    if not text:
        return []
    return [_p(title, "h2"), _p(text, "small")]


# ---------------------------------------------------------------------------------- documents
def quotation_pdf(q):
    site = WebsiteSetting.load()
    story = [
        _company_block(site, "QUOTATION", [
            ("Quotation no.", q.number), ("Issue date", q.issue_date.strftime("%d %b %Y")),
            ("Valid until", q.expiry_date.strftime("%d %b %Y")), ("Currency", q.currency.code),
            ("Revision", str(q.revision)), ("Status", q.get_status_display()),
        ]),
        Spacer(1, 10),
        Table([[_client_block("Prepared for", q.client),
                [_p("Project", "h2"), _p(q.project_title), _p(q.project_location, "small"),
                 _p(f"Service: {q.service_category.name}", "small")]]], colWidths=[87 * mm, 87 * mm],
              style=[("VALIGN", (0, 0), (-1, -1), "TOP")]),
    ]
    if q.service_description:
        story += [_p("Scope of work", "h2"), _p(q.service_description)]
    story += [Spacer(1, 8), _items_table(q.items.all(), q.currency), Spacer(1, 6)]
    rows = [("Subtotal", q.subtotal, False)]
    if q.discount:
        rows.append(("Discount", -q.discount, False))
    rows += [(f"{q.country.tax_label} ({q.tax_rate}%)", q.tax_amount, False), ("Total", q.grand_total, True)]
    story.append(_totals(rows, q.currency))
    story += _terms("Payment terms", q.payment_terms) + _terms("Terms and conditions", q.terms_and_conditions)
    signed = _client_signature_block(q)
    story.append(signed if signed else _signature(q.prepared_by, q.approved_by))
    return _build(story, f"Quotation {q.number}")


def _client_signature_block(q):
    """Electronic acceptance details when the client signed this revision online."""
    from apps.quotations import esign
    sig = esign.current_signature(q)
    if not sig:
        return None
    rows = []
    if sig.signature_png:
        from reportlab.lib.utils import ImageReader
        img_data = BytesIO(bytes(sig.signature_png))
        iw, ih = ImageReader(img_data).getSize()
        img_data.seek(0)
        width = 60 * mm
        rows.append([Image(img_data, width=width, height=width * ih / max(iw, 1)), ""])
    who = sig.signer_name + (f", {sig.signer_title}" if sig.signer_title else "")
    lines = [f"<b>Accepted and signed electronically by {_esc(who)}</b>",
             f"Date and time: {timezone.localtime(sig.signed_at):%d %b %Y %H:%M:%S %Z}",
             f"Method: {sig.get_method_display()}" + (f" · IP address {sig.ip_address}" if sig.ip_address else ""),
             f"Quotation revision {sig.revision} · SHA-256 fingerprint:",
             f"<font size=7>{sig.document_hash}</font>"]
    if not esign.is_intact(sig):
        lines.append("<b>Warning: this quotation has changed since it was signed.</b>")
    rows.append([_p_raw("<br/>".join(lines), "small"), ""])
    prepared = _signature(q.prepared_by, q.approved_by, client_column=False)
    t = Table(rows, colWidths=[110 * mm, 64 * mm])
    t.setStyle(TableStyle([("BOX", (0, 0), (-1, -1), 0.6, colors.HexColor("#2E7D4F")),
                           ("LEFTPADDING", (0, 0), (-1, -1), 8), ("TOPPADDING", (0, 0), (-1, -1), 6)]))
    return KeepTogether([Spacer(1, 10), _p("Client acceptance", "h2"), t, prepared])


def _esc(text):
    from django.utils.html import escape
    return escape(str(text or ""))


def _p_raw(markup, style="body"):
    """Paragraph from markup we built ourselves (values inside must already be escaped)."""
    return Paragraph(markup, S[style])


def invoice_pdf(inv):
    site = WebsiteSetting.load()
    story = [
        _company_block(site, "INVOICE", [
            ("Invoice no.", inv.number), ("Issue date", inv.issue_date.strftime("%d %b %Y")),
            ("Due date", inv.due_date.strftime("%d %b %Y")), ("Currency", inv.currency.code),
            ("Status", inv.get_status_display()),
        ] + ([("Quotation", inv.quotation.number)] if inv.quotation_id else [])
          + ([("Project", inv.project.reference)] if inv.project_id else [])),
        Spacer(1, 10),
        Table([[_client_block("Bill to", inv.client), ""]], colWidths=[87 * mm, 87 * mm]),
        Spacer(1, 8), _items_table(inv.items.all(), inv.currency), Spacer(1, 6),
    ]
    rows = [("Subtotal", inv.subtotal, False)]
    if inv.discount:
        rows.append(("Discount", -inv.discount, False))
    rows += [(f"{inv.country.tax_label} ({inv.tax_rate}%)", inv.tax_amount, False), ("Total", inv.total, True),
             ("Amount paid", inv.amount_paid, False), ("Balance due", inv.outstanding, True)]
    story.append(_totals(rows, inv.currency))
    etims = _etims_block(inv)
    if etims:
        story += [Spacer(1, 8), etims]
    story += _terms("Notes", inv.notes)
    story += [_p("How to pay", "h2"),
              _p("Pay securely online through the client portal (card, bank or mobile money via Paystack), "
                 "or contact us for other payment options. Quote the invoice number with every payment.", "small")]
    story += _terms("Terms and conditions", inv.terms_and_conditions)
    story.append(_signature(inv.created_by, None))
    return _build(story, f"Invoice {inv.number}")


def verify_url(payment):
    return f"{settings.SITE_URL.rstrip('/')}/verify/?ref={payment.reference}"


def _etims_block(inv):
    """KRA eTIMS details (CU invoice number, signature, QR) once KRA has accepted the invoice."""
    sub = inv.etims_sale
    if not sub or sub.status != "sent":
        return None
    from reportlab.graphics.barcode.qr import QrCodeWidget
    from reportlab.graphics.shapes import Drawing
    lines = [f"<b>KRA eTIMS tax invoice</b>  CU invoice no. {sub.cu_invoice_no}  ·  eTIMS no. {sub.invc_no}"]
    if sub.sdc_datetime:
        lines.append(f"Date and time: {timezone.localtime(sub.sdc_datetime):%d %b %Y %H:%M:%S}")
    if sub.intrl_data:
        lines.append(f"Internal data: {sub.intrl_data}")
    if sub.rcpt_sign:
        lines.append(f"Receipt signature: {sub.rcpt_sign}")
    text = _p("<br/>".join(lines), "small")
    url = sub.verify_url
    if not url:
        t = Table([[text]], colWidths=[174 * mm])
    else:
        w = QrCodeWidget(url)
        x1, y1, x2, y2 = w.getBounds()
        size = 24 * mm
        d = Drawing(size, size, transform=[size / (x2 - x1), 0, 0, size / (y2 - y1), 0, 0])
        d.add(w)
        t = Table([[d, text]], colWidths=[28 * mm, 146 * mm])
    t.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("BOX", (0, 0), (-1, -1), 0.6, LINE),
                           ("LEFTPADDING", (0, 0), (-1, -1), 6)]))
    return t


def _verify_block(payment):
    """QR code + address where anyone can confirm this receipt is genuine."""
    from reportlab.graphics.barcode.qr import QrCodeWidget
    from reportlab.graphics.shapes import Drawing

    url = verify_url(payment)
    w = QrCodeWidget(url)
    x1, y1, x2, y2 = w.getBounds()
    size = 24 * mm
    d = Drawing(size, size, transform=[size / (x2 - x1), 0, 0, size / (y2 - y1), 0, 0])
    d.add(w)
    text = _p(f"<b>Check this receipt is genuine.</b> Scan the code or visit {url} . "
              "Kelhonic only accepts payment through its invoices and official payment links — never in cash to a technician.", "small")
    t = Table([[d, text]], colWidths=[28 * mm, 146 * mm])
    t.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("BOX", (0, 0), (-1, -1), 0.6, LINE),
                           ("LEFTPADDING", (0, 0), (-1, -1), 6)]))
    return t


def receipt_pdf(payment):
    """Detailed receipt: payer, invoice items, payment breakdown, amount in words, channel and references."""
    from apps.core.money import amount_in_words
    from apps.finance.services import receipt_breakdown
    site = WebsiteSetting.load()
    inv = payment.invoice
    cur = payment.currency
    fig = receipt_breakdown(payment)
    txn = getattr(payment, "paystack", None) if hasattr(payment, "paystack") else None
    when = payment.payment_date.strftime("%d %b %Y")
    if txn and txn.paid_at:
        when += timezone.localtime(txn.paid_at).strftime(", %H:%M")
    meta = [("Receipt no.", payment.reference), ("Date", when), ("Status", "PAID"), ("Invoice", inv.number),
            ("Invoice date", inv.issue_date.strftime("%d %b %Y"))]

    payer = [payment.receipt_name]
    org = payment.payer_organisation or payment.client.organisation
    if org:
        payer.append(org)
    payer += [x for x in [payment.receipt_email, payment.payer_phone] if x]
    if payment.payer_tax_pin:
        payer.append(f"KRA PIN / TIN: {payment.payer_tax_pin}")
    payer.append(f"Client ID {payment.client.client_number}")
    pay = [("Method", payment.get_method_display() + (f" — {payment.channel_detail}" if payment.channel_detail else ""))]
    if payment.transaction_reference:
        pay.append(("Transaction ref.", payment.transaction_reference))
    if payment.channel == "gateway":
        pay.append(("Received via", "Online (Paystack)"))
    elif payment.recorded_by:
        pay.append(("Received by", payment.recorded_by.get_full_name() or payment.recorded_by.username))
    pay_t = Table([[_p(k, "small"), _p(v)] for k, v in pay], colWidths=[28 * mm, 59 * mm])
    pay_t.setStyle(TableStyle([("LINEBELOW", (0, 0), (-1, -1), 0.3, LINE), ("VALIGN", (0, 0), (-1, -1), "TOP")]))
    parties = Table([[[_p("Received from", "h2"), _p("\n".join(payer))], [_p("Payment details", "h2"), pay_t]]],
                    colWidths=[87 * mm, 87 * mm])
    parties.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP")]))

    rows = [("Invoice subtotal", inv.subtotal, False)]
    if inv.discount:
        rows.append(("Discount", -inv.discount, False))
    rows += [(f"{inv.country.tax_label} ({inv.tax_rate}%)", inv.tax_amount, False), ("Invoice total", inv.total, False),
             ("Paid before this receipt", fig["paid_before"], False), ("Balance remaining", fig["balance_after"], False),
             ("AMOUNT PAID", payment.amount, True)]
    paid_box = Table([[_p("Amount in words", "small")], [_p(amount_in_words(payment.amount, cur.code), "body")]],
                     colWidths=[174 * mm])
    paid_box.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#E3F3EA")),
                                  ("BOX", (0, 0), (-1, -1), 0.6, colors.HexColor("#2E8B57")),
                                  ("LEFTPADDING", (0, 0), (-1, -1), 8), ("TOPPADDING", (0, 0), (-1, -1), 4)]))
    note = ("This receipt was generated electronically"
            + (" after Paystack confirmed the payment" if payment.channel == "gateway" else "")
            + f" and is valid without a signature. Questions: {site.support_email or site.primary_email}.")
    story = [
        _company_block(site, "RECEIPT", meta), Spacer(1, 10), parties, Spacer(1, 8),
        _p("Invoice items", "h2"), _items_table(inv.items.all(), cur), Spacer(1, 6),
        _totals(rows, cur), Spacer(1, 8), paid_box, Spacer(1, 6), _p(note, "small"),
        Spacer(1, 4), _p("Thank you for your payment.", "body"), Spacer(1, 6), _verify_block(payment),
    ]
    if payment.recorded_by:
        story.append(_signature(payment.recorded_by, None))
    return _build(story, f"Receipt {payment.reference}")


def table_pdf(title, subtitle, headers, rows, totals_note=""):
    """Generic report PDF (landscape-friendly column widths)."""
    site = WebsiteSetting.load()
    story = [_company_block(site, title, [("Generated", timezone.localtime().strftime("%d %b %Y %H:%M"))]),
             Spacer(1, 6), _p(subtitle, "small"), Spacer(1, 6)]
    width = 174 * mm / max(len(headers), 1)
    data = [[_p(h, "cellb") for h in headers]] + [[_p(c, "cell") for c in r] for r in rows]
    if len(data) == 1:
        data.append([_p("No records for the selected filters.", "cell")] + [""] * (len(headers) - 1))
    t = Table(data, colWidths=[width] * len(headers), repeatRows=1)
    t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), NAVY), ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, LIGHT]),
                           ("LINEBELOW", (0, 0), (-1, -1), 0.3, LINE), ("VALIGN", (0, 0), (-1, -1), "TOP")]))
    story.append(t)
    if totals_note:
        story += [Spacer(1, 6), _p(totals_note, "body")]
    return _build(story, title)


def project_report_pdf(project, include_internal=True):
    site = WebsiteSetting.load()
    story = [
        _company_block(site, "PROJECT REPORT", [
            ("Project ID", project.reference), ("Status", project.get_status_display()),
            ("Progress", f"{project.progress}%"), ("Report date", timezone.localdate().strftime("%d %b %Y")),
        ]),
        Spacer(1, 8), _p(project.title, "h2"),
        _p(f"{project.category.name} · {project.location}, {project.country.name}", "small"),
    ]
    facts = [("Client", str(project.client) if project.client else "—"),
             ("Project manager", project.project_manager.get_full_name() if project.project_manager else "—"),
             ("Start date", project.start_date.strftime("%d %b %Y") if project.start_date else "—"),
             ("Expected completion", project.expected_completion_date.strftime("%d %b %Y") if project.expected_completion_date else "—"),
             ("Actual completion", project.completion_date.strftime("%d %b %Y") if project.completion_date else "—")]
    if include_internal and project.currency:
        facts += [("Budget", format_money(project.budget, project.currency) if project.budget is not None else "—"),
                  ("Contract value", format_money(project.contract_value, project.currency) if project.contract_value is not None else "—")]
    ft = Table([[_p(k, "small"), _p(v)] for k, v in facts], colWidths=[45 * mm, 129 * mm])
    ft.setStyle(TableStyle([("LINEBELOW", (0, 0), (-1, -1), 0.3, LINE)]))
    story += [Spacer(1, 6), ft, _p("Description", "h2"), _p(project.description)]

    ms = project.milestones.all() if include_internal else project.milestones.filter(client_visible=True)
    if ms:
        story.append(_p("Milestones", "h2"))
        story.append(Table([[_p(m.title, "cell"), _p(m.due_date.strftime("%d %b %Y") if m.due_date else "—", "cell"),
                             _p("Done" if m.is_done else "Open", "cell")] for m in ms], colWidths=[110 * mm, 34 * mm, 30 * mm],
                           style=[("LINEBELOW", (0, 0), (-1, -1), 0.3, LINE)]))
    if include_internal:
        team = project.assignments.select_related("employee")
        if team:
            story.append(_p("Team", "h2"))
            story += [_p(f"{a.employee.full_name} — {a.role_on_project or a.employee.position}") for a in team]
        exp = project.expenses.filter(is_archived=False)
        if exp:
            story.append(_p("Expenses", "h2"))
            story.append(Table([[_p(e.expense_date.strftime("%d %b %Y"), "cell"), _p(e.get_category_display(), "cell"),
                                 _p(e.description, "cell"), _p(format_money(e.amount, e.currency), "cell"),
                                 _p(e.get_approval_status_display(), "cell")] for e in exp],
                               colWidths=[24 * mm, 26 * mm, 68 * mm, 32 * mm, 24 * mm],
                               style=[("LINEBELOW", (0, 0), (-1, -1), 0.3, LINE)]))
    updates = project.updates.all() if include_internal else project.updates.filter(client_visible=True)
    if updates:
        story.append(_p("Updates", "h2"))
        for u in updates[:30]:
            story.append(_p(f"{timezone.localtime(u.created_at):%d %b %Y} — {u.get_kind_display()}"
                            f"{f' ({u.progress}%)' if u.progress is not None else ''}", "small"))
            story.append(_p(u.body))
    story.append(_signature(project.project_manager, None))
    return _build(story, f"Project report {project.reference}")


def filename(prefix, ref):
    return f"{prefix}-{ref}.pdf"


_ = settings  # imported for consistency with other document modules
