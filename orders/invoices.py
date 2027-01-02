"""Paid-order receipts and a transactionally durable, explicitly enabled email outbox."""
import secrets
import hashlib
from datetime import datetime, timedelta
from decimal import Decimal
from io import BytesIO
from pathlib import Path
from xml.sax.saxutils import escape

from django.conf import settings
from django.core.mail import EmailMessage
from django.db import transaction
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from django.core.exceptions import ValidationError
from django.core.validators import validate_email

from .models import Invoice, InvoiceEmail, Order

MAX_ATTEMPTS = 5


def _snapshot(order, payment):
    items = list(order.items.order_by("id").values(
        "product_name_snapshot", "sku_snapshot", "unit_price_snapshot", "quantity",
        "discount_snapshot", "final_total_snapshot",
    ))
    for item in items:
        for field in ("unit_price_snapshot", "discount_snapshot", "final_total_snapshot"):
            item[field] = str(item[field])
    subtotal = sum((Decimal(i["unit_price_snapshot"]) * i["quantity"] for i in items), Decimal("0"))
    return {
        "order_number": order.order_number,
        "order_ref": f"CH-{order.pk:06d}",
        "customer_email": order.user.email,
        "billing": order.billing_address_snapshot,
        "shipping": order.shipping_address_snapshot,
        "items": items,
        "subtotal": str(subtotal),
        "discount": str(order.discount_amount),
        "total": str(order.total),
        "currency": "INR",
        "payment_reference": order.payment_reference or payment.gateway_payment_id or payment.transaction_reference,
        "provider": payment.provider,
    }


@transaction.atomic
def issue_invoice(order, payment, *, queue_email=True):
    """Use inside the payment transaction; one invoice/outbox per paid order.

    Backfill callers pass queue_email=False to avoid emailing older transactions.
    """
    from payments.models import Payment
    order = Order.objects.select_for_update(of=("self",)).select_related("user").get(pk=order.pk)
    payment = Payment.objects.get(pk=payment.pk, order=order)
    if payment.status not in {Payment.Status.SUCCEEDED, Payment.Status.REFUNDED}:
        return None
    if order.status not in {Order.Status.CONFIRMED, Order.Status.PROCESSING,
                            Order.Status.SHIPPED, Order.Status.DELIVERED, Order.Status.REFUNDED}:
        return None
    invoice, created = Invoice.objects.get_or_create(
        order=order,
        defaults={"number": f"INV-{order.id:010d}", "snapshot": _snapshot(order, payment),
                  "issued_at": timezone.now()},
    )
    if created and queue_email and invoice.snapshot["customer_email"]:
        InvoiceEmail.objects.create(invoice=invoice, recipient=invoice.snapshot["customer_email"],
                                    next_attempt_at=timezone.now())
    return invoice


