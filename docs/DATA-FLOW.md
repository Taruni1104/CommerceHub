# CommerceHub data flow

This is the flow implemented in the reviewed source, rather than a proposed architecture. The diagram now includes the corrected payment and expiry lifecycle.

![Checkout and payment data flow](diagrams/data-flow.svg)

## Customer paths

1. **Browse:** the customer fetches the active catalogue and applies search, price/category filters, ordering and pagination. The API returns serialized records.
2. **Cart:** an authenticated customer adds or updates their own cart item. The server checks the product's active status and available inventory, then calculates totals using the catalogue price. Coupons are validated against date, minimum order value and usage count. Taxes and shipping are zero in the current prototype.
3. **Checkout:** the customer provides a key and address IDs. The service checks ownership, locks that customer's cart and validates the key and contents. Prices are recalculated. The order, stock reservations, snapshots, coupon usage and status history are persisted within an atomic operation. The checkout locks the cart and shared coupon and locks products in deterministic order. The cart is cleared after successful order creation. A failure during creation rolls back the transaction.
4. **Payment:** the simulated payment records a transaction reference and one payment per order. Processing locks the order then payment, and uses a unique event identifier for replay protection. Success consumes reservations, decreases both on-hand and reserved quantities, records stock movements, then confirms the order. Failure releases active reservations. Expiry releases reservations on pending orders and prevents late success. Conflicting repeated events are rejected. The external mock webhook requires a configured secret and valid HMAC-SHA256 signature over the raw body; the authenticated simulation endpoint stays limited to the customer's own order.
5. **Order history:** the customer sees their own order records and snapshot values; an admin can view permitted reports. Ordinary customer cancellation is rejected after dispatch and for paid orders; admins use the full simulated refund path. Physical restocking is separate.

## Administrative paths

| Action | Backend operation | Result |
| -- | -- | -- |
| Update products or categories | DRF model serializers and permission checks | Valid catalogue changes; product deactivation preserves history. |
| Adjust inventory | Inventory service locks the row and validates the resulting on-hand quantity | Adjusted stock and movement audit record. |
| Change order status | Order service locks the order and checks the allowed transition table | Status update and history with actor/reason. |
| Customer and coupon management | Admin-only permissions, validated serializers and scoped customer queryset | Customer activation/deactivation and coupon creation/deactivation; no customer role escalation. |
| Dashboard/report | Read selectors use ORM aggregation | Database-backed totals, customer/order history and CSV export. |

## Transaction boundaries

The service-layer `@transaction.atomic` keeps multi-model writes together. The inventory row lock coordinates reservations and adjustments for a product. The order status and payment handlers lock their respective rows. A shared coupon lock serializes usage checks across carts. Unique checkout, reservation, payment, event and refund identifiers support replay handling. The 100-character checkout key is hashed into a 64-character reservation key. Real PostgreSQL concurrent final-unit and coupon-limit tests passed.

## Data movement and retention

- User input is validated at the API and service boundary. The client never decides authoritative prices.
- Catalogue updates do not overwrite order item or address snapshots.
- Inventory movement records include actor, quantity change, previous/resulting stock and reason.
- Payment event records retain the supplied simulated event payload. The mock gateway verifies its own configured HMAC secret. Real integrations should verify the signed provider payload, minimize sensitive fields and process retries idempotently.
- Media/static files are served from local Compose volumes; WhiteNoise also serves collected static in the app container. Production media persistence and backup have not been verified.
