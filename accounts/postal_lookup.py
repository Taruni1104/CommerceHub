"""Offline India Post lookup using a bounded, public directory snapshot.

No runtime network requests; this endpoint receives only locality/district/PIN
search terms, never full street addresses, names, phone or email fields.
"""
import csv
import gzip
import heapq
from pathlib import Path
from functools import lru_cache
from .address_identity import normalize_component

DATA_PATH = Path(__file__).resolve().parent / "data" / "india_post_localities.csv.gz"
SOURCE = "India Post — All India Pincode Directory (2024-05-05 mirror snapshot)"
MAX_RESULTS = 15


def _candidates(query):
    with gzip.open(DATA_PATH, mode="rt", encoding="utf-8", newline="") as input_file:
        for row in csv.DictReader(input_file):
            locality = row["locality"]
            city = row["city"]
            state = row["state"]
            postal_code = row["postal_code"]
            name = normalize_component(locality)
            district = normalize_component(city)
            if query.isdigit():
                if not postal_code.startswith(query):
                    continue
                rank = 0 if postal_code == query else 1
            elif name == query:
                rank = 0
            elif district == query:
                rank = 1 if name.startswith(query) else 2
            elif name.startswith(query):
                rank = 3
            elif district.startswith(query):
                rank = 4
            elif query in name:
                rank = 5
            elif query in district:
                rank = 6
            elif all(term in f"{name} {district} {normalize_component(state)} {postal_code}" for term in query.split()):
                rank = 7
            else:
                continue
            yield (rank, name, district, state, postal_code, locality, city)


@lru_cache(maxsize=128)
def lookup_localities(query):
    query = normalize_component(query)
    if len(query) < 2 or len(query) > 80:
        return []
    rows = heapq.nsmallest(MAX_RESULTS, _candidates(query))
    return [
        {"locality": locality, "city": city, "state": state,
         "postal_code": pin, "country": "India"}
        for _, _, _, state, pin, locality, city in rows
    ]