def render_invoice_pdf(invoice):
    """Generate a private, selectable-text, paginated PDF from immutable snapshots."""
    import reportlab
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_RIGHT
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle

    # ReportLab ships Bitstream Vera (no OS-font dependency; Latin subset).
    fonts_dir = Path(reportlab.__file__).parent / "fonts"
    if "CommerceHubVera" not in pdfmetrics.getRegisteredFontNames():
        pdfmetrics.registerFont(TTFont("CommerceHubVera", str(fonts_dir / "Vera.ttf")))
        pdfmetrics.registerFont(TTFont("CommerceHubVeraBold", str(fonts_dir / "VeraBd.ttf")))
    text_font, bold_font = "CommerceHubVera", "CommerceHubVeraBold"
    ink, muted, accent = colors.HexColor("#112d2c"), colors.HexColor("#667570"), colors.HexColor("#a75a38")
    styles = getSampleStyleSheet()
    normal = ParagraphStyle("InvoiceText", parent=styles["Normal"], fontName=text_font, fontSize=9, leading=13, textColor=ink, wordWrap="CJK")
    compact = ParagraphStyle("InvoiceSmall", parent=normal, fontSize=8, leading=11)
    small = ParagraphStyle("InvoiceMuted", parent=compact, textColor=muted)
    strong = ParagraphStyle("InvoiceStrong", parent=normal, fontName=bold_font)
    right = ParagraphStyle("InvoiceAmount", parent=normal, alignment=TA_RIGHT)
    head = ParagraphStyle("InvoiceTitle", parent=normal, fontName=bold_font, fontSize=23, leading=28)
    tag = ParagraphStyle("InvoiceTag", parent=small, textColor=accent, fontName=bold_font)
    header = ParagraphStyle("InvoiceTableHeader", parent=compact, textColor=colors.white, fontName=bold_font)
    data = invoice.snapshot

    def safe(value):
        return escape("".join(ch if ord(ch) >= 32 else " " for ch in str(value or "")))

    def P(value, style=normal):
        return Paragraph(safe(value), style)

    def amount(value):
        return f"INR {Decimal(value):,.2f}"

    def address(values):
        return [P(values.get(k)) for k in ("line1", "line2", "city", "state", "postal_code", "country") if values.get(k)]

    buffer = BytesIO()
    document = SimpleDocTemplate(buffer, pagesize=A4, rightMargin=42, leftMargin=42,
                                 topMargin=42, bottomMargin=55, title=invoice.number,
                                 author="CommerceHub", invariant=1)
    width = A4[0] - 84
    story = [P("commercehub.", head), P("PAYMENT RECEIPT / DEMONSTRATION ONLY", tag), Spacer(1, 16)]
    info = Table([[P(invoice.number, strong), P("Issued: " + invoice.issued_at.strftime("%d %b %Y"), right)],
                  [P("Order " + data["order_ref"]), P("Currency: INR", right)]],
                 colWidths=[width / 2, width / 2])
    info.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#edf0e9")),
                              ("TOPPADDING", (0, 0), (-1, -1), 9),
                              ("BOTTOMPADDING", (0, 0), (-1, -1), 9)]))
    story.extend([info, Spacer(1, 14), P("Customer: " + data["customer_email"]), P("Full order reference: " + data["order_number"], small),
                  P("Payment reference: " + data["payment_reference"], small), Spacer(1, 12)])
    addresses = Table([[[P("BILLING ADDRESS", tag)] + address(data["billing"]),
                        [P("SHIPPING ADDRESS", tag)] + address(data["shipping"])]],
                      colWidths=[width / 2, width / 2])
    addresses.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"),
                                   ("BOX", (0, 0), (-1, -1), 0.5, colors.HexColor("#dedfd7")),
                                   ("INNERGRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#dedfd7")),
                                   ("TOPPADDING", (0, 0), (-1, -1), 9),
                                   ("BOTTOMPADDING", (0, 0), (-1, -1), 9)]))
    story.extend([addresses, Spacer(1, 16)])
    rows = [[P("Product / SKU", header), P("Qty", header), P("Unit price", header), P("Discount", header), P("Line total", header)]]
    for item in data["items"]:
        rows.append([[P(item["product_name_snapshot"], compact), P(item["sku_snapshot"], small)],
                     P(item["quantity"], right), P(amount(item["unit_price_snapshot"]), right),
                     P(amount(item["discount_snapshot"]), right), P(amount(item["final_total_snapshot"]), right)])
    items = Table(rows, colWidths=[width * f for f in (.40, .075, .175, .175, .175)], repeatRows=1)
    items.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), ink),
                               ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f5f2ed")]),
                               ("VALIGN", (0, 0), (-1, -1), "TOP"),
                               ("TOPPADDING", (0, 0), (-1, -1), 7),
                               ("BOTTOMPADDING", (0, 0), (-1, -1), 7)]))
    story.extend([items, Spacer(1, 12)])
    totals = Table([[P("Subtotal"), P(amount(data["subtotal"]), right)],
                    [P("Discount"), P(amount(data["discount"]), right)],
                    [P("Total paid (TEST MODE)", strong), P(amount(data["total"]), right)]],
                   colWidths=[width * .68, width * .32])
    totals.setStyle(TableStyle([("LINEABOVE", (0, 2), (-1, 2), 1, ink),
                                ("BACKGROUND", (0, 2), (-1, 2), colors.HexColor("#edf0e9")),
                                ("TOPPADDING", (0, 2), (-1, 2), 10),
                                ("BOTTOMPADDING", (0, 2), (-1, 2), 10)]))
    story.extend([totals, Spacer(1, 15), P("Payment was confirmed in the assignment's test environment; no real funds were charged. This is a demonstration receipt, not a GST tax invoice. Later refunds are reflected in the order history, not in this original payment receipt.", small)])

    def footer(canvas, doc):
        canvas.saveState()
        canvas.setFont(text_font, 8)
        canvas.setFillColor(muted)
        canvas.drawString(42, 30, "CommerceHub • Test-mode receipt")
        canvas.drawRightString(A4[0] - 42, 30, f"Page {doc.page}")
        canvas.restoreState()
    document.build(story, onFirstPage=footer, onLaterPages=footer)
    return buffer.getvalue()


