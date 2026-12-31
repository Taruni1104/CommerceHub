# CommerceHub Performance Audit

## Current query optimization

- Product list/detail uses `select_related("category")`.
- Product list/detail prefetches images with a stable sort order.
- Category list prefetches active children.
- Order list/detail prefetches items/status history.
- Payment list/detail uses `select_related("order")`.
- Inventory list uses `select_related("product")`.
- Inventory movements use `select_related("inventory__product", "actor")`.
- Product list pagination is enabled by DRF.
- Database indexes exist for active/category, active/name, active/price, order user/date, order status/date, reservation status/expiry, and inventory movement date.

## N+1 correction

Product list serialization previously used the full `CategorySerializer`, whose children field could query children per product row. Product list category detail now uses `ShallowCategorySerializer`, avoiding children queries. Category detail/list still uses full category children data.

## Query-count verification

- A PostgreSQL test creates 20 products and asserts product-list API query count is at most 4.
- The test covers pagination, category select, image prefetch, and shallow category serialization.
- Exact query count may vary with Django/DRF versions, so the test uses a bounded maximum.

## Remaining performance work

- Run `EXPLAIN ANALYZE` on report aggregations with representative data.
- Add report indexes only after query plans justify them.
- Add query-count tests for order detail and dashboard.
- Benchmark thousands of products on PostgreSQL.
