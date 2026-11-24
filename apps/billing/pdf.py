"""Invoice PDF with reportlab (pure Python, no system libraries)."""
from io import BytesIO

from django.conf import settings
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from .reference import reference_for_invoice


def render_invoice_pdf(invoice, customer, description, order=None):
    """Return the PDF bytes for an invoice. `customer` supplies the address block; amounts come from the invoice.
    Pass `order` to show list price and discount breakdown when a discount was applied."""
    styles = getSampleStyleSheet()
    buf = BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=20 * mm, rightMargin=20 * mm, topMargin=20 * mm, bottomMargin=20 * mm,
                            title=f"Invoice {invoice.number}", author=settings.COMPANY_NAME)
    story = [
        Paragraph(f"<b>{settings.COMPANY_NAME}</b>", styles["Title"]),
        Paragraph(f"{settings.COMPANY_ADDRESS}<br/>VAT {settings.COMPANY_VAT}", styles["Normal"]),
        Spacer(1, 10 * mm),
        Paragraph(f"<b>Invoice {invoice.number}</b>", styles["Heading2"]),
        Paragraph(f"Date: {invoice.issue_date:%d/%m/%Y}", styles["Normal"]),
        Spacer(1, 5 * mm),
        Paragraph("<b>Billed to</b>", styles["Normal"]),
    ]
    lines = [invoice.customer_name_snapshot or customer.name or customer.email]
    if customer.company and customer.company != lines[0]:
        lines.append(customer.company)
    if customer.address:
        lines += customer.address.splitlines()
    if customer.vat_number:
        lines.append(f"VAT {customer.vat_number}")
    story += [Paragraph("<br/>".join(l.replace("&", "&amp;").replace("<", "&lt;") for l in lines), styles["Normal"]), Spacer(1, 8 * mm)]

    has_discount = order and order.discount_code and order.discount_amount and order.discount_amount > 0
    if has_discount:
        list_price = invoice.amount_excl + order.discount_amount
        data = [
            ["Description", "Amount (EUR)"],
            [description, f"{list_price:.2f}"],
            [f"Discount ({order.discount_code} -{order.discount_percentage:.0f}%)", f"-{order.discount_amount:.2f}"],
            ["Net price", f"{invoice.amount_excl:.2f}"],
            ["VAT", f"{invoice.vat:.2f}"],
            ["Total to pay", f"{invoice.total:.2f}"],
        ]
    else:
        data = [
            ["Description", "Amount (EUR)"],
            [description, f"{invoice.amount_excl:.2f}"],
            ["VAT", f"{invoice.vat:.2f}"],
            ["Total to pay", f"{invoice.total:.2f}"],
        ]
    table = Table(data, colWidths=[120 * mm, 40 * mm])
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#eef2f7")), ("ALIGN", (1, 0), (1, -1), "RIGHT"),
        ("FONTNAME", (0, -1), (-1, -1), "Helvetica-Bold"), ("LINEBELOW", (0, 0), (-1, -1), 0.25, colors.grey),
    ]))
    story.append(table)
    if invoice.vat == 0 and invoice.order_id and invoice.order.reverse_charge:
        story += [Spacer(1, 4 * mm), Paragraph("VAT reverse charged (article 196 of the EU VAT directive).", styles["Normal"])]
    story += [
        Spacer(1, 10 * mm),
        Paragraph("<b>Please pay</b>", styles["Normal"]),
        Paragraph(f"Account: {settings.COMPANY_IBAN}<br/>Structured reference: <b>{reference_for_invoice(invoice.number)}</b><br/>"
                  "Please use the structured reference so we can match your payment automatically.", styles["Normal"]),
    ]
    doc.build(story)
    return buf.getvalue()
