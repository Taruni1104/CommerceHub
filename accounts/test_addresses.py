from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest.mock import patch

from django.db import IntegrityError, close_old_connections, connection, connections, transaction
from django.test import TransactionTestCase, TestCase
from rest_framework.test import APIClient

from .models import User, UserAddress
from .postal_lookup import lookup_localities


ADDRESS = {
    "line1": "10 Marina Road",
    "line2": "Apartment 2",
    "city": "Chennai",
    "state": "Tamil Nadu",
    "postal_code": "600001",
    "country": "India",
}
DUPLICATE = {
    **ADDRESS,
    "line1": "  10 MARINA  Road ",
    "line2": "Apartment  2 ",
    "city": "CHENNAI",
    "state": "tamil nadu",
    "postal_code": "600 001",
    "country": "IN",
    "label": "Office",
    "is_default": True,
}


def make_customer(suffix):
    return User.objects.create_user(
        username=f"address-{suffix}", email=f"address-{suffix}@example.test",
        password="SyntheticPassword!238", role=User.Role.CUSTOMER,
    )


def call_client(user):
    client = APIClient()
    client.force_authenticate(user=user)
    return client


class AddressValidationTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = make_customer("owner")
        cls.other = make_customer("other")
        cls.admin = User.objects.create_user(
            username="address-admin", email="address-admin@example.test",
            password="SyntheticPassword!238", role=User.Role.ADMIN,
        )

    def test_normalized_duplicate_rejected_but_other_customer_allowed(self):
        client = call_client(self.owner)
        first = client.post("/api/auth/addresses/", ADDRESS, format="json")
        self.assertEqual(first.status_code, 201, first.data)
        duplicate = client.post("/api/auth/addresses/", DUPLICATE, format="json")
        self.assertEqual(duplicate.status_code, 400)
        self.assertIn("already saved", str(duplicate.data["detail"]))
        self.assertEqual(UserAddress.objects.filter(user=self.owner).count(), 1)
        self.assertNotIn("identity_hash", first.data)
        self.assertEqual(call_client(self.other).post("/api/auth/addresses/", DUPLICATE, format="json").status_code, 201)
        self.assertEqual(call_client(self.other).get(f"/api/auth/addresses/{first.data['id']}/").status_code, 404)

    def test_update_duplicate_and_direct_unique_constraint(self):
        client = call_client(self.owner)
        one = UserAddress.objects.create(user=self.owner, **ADDRESS)
        two = UserAddress.objects.create(user=self.owner, **{**ADDRESS, "line1": "20 Marina Road"})
        self.assertEqual(client.patch(f"/api/auth/addresses/{two.pk}/", {"line1": ADDRESS["line1"]}, format="json").status_code, 400)
        self.assertEqual(client.patch(f"/api/auth/addresses/{one.pk}/", {"label": "Office"}, format="json").status_code, 200)
        with self.assertRaises(IntegrityError), transaction.atomic():
            UserAddress.objects.create(user=self.owner, **DUPLICATE)

    def test_legacy_duplicate_rows_preserved_but_list_deduplicates(self):
        one = UserAddress.objects.create(user=self.owner, **ADDRESS)
        # Simulate a historical duplicate left with a nullable fingerprint.
        legacy = UserAddress(user=self.owner, **DUPLICATE)
        UserAddress.objects.bulk_create([legacy])
        client = call_client(self.owner)
        existing = client.get("/api/auth/addresses/")
        self.assertEqual(existing.data["count"], 1)
        self.assertEqual(UserAddress.objects.filter(user=self.owner).count(), 2)
        self.assertEqual(client.get(f"/api/auth/addresses/{legacy.pk}/").status_code, 200)
        self.assertEqual(client.delete(f"/api/auth/addresses/{one.pk}/").status_code, 204)
        self.assertEqual(client.get("/api/auth/addresses/").data["count"], 1)
        self.assertEqual(client.post("/api/auth/addresses/", ADDRESS, format="json").status_code, 400)

    def test_postal_lookup_has_bounded_unambiguous_office_choices(self):
        response = call_client(self.owner).get("/api/auth/address-localities/?q=Chennai")
        self.assertEqual(response.status_code, 200)
        results = response.data["results"]
        self.assertTrue(results)
        self.assertLessEqual(len(results), 15)
        self.assertTrue(any(row["locality"] == "Chennai G.P.O." and row["postal_code"] == "600001" for row in results))
        self.assertGreater(len({row["postal_code"] for row in results}), 1)
        self.assertTrue(all(row["country"] == "India" for row in results))
        self.assertEqual(len(results), len({tuple(row.values()) for row in results}))
        pin = call_client(self.owner).get("/api/auth/address-localities/?q=600001")
        self.assertTrue(pin.data["results"])
        self.assertTrue(all(row["postal_code"] == "600001" for row in pin.data["results"]))
        self.assertTrue(pin.data["manual_entry_allowed"])
        self.assertEqual(call_client(self.owner).get("/api/auth/address-localities/?q=xxzxynotaplace").data["results"], [])
        self.assertEqual(call_client(self.owner).get("/api/auth/address-localities/?q=" + "a" * 81).status_code, 400)
        self.assertEqual(APIClient().get("/api/auth/address-localities/?q=Chennai").status_code, 403)
        self.assertEqual(call_client(self.admin).get("/api/auth/address-localities/?q=Chennai").status_code, 403)
        with patch("accounts.views.lookup_localities", side_effect=OSError):
            unavailable = call_client(self.owner).get("/api/auth/address-localities/?q=Chennai")
            self.assertEqual(unavailable.status_code, 200)
            self.assertFalse(unavailable.data["lookup_available"])
            self.assertTrue(unavailable.data["manual_entry_allowed"])


class AddressConcurrencyTests(TransactionTestCase):
    def test_parallel_address_create_returns_one_success_one_friendly_duplicate(self):
        if connection.vendor != "postgresql":
            self.skipTest("Row-lock concurrency requires PostgreSQL.")
        owner = make_customer("parallel")
        barrier = Barrier(2)

        def create_address(payload):
            close_old_connections()
            try:
                user = User.objects.get(pk=owner.pk)
                barrier.wait(timeout=10)
                response = call_client(user).post("/api/auth/addresses/", payload, format="json")
                return response.status_code, response.data
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as pool:
            outcomes = list(pool.map(create_address, (ADDRESS, DUPLICATE)))
        self.assertEqual(sorted(status for status, _ in outcomes), [201, 400])
        self.assertIn("already saved", str(next(data for status, data in outcomes if status == 400)["detail"]))
        self.assertEqual(UserAddress.objects.filter(user=owner).count(), 1)
