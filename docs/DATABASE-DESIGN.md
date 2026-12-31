# CommerceHub Database Design

## Relationships

- User 1→1 Profile; User 1→many Address; User role field.
- Category self FK parent; Category 1→many Product.
- Product 1→1 Inventory; Product 1→many ProductImage/CartItem/OrderItem/Reservation.
- Cart 1→1 User; Cart 1→many CartItem; Cart optional Coupon.
- Coupon 1→many CouponUsage; CouponUsage requires Order and User.
- Order many→1 User; Order 1→many OrderItem/StatusHistory/Reservation/CouponUsage.
- Payment 1→1 Order; Payment 1→many Event/Refund.
- InventoryMovement many→1 Inventory/Actor.

## Constraints

- Unique SKU, email, category slug, order number, idempotency key, payment transaction reference/idempotency key, event identifier, refund reference.
- Non-negative product price/order total/order item price/final total/payment amount.
- Positive cart item quantity/order item quantity/reservation quantity/refund amount.
- Reserved stock <= on-hand.
- Percentage discount <=100.
- Cart item unique cart/product.
- Coupon usage unique coupon/order.

## ER diagram

```text
User --1:1-- Profile
User --1:N-- Address
User --1:1-- Cart --1:N-- CartItem --N:1-- Product
Category --1:N-- Product --1:1-- Inventory
Product --1:N-- ProductImage
Product --1:N-- StockReservation
Coupon --1:N-- CouponUsage --N:1-- Order
User --1:N-- Order --1:N-- OrderItem
Order --1:N-- OrderStatusHistory
Order --1:1-- Payment --1:N-- PaymentEvent
Payment --1:N-- Refund
```

## Visual ER diagram

![CommerceHub logical database relationships](diagrams/database-er.svg)

This logical diagram shows business model relationships, not Django's generated permission/session tables. Some foreign keys are nullable (for example a standalone stock reservation's user/order and a payment event's payment while an event is created). The textual summary and diagram are useful together; model definitions and migrations remain the authoritative schema.
