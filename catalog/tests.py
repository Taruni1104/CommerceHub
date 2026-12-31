from decimal import Decimal

from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.test import TestCase
from rest_framework.test import APIClient, APITestCase

from .models import Category, Product

User = get_user_model()


class CatalogModelTests(TestCase):
    def setUp(self):
        self.category = Category.objects.create(name="Books", slug="books")

    def test_unique_sku_and_nonnegative_price_constraints(self):
        Product.objects.create(
            name="First",
            sku="SKU-1",
            category=self.category,
            price=Decimal("10.00"),
        )
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Product.objects.create(
                    name="Duplicate",
                    sku="SKU-1",
                    category=self.category,
                    price=Decimal("20.00"),
                )
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Product.objects.create(
                    name="Negative",
                    sku="SKU-2",
                    category=self.category,
                    price=Decimal("-1.00"),
                )


class CatalogAPITests(APITestCase):
    def setUp(self):
        self.client = APIClient()
        self.category = Category.objects.create(name="Books", slug="books")
        self.other_category = Category.objects.create(name="Games", slug="games")
        self.first = Product.objects.create(
            name="Alpha Book",
            description="A useful guide",
            sku="BOOK-1",
            category=self.category,
            price=Decimal("15.00"),
        )
        self.second = Product.objects.create(
            name="Beta Game",
            description="A strategy game",
            sku="GAME-1",
            category=self.other_category,
            price=Decimal("30.00"),
        )
        self.inactive = Product.objects.create(
            name="Hidden Product",
            sku="HIDDEN-1",
            category=self.category,
            price=Decimal("5.00"),
            active=False,
        )
        self.admin = User.objects.create_user(
            username="catalogadmin",
            email="catalogadmin@example.com",
            password="StrongPass!123",
            role=User.Role.ADMIN,
        )

    def test_customer_product_list_search_filter_pagination(self):
        response = self.client.get(
            "/api/products/",
            {"search": "guide", "category": "books", "min_price": "10", "max_price": "20"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual([item["sku"] for item in response.data["results"]], ["BOOK-1"])
        self.assertNotIn("HIDDEN-1", [item["sku"] for item in response.data["results"]])

    def test_product_sorting_and_pagination(self):
        response = self.client.get("/api/products/", {"ordering": "-price", "page": 1})
        self.assertEqual(response.status_code, 200)
        self.assertEqual([item["sku"] for item in response.data["results"]], ["GAME-1", "BOOK-1"])

    def test_customer_cannot_create_product(self):
        customer = User.objects.create_user(
            username="catalogcustomer",
            email="catalogcustomer@example.com",
            password="StrongPass!123",
        )
        self.client.force_authenticate(user=customer)
        response = self.client.post(
            "/api/products/",
            {
                "name": "Forbidden",
                "sku": "FORBIDDEN-1",
                "category": self.category.id,
                "price": "10.00",
            },
            format="json",
        )
        self.assertEqual(response.status_code, 403)

    def test_admin_can_create_and_deactivate_product(self):
        self.client.force_authenticate(user=self.admin)
        create_response = self.client.post(
            "/api/products/",
            {
                "name": "Created",
                "description": "Created by admin",
                "sku": "CREATED-1",
                "category": self.category.id,
                "price": "12.50",
                "active": True,
            },
            format="json",
        )
        self.assertEqual(create_response.status_code, 201)
        product = Product.objects.get(sku="CREATED-1")
        delete_response = self.client.delete(f"/api/products/{product.id}/")
        self.assertEqual(delete_response.status_code, 204)
        product.refresh_from_db()
        self.assertFalse(product.active)

    def test_admin_can_create_subcategory(self):
        self.client.force_authenticate(user=self.admin)
        response = self.client.post(
            "/api/categories/",
            {"name": "Programming", "slug": "programming", "parent": self.category.id, "active": True},
            format="json",
        )
        self.assertEqual(response.status_code, 201)
        self.assertEqual(Category.objects.get(slug="programming").parent, self.category)

    def test_product_list_query_count_does_not_scale_with_rows(self):
        for index in range(20):
            Product.objects.create(
                name=f"Query Product {index}",
                sku=f"QUERY-{index}",
                category=self.category,
                price=Decimal("10.00"),
            )
        self.client.force_authenticate(user=self.admin)
        with CaptureQueriesContext(connection) as queries:
            response = self.client.get("/api/products/?page=1")
        self.assertEqual(response.status_code, 200)
        self.assertLessEqual(len(queries), 4)
