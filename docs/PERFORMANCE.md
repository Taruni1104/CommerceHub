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

## Actual PostgreSQL EXPLAIN ANALYZE findings

Dataset: PostgreSQL 16.13, 1,000 products/categories/inventory/orders/payments, all 1,000 orders/payments belonged to one customer, all 1,000 inventory rows had available stock 5.

- Product listing active products ordered by name: planner sequentially scanned 1,000 products, joined 10 categories, top-N sorted 20 rows. Actual execution 4.161 ms.
- Product filtering active+price 10–70+category slug: planner used `cat_prod_active_price_idx`, read 160 rows, filtered 140 category mismatches, then category PK index. Actual execution 1.226 ms.
- Inventory availability `on_hand-reserved <=5`: planner sequential scanned 1,000 inventory rows and joined products. Actual execution 5.067 ms.
- Customer order history user filter + created_at DESC limit20: planner used FK index `orders_order_user_id_e9b59eb1`, scanned 1,000 rows, sorted top-N. Actual execution 2.019 ms.
- Dashboard metrics combined query: 7 init plans sequential scanned users/products/orders/payments/inventory; cancelled status used `order_status_created_idx`. Actual execution 7.937 ms.
- Daily sales report status succeeded + date_trunc day: sequential scanned 1,000 payments and sorted 1,000 rows. Actual execution 13.335 ms.

## Actual recommended indexes

- Composite `(active, category_id, price)` would support category+price filtering more directly than active/price then category filter.
- Expression index `(on_hand - reserved)` would support available-stock filters without sequential expression scan.
- Composite `(user_id, created_at DESC)` already exists as `order_user_created_idx`; at 1,000 rows all one customer planner chose FK index and sorted, but composite remains the intended larger-data index.
- `(status, created_at)` partial/covering index for succeeded payments would support sales report and revenue status filtering. Existing payment status has no index.
- Low-stock expression index `(on_hand - reserved - low_stock_threshold)` or partial index would support dashboard low-stock count.