@transaction.atomic
def _claim_next(not_before=None):
    now = timezone.now()
    mode = "relay" if not_before is not None else "legacy"
    candidates = InvoiceEmail.objects.select_for_update(skip_locked=True, of=("self",)).filter(
        dispatch_mode__in=["", mode], status__in=[InvoiceEmail.Status.PENDING, InvoiceEmail.Status.FAILED],
        attempts__lt=MAX_ATTEMPTS, next_attempt_at__lte=now,
    )
    if not_before is not None:
        candidates = candidates.filter(invoice__issued_at__gte=not_before)
    delivery = candidates.order_by("next_attempt_at", "pk").first()
    if not delivery:
        return None
    delivery.status = InvoiceEmail.Status.SENDING
    delivery.dispatch_mode = mode
    delivery.claim_token = secrets.token_hex(24)
    delivery.claimed_at = now
    delivery.attempts += 1
    delivery.save(update_fields=["status", "dispatch_mode", "claim_token", "claimed_at", "attempts"])
    return delivery.pk, delivery.claim_token


@transaction.atomic
def _finish(delivery_id, token, accepted):
    delivery = InvoiceEmail.objects.select_for_update().get(pk=delivery_id)
    if delivery.claim_token != token or delivery.status != InvoiceEmail.Status.SENDING:
        return False
    now = timezone.now()
    if accepted:
        delivery.status = InvoiceEmail.Status.SENT
        delivery.sent_at = now
        delivery.last_error = ""
    else:
        delivery.status = InvoiceEmail.Status.FAILED
        # Exponential retry intervals starting at one minute, max five attempts.
        delivery.next_attempt_at = now + timedelta(minutes=min(60, 2 ** (delivery.attempts - 1)))
        delivery.last_error = "Email was not accepted or PDF generation failed."
    delivery.claim_token = ""
    delivery.claimed_at = None
    delivery.save(update_fields=["status", "sent_at", "last_error", "next_attempt_at", "claim_token", "claimed_at"])
    return True


def relay_cutoff():
    """A relay can never process pending historical receipts by default."""
    value = getattr(settings, "INVOICE_EMAIL_NOT_BEFORE", None)
    if isinstance(value, str):
        try:
            value = parse_datetime(value.strip())
        except (TypeError, ValueError, OverflowError):
            value = None
    if not isinstance(value, datetime) or timezone.is_naive(value):
        return None
    return value


@transaction.atomic
def _hold_ambiguous(delivery_id, token):
    delivery = InvoiceEmail.objects.select_for_update().get(pk=delivery_id)
    if delivery.claim_token != token or delivery.status != InvoiceEmail.Status.SENDING:
        return False
    # Do not clear the claim or change status: the relay/provider might have accepted.
    delivery.last_error = "Delivery outcome uncertain. Operator reconciliation required; no automatic retry."
    delivery.save(update_fields=["last_error"])
    return True


@transaction.atomic
def _finish_ineligible(delivery_id, token):
    delivery = InvoiceEmail.objects.select_for_update().get(pk=delivery_id)
    if delivery.claim_token != token or delivery.status != InvoiceEmail.Status.SENDING:
        return False
    delivery.status = InvoiceEmail.Status.FAILED
    delivery.attempts = MAX_ATTEMPTS
    delivery.claim_token = ""
    delivery.claimed_at = None
    delivery.last_error = "Receipt no longer meets delivery eligibility; no message sent."
    delivery.save(update_fields=["status", "attempts", "claim_token", "claimed_at", "last_error"])
    return True


def _relay_eligible(delivery, cutoff):
    """Never accept a browser-supplied recipient; re-check DB owner and capture."""
    from payments.models import Payment

    invoice = delivery.invoice
    order = invoice.order
    user = order.user
    captured_email = invoice.snapshot.get("customer_email")
    if (not cutoff or invoice.issued_at < cutoff or not user.is_active
            or user.role != "customer" or not captured_email
            or delivery.recipient != captured_email or user.email != captured_email):
        return False
    try:
        validate_email(delivery.recipient)
    except ValidationError:
        return False
    if order.status not in {Order.Status.CONFIRMED, Order.Status.PROCESSING,
                            Order.Status.SHIPPED, Order.Status.DELIVERED}:
        return False
    payment = Payment.objects.filter(order_id=order.pk, status=Payment.Status.SUCCEEDED).first()
    if not payment or not order.payment_reference:
        return False
    # Current verified capture must match the immutable financial snapshot.
    try:
        return (invoice.snapshot.get("provider") == payment.provider
                and invoice.snapshot.get("payment_reference") == order.payment_reference
                and order.payment_reference == (payment.gateway_payment_id or payment.transaction_reference)
                and Decimal(invoice.snapshot["total"]) == payment.amount == order.total)
    except (KeyError, ValueError, TypeError, ArithmeticError):
        return False


