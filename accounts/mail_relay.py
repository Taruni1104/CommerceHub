"""CommerceHub-specific HTTPS transactional delivery, not a general mail API."""
import base64
import json
import re
import time
import uuid
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from django.conf import settings
from django.contrib.auth.tokens import default_token_generator
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.utils.http import urlsafe_base64_encode
from django.utils.encoding import force_bytes

from .mail_relay_claim import stage_request
from .models import MailRelayRequest

MAX_PDF_BYTES = 2 * 1024 * 1024


class RelayRejected(RuntimeError):
    """This attempt cannot have sent mail; safe to retry within configured limits."""


class RelayAmbiguous(RuntimeError):
    """Delivery may have occurred. Do not retry automatically."""


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _configuration():
    """Fail closed: exactly the configured HTTPS Vercel endpoint, no redirects."""
    try:
        url = settings.MAIL_RELAY_URL
        parsed = urlsplit(url)
        if (parsed.scheme != "https" or not parsed.hostname
                or not parsed.hostname.endswith(".vercel.app")
                or parsed.netloc != parsed.hostname or parsed.path != "/api/commercehub-mail"
                or parsed.query or parsed.fragment or parsed.username or parsed.password):
            raise ValueError()
        key = base64.b64decode(settings.MAIL_RELAY_PRIVATE_KEY, validate=True)
        if len(key) != 32:
            raise ValueError()
        return url, Ed25519PrivateKey.from_private_bytes(key)
    except Exception:
        raise RelayRejected("Transactional relay is not securely configured.") from None


def _send(template, recipient, data):
    if not settings.MAIL_RELAY_ENABLED:
        raise RelayRejected("Transactional relay is disabled.")
    try:
        validate_email(recipient)
        if len(recipient) > 254 or "\r" in recipient or "\n" in recipient:
            raise ValidationError("Invalid recipient.")
    except ValidationError:
        raise RelayRejected("Invalid transactional recipient.") from None
    url, key = _configuration()
    request_id, issued = str(uuid.uuid4()), int(time.time())
    payload = {"template": template, "recipient": recipient, "issuedAt": issued,
               "requestId": request_id, "data": data}
    body = json.dumps(payload, separators=(",", ":"), ensure_ascii=True, sort_keys=True).encode("utf-8")
    signature = base64.b64encode(key.sign(body)).decode("ascii")
    stage_request(request_id, body, issued + 120)
    request = Request(url, data=body, method="POST", headers={
        "Content-Type": "application/json", "X-CommerceHub-Signature": signature,
        "Accept": "application/json",
    })
    try:
        with build_opener(_NoRedirect()).open(request, timeout=min(15, max(1, settings.EMAIL_TIMEOUT))) as response:
            status = response.getcode()
            result = json.loads(response.read(4096))
            if status == 200 and result == {"status": "accepted"}:
                # Relay acceptance must follow independently recorded claim.
                if MailRelayRequest.objects.filter(request_id=request_id, claimed_at__isnull=False).exists():
                    return True
            raise RelayAmbiguous("Transactional email delivery requires reconciliation.")
    except HTTPError as exc:
        # Relay rejects these before SMTP. Independently confirm unclaimed.
        # For replay/conflict, upstream outages, or an uncertain network never retry.
        if exc.code in {400, 401, 413, 422}:
            if MailRelayRequest.objects.filter(request_id=request_id, claimed_at__isnull=True).exists():
                raise RelayRejected("Transactional relay rejected the request.") from None
        raise RelayAmbiguous("Transactional email delivery requires reconciliation.") from None
    except RelayAmbiguous:
        raise
    except Exception:
        raise RelayAmbiguous("Transactional email delivery requires reconciliation.") from None


def send_password_reset(user, uid, token, to_email):
    if (not user.is_active or not user.has_usable_password() or to_email != user.email
            or uid != urlsafe_base64_encode(force_bytes(user.pk))
            or not default_token_generator.check_token(user, token)):
        raise RelayRejected("Invalid password-reset request.")
    origin = settings.EMAIL_PUBLIC_ORIGIN
    parsed = urlsplit(origin)
    if (parsed.scheme != "https" or not parsed.hostname or parsed.netloc != parsed.hostname
            or parsed.path or parsed.query or parsed.fragment or parsed.username or parsed.password):
        raise RelayRejected("Invalid trusted reset origin.")
    if not re.fullmatch(r"[A-Za-z0-9_-]+", uid) or not re.fullmatch(r"[a-z0-9]+-[a-f0-9]{32}", token):
        raise RelayRejected("Invalid password-reset request.")
    return _send("password_reset", user.email, {"resetUrl": f"{origin}/#uid={uid}&token={token}"})


def send_invoice(delivery, pdf_bytes):
    invoice = delivery.invoice
    user = invoice.order.user
    recipient = delivery.recipient
    if (not user.is_active or user.role != "customer" or user.email != recipient
            or invoice.snapshot.get("customer_email") != recipient
            or not re.fullmatch(r"INV-[0-9]{10}", invoice.number)
            or not re.fullmatch(r"CH-[0-9]{6,}", invoice.snapshot.get("order_ref", ""))):
        raise RelayRejected("Invalid invoice recipient or identifier.")
    if not isinstance(pdf_bytes, bytes) or len(pdf_bytes) > MAX_PDF_BYTES or not pdf_bytes.startswith(b"%PDF-"):
        raise RelayRejected("Receipt exceeds relay attachment limits or is invalid.")
    return _send("invoice_receipt", recipient, {
        "invoiceNumber": invoice.number, "orderRef": invoice.snapshot["order_ref"],
        "paymentMode": "test", "pdfBase64": base64.b64encode(pdf_bytes).decode("ascii"),
    })
