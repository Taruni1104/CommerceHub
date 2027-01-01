"""Server-only Razorpay TEST MODE client with bounded HTTP calls."""
import base64
import hashlib
import hmac
import json
import re
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from django.conf import settings


class GatewayError(Exception):
    pass


def test_credentials():
    key, secret = settings.RAZORPAY_KEY_ID, settings.RAZORPAY_KEY_SECRET
    if not key.startswith("rzp_test_") or not secret:
        raise GatewayError("Razorpay test credentials are not configured.")
    return key, secret


def request_gateway(path, data=None):
    key, secret = test_credentials()
    headers = {"Authorization": "Basic " + base64.b64encode(f"{key}:{secret}".encode()).decode(),
               "Content-Type": "application/json", "Accept": "application/json"}
    request = Request("https://api.razorpay.com/v1/" + path,
                      data=json.dumps(data).encode() if data is not None else None, headers=headers,
                      method="POST" if data is not None else "GET")
    try:
        with urlopen(request, timeout=10) as response:
            result = json.loads(response.read(1024 * 1024))
            if not isinstance(result, dict):
                raise ValueError("Invalid provider payload")
            return result
    except (HTTPError, URLError, TimeoutError, OSError, ValueError):
        raise GatewayError("Payment provider temporarily unavailable. Retry only from the same order.") from None


def amount_minor(amount):
    return int(amount * 100)


def create_order(order):
    minor = amount_minor(order.total)
    if minor < 100:
        raise GatewayError("Razorpay test checkout requires at least INR 1.00.")
    response = request_gateway("orders", {"amount": minor, "currency": "INR", "receipt": order.order_number, "partial_payment": False})
    reference = response.get("id", "")
    if not re.fullmatch(r"order_[A-Za-z0-9]+", reference) or response.get("amount") != minor or response.get("currency") != "INR":
        raise GatewayError("Invalid payment provider order response.")
    return reference


def valid_signature(order_id, payment_id, signature):
    _, secret = test_credentials()
    expected = hmac.new(secret.encode(), f"{order_id}|{payment_id}".encode(), hashlib.sha256).hexdigest()
    return hmac.compare_digest(signature, expected)


def fetch_captured(*, payment_id, order_id, amount):
    if not re.fullmatch(r"pay_[A-Za-z0-9]+", payment_id):
        raise GatewayError("Invalid payment identifier.")
    result = request_gateway("payments/" + payment_id)
    if result.get("id") != payment_id or result.get("order_id") != order_id or result.get("amount") != amount_minor(amount) or result.get("currency") != "INR":
        raise GatewayError("Payment provider data does not match the order.")
    if result.get("status") != "captured" or result.get("captured") is not True:
        raise GatewayError("Payment is not captured yet. Retry verification after capture.")
    return result
