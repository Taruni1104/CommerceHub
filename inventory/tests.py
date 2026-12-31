import threading
from decimal import Decimal
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.db import close_old_connections, connection
from django.test import TransactionTestCase
from django.utils import timezone
from rest_framework.test import APIClient, APITestCase

from catalog.models import Category, Product
from common.exceptions import InsufficientStockError

from .models import Inventory, InventoryMovement, StockReservation
from .services import adjust_stock, expire_stock_reservations, release_stock, reserve_stock

User = get_user_model()


class InventoryConcurrencyTests(TransactionTestCase):
    reset_sequences = True

    def setUp(self):
        self.category = Category.objects.create(name="Inventory", slug="inventory")
        self.product = Product.objects.create(
            name="Final Unit",
            sku="FINAL-1",
            category=self.category,
            price=Decimal("10.00"),
        )
        self.inventory = Inventory.objects.create(product=self.product, on_hand=1)
        self.actor = User.objects.create_user(
            username="inventoryactor",
            email="inventoryactor@example.com",
            password="StrongPass!123",
        )

    def test_final_unit_concurrent_reservations_only_one_succeeds(self):
        barrier = threading.Barrier(2)
        results = []
        errors = []

        def reserve(key):
            close_old_connections()
            barrier.wait()
            try:
                reserve_stock(
                    product=self.product,
                    quantity=1,
                    reservation_key=key,
                    user=self.actor,
                )
                results.append(key)
            except InsufficientStockError:
                errors.append(key)
            finally:
                connection.close()

        threads = [
            threading.Thread(target=reserve, args=("concurrent-a",)),
            threading.Thread(target=reserve, args=("concurrent-b",)),
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()

        self.assertEqual(len(results), 1)
        self.assertEqual(len(errors), 1)
        self.inventory.refresh_from_db()
        self.assertEqual(self.inventory.on_hand, 1)
        self.assertEqual(self.inventory.reserved, 1)
        self.assertEqual(self.inventory.available, 0)

    def test_release_is_exactly_once_and_repeated_release_does_not_increase_stock(self):
        reservation = reserve_stock(
            product=self.product,
            quantity=1,
            reservation_key="release-once",
            user=self.actor,
        )
        self.assertTrue(release_stock(reservation))
        self.assertFalse(release_stock(reservation))
        self.inventory.refresh_from_db()
        self.assertEqual(self.inventory.reserved, 0)
        self.assertEqual(self.inventory.available, 1)

    def test_expired_reservation_releases_stock_once(self):
        reservation = reserve_stock(
            product=self.product,
            quantity=1,
            reservation_key="expire-once",
            user=self.actor,
        )
        StockReservation.objects.filter(pk=reservation.pk).update(
            expires_at=timezone.now() - timedelta(seconds=1)
        )
        expired = expire_stock_reservations()
        self.assertEqual(expired, 1)
        self.assertEqual(expire_stock_reservations(), 0)
        self.inventory.refresh_from_db()
        self.assertEqual(self.inventory.reserved, 0)
        self.assertEqual(self.inventory.available, 1)

    def test_adjustment_during_reservation_cannot_make_reserved_exceed_on_hand(self):
        reserve_stock(
            product=self.product,
            quantity=1,
            reservation_key="adjust-reserved",
            user=self.actor,
        )
        with self.assertRaises(ValueError):
            adjust_stock(
                product=self.product,
                quantity_change=-1,
                reason="Invalid adjustment",
                actor=self.actor,
            )
        self.inventory.refresh_from_db()
        self.assertEqual(self.inventory.on_hand, 1)
        self.assertEqual(self.inventory.reserved, 1)
        self.assertEqual(InventoryMovement.objects.count(), 0)

    def test_adjustment_records_actor_reason_and_previous_resulting_stock(self):
        inventory = adjust_stock(
            product=self.product,
            quantity_change=4,
            reason="Supplier delivery",
            actor=self.actor,
        )
        movement = InventoryMovement.objects.get(inventory=inventory)
        self.assertEqual(movement.actor, self.actor)
        self.assertEqual(movement.reason, "Supplier delivery")
        self.assertEqual(movement.previous_on_hand, 1)
        self.assertEqual(movement.resulting_on_hand, 5)
        self.assertEqual(movement.quantity_change, 4)


class InventoryAPITests(APITestCase):
    def setUp(self):
        category = Category.objects.create(name="API Inventory", slug="api-inventory")
        self.product = Product.objects.create(
            name="API Product",
            sku="API-INV-1",
            category=category,
            price=Decimal("10.00"),
        )
        Inventory.objects.create(product=self.product, on_hand=1)
        self.admin = User.objects.create_user(
            username="inventoryadmin",
            email="inventoryadmin@example.com",
            password="StrongPass!123",
            role=User.Role.ADMIN,
        )
        self.customer = User.objects.create_user(
            username="inventorycustomer",
            email="inventorycustomer@example.com",
            password="StrongPass!123",
        )
        self.client = APIClient()

    def test_admin_can_adjust_stock_and_movement_is_recorded(self):
        self.client.force_authenticate(user=self.admin)
        response = self.client.post(
            "/api/admin/inventory/adjust/",
            {"product": self.product.id, "quantity_change": 3, "reason": "Delivery"},
            format="json",
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["on_hand"], 4)
        self.assertEqual(InventoryMovement.objects.count(), 1)

    def test_customer_cannot_adjust_stock(self):
        self.client.force_authenticate(user=self.customer)
        response = self.client.post(
            "/api/admin/inventory/adjust/",
            {"product": self.product.id, "quantity_change": 3, "reason": "Delivery"},
            format="json",
        )
        self.assertEqual(response.status_code, 403)

    def test_admin_can_reserve_stock_with_idempotency_key(self):
        self.client.force_authenticate(user=self.admin)
        response = self.client.post(
            "/api/admin/inventory/reserve/",
            {
                "product": self.product.id,
                "quantity": 1,
                "reservation_key": "api-reserve-key",
            },
            format="json",
        )
        self.assertEqual(response.status_code, 201)
        inventory = Inventory.objects.get(product=self.product)
        self.assertEqual(inventory.reserved, 1)
        self.assertEqual(inventory.available, 0)
