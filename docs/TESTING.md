# CommerceHub QA and test evidence

The [QA workbook](CommerceHub_Test_Cases.xlsx) contains one row per existing automated method (49) and a separate sheet of exploratory and gap scenarios (18). The automatic cases link back to their exact source methods. A gap is a static review finding, not a falsely reported failed execution. A not-run case has not been independently executed; a blocked case needs a missing prerequisite.

## Independent test execution

31 December 2026; source commit `0f2861dfdb3137ba947d8e3ff305be3319bb93b4`.

| Environment | Result |
| --- | --- |
| Python | 3.12.16 |
| Django | 5.2.10 |
| Database | PostgreSQL 16.2, isolated local test database |
| Command | `python manage.py test -v 2 --noinput` |
| Test cases | 49 |
| Passed / failed / skipped | 49 / 0 / 0 |
| Runtime | 16.909 seconds |
| Teardown | Test database created, migrated and destroyed; system check clear |

The isolated run set `DJANGO_DEBUG=true`, `POSTGRES_HOST=127.0.0.1`, a dedicated PostgreSQL port, `POSTGRES_USER=commercehub`, `POSTGRES_DB=commercehub`, and `POSTGRES_CONN_MAX_AGE=0`. The tests use synthetic fixture data. Docker was unavailable during this rerun, so the Compose deployment was not reverified.

## Reproduce from a clean environment

Install requirements into a virtual environment and start a disposable PostgreSQL instance. One possible local Docker-based test database setup (PowerShell):

```powershell
docker run -d --rm --name commercehub-test-db -e POSTGRES_DB=commercehub -e POSTGRES_USER=commercehub -e POSTGRES_PASSWORD=local-test-only -p 5434:5432 postgres:16
$env:DJANGO_DEBUG="true"
$env:POSTGRES_HOST="127.0.0.1"
$env:POSTGRES_PORT="5434"
$env:POSTGRES_DB="commercehub"
$env:POSTGRES_USER="commercehub"
$env:POSTGRES_PASSWORD="local-test-only"
$env:POSTGRES_CONN_MAX_AGE="0"
python manage.py test -v 2 --noinput
docker stop commercehub-test-db
```

The local test account must be able to create the test database. Never point this command at a production database. The credential shown is disposable synthetic example data, not a real deployment secret.

## Reading the results

The real PostgreSQL thread test verifies the final unit reservation: exactly one thread reserves it, while the other gets insufficient stock. Separate tests check rollback, snapshot integrity, payment-event deduplication, address isolation, invalid transitions and admin-only access. The full concurrent checkout API, concurrent coupon limit, manual browser and public deployment tests are not established by this result. See the exploratory sheet and [review findings](PROJECT-AUDIT.md) for remaining work.

## Additional local probes (separate from the 49-test suite)

| Probe | Result | Observed |
| --- | --- | --- |
| Paid final unit and expiry | Fail | Confirmed order left stock on-hand 1 / reserved 1. Explicit expiry at a future time restored available stock to 1, allowing resale. |
| Unsigned anonymous simulated callback | Fail | HTTP 200 and event processed despite no authentication/signature. |
| Authenticated checkout without Cart row | Fail | HTTP 500 with Cart.DoesNotExist; should be controlled 4xx. |
| Local page/API smoke | Pass | Customer, admin UI, health, schema, Swagger and products each 200; Django admin 302 login redirect. |
| Anonymous dashboard | Pass | HTTP 403. |

These were executed using a local DRF HTTP test client and synthetic data, not browser interaction or a public deployment. No production data was written.
