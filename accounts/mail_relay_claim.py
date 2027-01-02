"""Durable single-use authorization for outbound messages signed by CommerceHub."""
import hashlib
import hmac
import json
import re
from datetime import datetime, timezone as utc_timezone
from uuid import UUID, RFC_4122

from django.conf import settings
from django.db import transaction
from django.http import HttpResponse
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt

from .models import MailRelayRequest, RelayResetRate

MAX_CLAIM_BYTES = 1024
MAX_TTL_SECONDS = 120
HEX_DIGEST = re.compile(r"[0-9a-f]{64}")


def _canonical_uuid(value):
    if isinstance(value, UUID):
        value = str(value)
    if not isinstance(value, str):
        raise ValueError("Invalid request identifier.")
    parsed = UUID(value)
    if str(parsed) != value or parsed.variant != RFC_4122 or parsed.version != 4:
        raise ValueError("Invalid request identifier.")
    return parsed


def stage_request(request_id, exact_body_bytes, expires_at):
    """Persist the digest before making the external relay request.

    Call outside an enclosing transaction: an independent HTTP claimant must be
    able to see the committed row. A failed network request does not unclaim a
    row; a relay must never resubmit a previously claimed request.
    """
    request_id = _canonical_uuid(request_id)
    if not isinstance(exact_body_bytes, bytes):
        raise ValueError("Expected exact mail body bytes.")
    if type(expires_at) is not int:
        raise ValueError("Invalid claim expiry.")
    now = timezone.now()
    if not 0 < expires_at - now.timestamp() <= MAX_TTL_SECONDS:
        raise ValueError("Invalid claim expiry.")
    row = MailRelayRequest(
        request_id=request_id,
        body_sha256=hashlib.sha256(exact_body_bytes).hexdigest(),
        expires_at=datetime.fromtimestamp(expires_at, tz=utc_timezone.utc),
    )
    # Do not quietly create a row invisible to the independently connected relay.
    with transaction.atomic(durable=True):
        MailRelayRequest.objects.filter(expires_at__lte=now).delete()
        row.save(force_insert=True)
    return row


def _unique_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate claim field.")
        result[key] = value
    return result


def _authorized(request):
    if not settings.MAIL_RELAY_ENABLED:
        return False
    token = getattr(settings, "RELAY_CLAIM_TOKEN", "")
    supplied = request.headers.get("Authorization", "")
    if not isinstance(token, str) or len(token) < 32 or len(token) > 512:
        return False
    try:
        expected = ("Bearer " + token).encode("ascii")
        supplied = supplied.encode("ascii")
    except (AttributeError, UnicodeEncodeError):
        return False
    return hmac.compare_digest(supplied, expected)


def _response(status):
    response = HttpResponse(status=status)
    response["Cache-Control"] = "no-store"
    return response


@csrf_exempt
def claim_mail_relay(request):
    """Authorize one send exactly once; fail closed on every non-204 response."""
    if request.method != "POST":
        response = _response(405)
        response["Allow"] = "POST"
        return response
    if not _authorized(request):
        return _response(401)
    if request.content_type != "application/json":
        return _response(400)
    try:
        content_length = request.META.get("CONTENT_LENGTH")
        if content_length and not 0 <= int(content_length) <= MAX_CLAIM_BYTES:
            return _response(400)
        body = request.read(MAX_CLAIM_BYTES + 1)
        if not body or len(body) > MAX_CLAIM_BYTES:
            return _response(400)
        payload = json.loads(body.decode("utf-8"), object_pairs_hook=_unique_keys)
        if not isinstance(payload, dict) or set(payload) != {"requestId", "bodySha256"}:
            return _response(400)
        request_id = _canonical_uuid(payload["requestId"])
        digest = payload["bodySha256"]
        if not isinstance(digest, str) or HEX_DIGEST.fullmatch(digest) is None:
            return _response(400)
    except (ValueError, TypeError, AttributeError, RecursionError, OSError):
        return _response(400)

    now = timezone.now()
    # A single conditional UPDATE serializes concurrent claims at the DB row.
    matching = MailRelayRequest.objects.filter(
        request_id=request_id, body_sha256=digest, expires_at__gt=now,
    )
    if matching.filter(claimed_at__isnull=True).update(claimed_at=now) == 1:
        return _response(204)
    # Never reveal whether a different body or an expired ID existed.
    if matching.filter(claimed_at__isnull=False).exists():
        return _response(409)
    return _response(404)


def _rate_key(namespace, identifier=""):
    return hmac.new(
        settings.SECRET_KEY.encode("utf-8"),
        (namespace + "\0" + identifier).encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


def allow_reset_attempt(identity):
    """Reserve one password-reset quota for a normalized identifier.

    Call before any user lookup; denial must share the same generic response as
    successful requests. Global row locks serialize concurrent quota changes.
    """
    if not isinstance(identity, str) or not identity.strip() or len(identity) > 320:
        return False
    hour = timezone.now().replace(minute=0, second=0, microsecond=0)
    global_key = _rate_key("password-reset-global")
    user_key = _rate_key("password-reset-identity", identity.strip().casefold())
    with transaction.atomic():
        global_rate, _ = RelayResetRate.objects.select_for_update().get_or_create(
            key=global_key, defaults={"hour": hour},
        )
        if global_rate.hour != hour:
            global_rate.hour, global_rate.count = hour, 0
        if global_rate.count >= 60:
            return False
        # At most 60 accepted distinct identifiers per hour. Global lock ensures
        # cleanup and per-identity allocation always follow the same lock order.
        RelayResetRate.objects.exclude(key=global_key).filter(hour__lt=hour).delete()
        user_rate, _ = RelayResetRate.objects.select_for_update().get_or_create(
            key=user_key, defaults={"hour": hour},
        )
        if user_rate.hour != hour:
            user_rate.hour, user_rate.count = hour, 0
        if user_rate.count >= 3:
            return False
        global_rate.count += 1
        user_rate.count += 1
        global_rate.save(update_fields=["hour", "count"])
        user_rate.save(update_fields=["hour", "count"])
        return True
