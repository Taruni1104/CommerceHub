# CommerceHub data flow

This is the flow implemented in the reviewed source, rather than a proposed architecture. The diagram deliberately shows the remaining stock-consumption gap.

![Checkout and payment data flow](diagrams/data-flow.svg)

## Customer paths

1. **Browse:** the customer fetches the active catalogue and applies search, price/category filters, ordering and pagination. The API returns serialized records.
2. **Cart:** an authenticated customer adds or updates their own cart item. The server checks the product's active status and available inventory, then calculates totals using the catalogue price. Coupons are validated against date, minimum order value and usage count. Taxes and shipping are zero in the current prototype.
3. **Checkout:** the customer provides a key and address IDs. The service checks ownership, locks that customer's cart and validates the key and contents. Prices are recalculated. The order, stock reservations, snapshots, coupon usage and status history are persisted within an atomic operation. A failure during creation rolls back the transaction.
4. **Payment:** the simulated payment records a transaction reference and one payment per order. Processing locks the payment row and uses a unique event identifier to prevent the same event being processed repeatedly. On success, the order is confirmed; on failure, active stock reservations are released. The current implementation does not consume the successful reservation. Repeated, conflicting events need further testing.
5. **Order history:** the customer sees their own order records and snapshot values; an admin can view permitted reports. Ordinary customer cancellation is rejected after dispatch.

## Administrative paths

| Action | Backend operation | Result |
| -- | -- | -- |
| Update products or categories | DRF model serializers and permission checks | Valid catalogue changes; product deactivation preserves history. |
| Adjust inventory | Inventory service locks the row and validates the resulting on-hand quantity | Adjusted stock and movement audit record. |
| Change order status | Order service locks the order and checks the allowed transition table | Status update and history with actor/reason. |
| Dashboard/report | Read selectors use ORM aggregation | Database-backed totals, customer/order history and CSV export. |

## Transaction boundaries

The service-layer `@transaction.atomic` keeps multi-model writes together. The inventory row lock coordinates reservations and adjustments for a product. The order status and payment handlers lock their respective rows. Unique checkout, reservation, payment, event and refund identifiers support replay handling. The limit of this design is that the coupon-usage count is not locked across different carts; a parallel final-use scenario needs correction and retest.

## Data movement and retention

- User input is validated at the API and service boundary. The client never decides authoritative prices.
- Catalogue updates do not overwrite order item or address snapshots.
- Inventory movement records include actor, quantity change, previous/resulting stock and reason.
- Payment event records retain the supplied simulated event payload. Real integrations should verify the signed provider payload, minimize sensitive fields and process retries idempotently.
- Media/static files are served from local Compose volumes; production persistence and backup have not been verified.
