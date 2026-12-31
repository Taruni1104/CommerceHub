# CommerceHub Testing

## Test database

PostgreSQL is mandatory. Tests create isolated `test_commercehub` database and destroy it.

## Run

```powershell
docker run -d --rm --name pgtest -e POSTGRES_DB=commercehub -e POSTGRES_USER=commercehub -e POSTGRES_PASSWORD=commercehub -p 5434:5432 postgres:16
$env:POSTGRES_HOST="127.0.0.1"; $env:POSTGRES_PORT="5434"; $env:POSTGRES_DB="commercehub"; $env:POSTGRES_USER="commercehub"; $env:POSTGRES_PASSWORD="commercehub"
python manage.py test -v 2
```

## Actual results

- Final full suite: 49 tests passed, 0 failed, 0 skipped.
- Catalog N+1 test: 7 catalog tests passed.
- Real concurrent final-unit test uses two Python threads and PostgreSQL.
- Test database teardown is verified.

## Coverage

Authentication, address isolation, catalog constraints/search/filter/sort/pagination, cart calculation/coupon, inventory concurrency/release/expiry/adjustment, checkout snapshots/idempotency/rollback/cancellation, payment callback/refund, dashboard/report/CSV, critical API contracts.