def send_one_invoice():
    """Claim once, send outside transaction, record acceptance; worker only."""
    if not settings.INVOICE_EMAIL_DELIVERY_ENABLED:
        return "disabled"
    relay_enabled = getattr(settings, "MAIL_RELAY_ENABLED", False)
    cutoff = relay_cutoff() if relay_enabled else None
    if relay_enabled and cutoff is None:
        return "relay-unconfigured"
    claim = _claim_next(not_before=cutoff)
    if not claim:
        return "empty"
    delivery_id, token = claim
    delivery = InvoiceEmail.objects.select_related("invoice__order__user").get(pk=delivery_id)
    invoice = delivery.invoice
    if relay_enabled:
        if not _relay_eligible(delivery, cutoff):
            _finish_ineligible(delivery_id, token)
            return "failed"
        try:
            # Local generation happens before the relay; a render failure is safe to retry.
            pdf_bytes = render_invoice_pdf(invoice)
            from accounts.mail_relay import send_invoice, RelayAmbiguous, RelayRejected
        except Exception:
            _finish(delivery_id, token, False)
            return "failed"
        try:
            accepted = send_invoice(delivery, pdf_bytes)
        except RelayRejected:
            # Only definitive NOT-CLAIMED rejections may be retried automatically.
            _finish(delivery_id, token, False)
            return "failed"
        except Exception:
            _hold_ambiguous(delivery_id, token)
            return "ambiguous"
        if accepted is not True:
            _hold_ambiguous(delivery_id, token)
            return "ambiguous"
        _finish(delivery_id, token, True)
        return "sent"

    try:
        # Stable identifiers across retry; SMTP acceptance is inherently ambiguous after a process crash.
        identifier = hashlib.sha256(invoice.snapshot["order_number"].encode()).hexdigest()
        message = EmailMessage(
            subject=f"CommerceHub receipt {invoice.number}",
            body=f"Your CommerceHub test-mode order {invoice.snapshot['order_ref']} has been confirmed. "
                 "Your downloadable payment receipt is attached. No real funds were charged.",
            from_email=settings.DEFAULT_FROM_EMAIL,
            to=[delivery.recipient],
            headers={"Message-ID": f"<commercehub-{identifier}@invoices.commercehub.invalid>",
                     "X-CommerceHub-Idempotency-Key": f"commercehub-invoice-{identifier}"},
        )
        message.attach(f"{invoice.number}.pdf", render_invoice_pdf(invoice), "application/pdf")
        accepted = message.send(fail_silently=False) == 1
    except Exception:
        # Never record or log provider response, customer email, attachment or secrets.
        accepted = False
    _finish(delivery_id, token, accepted)
    return "sent" if accepted else "failed"


def retry_stale_invoice_emails():
    """Operator explicitly opts in to retry ambiguous legacy sends; never relay."""
    if getattr(settings, "MAIL_RELAY_ENABLED", False):
        raise ValueError("Relay sends require manual reconciliation; stale retry is forbidden.")
    now = timezone.now()
    return InvoiceEmail.objects.filter(status=InvoiceEmail.Status.SENDING, dispatch_mode__in=["", "legacy"],
        claimed_at__lt=now - timedelta(minutes=30)).update(
            status=InvoiceEmail.Status.FAILED, claim_token="", claimed_at=None,
            next_attempt_at=now, last_error="Interrupted delivery; operator selected retry.")


@transaction.atomic
def reconcile_relay_invoice(invoice_number, outcome):
    """Record the operator's externally verified outcome; never transmit email."""
    if outcome not in {"accepted", "not-accepted"}:
        raise ValueError("Invalid reconciliation outcome.")
    if not getattr(settings, "MAIL_RELAY_ENABLED", False):
        raise ValueError("Relay mode must be enabled to reconcile a relay delivery.")
    try:
        delivery = InvoiceEmail.objects.select_for_update().get(invoice__number=invoice_number, dispatch_mode="relay",
                                                               status=InvoiceEmail.Status.SENDING)
    except InvoiceEmail.DoesNotExist:
        raise ValueError("No held delivery found.") from None
    now = timezone.now()
    if not delivery.claimed_at or delivery.claimed_at >= now - timedelta(minutes=30):
        raise ValueError("Wait at least 30 minutes from the claim before reconciliation.")
    delivery.status = InvoiceEmail.Status.SENT if outcome == "accepted" else InvoiceEmail.Status.FAILED
    delivery.sent_at = now if outcome == "accepted" else None
    delivery.attempts = MAX_ATTEMPTS
    delivery.claim_token = ""
    delivery.claimed_at = None
    delivery.last_error = "" if outcome == "accepted" else "Operator confirmed not accepted; automated delivery permanently stopped."
    delivery.save(update_fields=["status", "sent_at", "attempts", "claim_token", "claimed_at", "last_error"])
    return delivery.status
