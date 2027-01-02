"""Stable per-customer physical address identity (version 1).

Labels and default status are metadata, not address components. Do not use
this fingerprint for authentication or expose it through the REST API.
"""
import hashlib
import json
import unicodedata

ADDRESS_FIELDS = ("line1", "line2", "city", "state", "postal_code", "country")


def normalize_component(value):
    return " ".join(unicodedata.normalize("NFKC", str(value or "")).casefold().split())


def address_identity(values):
    parts = [normalize_component(values.get(field, "")) for field in ADDRESS_FIELDS]
    # Spaces commonly used in postal codes do not identify a different place.
    parts[4] = parts[4].replace(" ", "")
    if parts[5] in {"in", "ind", "india", "republic of india"}:
        parts[5] = "india"
    return hashlib.sha256(
        json.dumps(parts, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    ).hexdigest()


def identity_for_address(address):
    return address_identity({field: getattr(address, field, "") for field in ADDRESS_FIELDS})
