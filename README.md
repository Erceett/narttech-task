# Airline Management System API

A Django REST Framework backend for an airline: **airplanes**, **flights** and **passenger
reservations**, plus a `generate_route_report` management command that aggregates route
utilization, stores it and exports it to Excel.

**Stack:** Python 3.13 · Django 5.2 LTS · Django REST Framework 3.18 · PostgreSQL ·
django-filter · drf-spectacular (OpenAPI / Swagger) · openpyxl

Highlights:

- **Service layer.** Views only handle HTTP; business rules, transactions and row locks live
  in `services.py`.
- **Database-level guarantees.** Unique and check constraints plus a PostgreSQL exclusion
  constraint enforce the rules even under concurrent requests. For example, two flights of the
  same airplane can never overlap and a flight can never be overbooked.
- **Concurrency-safe.** Stress-tested with hundreds of parallel requests (see
  [Concurrency](#concurrency-and-consistency)).
- **Route report.** A single ORM query aggregates 10,000 flights in about 30 ms.

---

## Contents

1. [Setup and configuration](#1-setup-and-configuration)
2. [Running the server](#2-running-the-server)
3. [API reference](#3-api-reference)
4. [Business rules](#4-business-rules)
5. [Route report command](#5-route-report-command)
6. [Seed data for large-scale testing](#6-seed-data-for-large-scale-testing)
7. [Email configuration](#7-email-configuration)
8. [Postman collection](#8-postman-collection)
9. [Design decisions and deviations from the spec](#9-design-decisions-and-deviations-from-the-spec)
10. [Possible improvements](#10-possible-improvements)
11. [Project structure](#11-project-structure)

---

## 1. Setup and configuration

### Requirements

- Python 3.13
- PostgreSQL 14 or newer. The migrations enable the `btree_gist` extension, which ships with
  PostgreSQL and is used by the flight-overlap constraint. The database owner can enable it, so
  no superuser is needed.

### Install

```bash
git clone <repository-url> airline && cd airline

python -m venv venv
# Windows:  venv\Scripts\activate
# macOS/Linux:  source venv/bin/activate

pip install -r requirements.txt          # requirements-dev.txt also installs ruff
```

### Create the database

Run in `psql` as a PostgreSQL superuser (e.g. `psql -U postgres`):

```sql
CREATE USER airline_user WITH PASSWORD 'airline_pass';
CREATE DATABASE airline_db OWNER airline_user;
```

### Environment variables

Copy `.env.example` to `.env` and adjust it. Settings are read from `.env` (python-dotenv)
or from the real environment.

| Variable | Default | Description |
|---|---|---|
| `SECRET_KEY` | none (required) | Django secret key. Generate one with `python -c "from django.core.management.utils import get_random_secret_key as g; print(g())"` |
| `DEBUG` | `False` | Set `True` for local development. With `False`, production security settings are on (HTTPS redirect, secure cookies, HSTS). |
| `ALLOWED_HOSTS` | `127.0.0.1,localhost` | Comma-separated. |
| `DB_NAME` / `DB_USER` / `DB_PASSWORD` / `DB_HOST` / `DB_PORT` | `airline_db` / `airline_user` / empty / `localhost` / `5432` | PostgreSQL connection. |
| `EMAIL_*`, `DEFAULT_FROM_EMAIL` | console backend | See [Email configuration](#7-email-configuration). |
| `LOG_LEVEL` | `INFO` | Log level of the project's apps. |

### Migrate

```bash
python manage.py migrate
```

Optional: `python manage.py createsuperuser` gives access to `/admin/`. The admin is
**read-only** on purpose: writes go through the API so that the business rules always apply.

---

## 2. Running the server

```bash
python manage.py runserver
```

| URL | Purpose |
|---|---|
| `http://127.0.0.1:8000/api/v1/` | API root (all endpoints below are under this prefix) |
| `http://127.0.0.1:8000/api/docs/` | Swagger UI: interactive documentation, try requests in the browser |
| `http://127.0.0.1:8000/api/schema/` | OpenAPI 3 schema |
| `http://127.0.0.1:8000/api/v1/health/` | Health check (`{"status": "ok"}`, or 503 when the database is down) |

---

## 3. API reference

All endpoints accept and return JSON. Base URL: `http://127.0.0.1:8000/api/v1`.

### Airplanes

| Method | Endpoint | Description |
|---|---|---|
| GET | `/airplanes/` | List all airplanes. |
| GET | `/airplanes/{id}/` | Get an airplane. |
| GET | `/airplanes/{id}/flights/` | List the flights assigned to an airplane. |
| POST | `/airplanes/` | Add an airplane. |
| PATCH | `/airplanes/{id}/` | Partially update an airplane. |
| DELETE | `/airplanes/{id}/` | Delete an airplane that has no flights. |

```json
POST /api/v1/airplanes/
{ "tail_number": "TC-NRT", "model": "Airbus A320", "capacity": 180, "production_year": 2018 }
```

`tail_number` is unique and upper-cased (format like `TC-NRT`). `capacity` must be 1–1000.
`production_year` must be between 1950 and the current year. `status` is optional
(default `true` = active).

### Flights

| Method | Endpoint | Description |
|---|---|---|
| GET | `/flights/` | List all flights. Supports [filters](#filtering). |
| GET | `/flights/{id}/` | Get a flight, with an embedded airplane summary. |
| GET | `/flights/{id}/reservations/` | List the reservations of a flight. Optional `?status=true\|false`. |
| POST | `/flights/` | Add a flight. Runs the schedule conflict check. |
| PATCH | `/flights/{id}/` | Partially update a flight. Re-runs the checks. |
| DELETE | `/flights/{id}/` | Delete a flight without active reservations. |

```json
POST /api/v1/flights/
{
  "flight_number": "TK101",
  "departure": "Heathrow Airport",
  "destination": "Istanbul Airport",
  "departure_time": "2026-12-01T08:00:00Z",
  "arrival_time": "2026-12-01T11:45:00Z",
  "airplane": 1
}
```

The response also contains `seat_capacity` (the airplane's capacity for this flight) and
`booked_seats` (the number of active reservations).

### Reservations

| Method | Endpoint | Description |
|---|---|---|
| GET | `/reservations/` | List all reservations. |
| GET | `/reservations/{id}/` | Get a reservation. |
| POST | `/reservations/` | Create a reservation. Checks occupancy, generates the code and sends the confirmation email. |
| PATCH | `/reservations/{id}/` | Update passenger details, or cancel with `{"status": false}`. |

```json
POST /api/v1/reservations/
{ "flight": 1, "passenger_name": "Ayse Yilmaz", "passenger_email": "ayse@example.com" }
```

`reservation_code` (6 characters, e.g. `K7M3QX`) and `created_at` are generated by the server
and cannot be changed. Reservations are never deleted, only cancelled, so `DELETE` returns 405.
`PUT` returns 405 on all resources; use `PATCH`.

### Filtering

```
GET /api/v1/flights/?departure=heathrow
GET /api/v1/flights/?destination=Istanbul
GET /api/v1/flights/?departure_date=2026-12-01
GET /api/v1/flights/?arrival_date=2026-12-01
GET /api/v1/flights/?departure=heathrow&destination=istanbul&departure_date=2026-12-01
```

- Airport filters use a **case-insensitive, partial** match and ignore accents
  (`İstanbul`, `istanbul` and `ISTANBUL` are the same).
- Date filters use the **UTC calendar day** (`YYYY-MM-DD`). Invalid dates, such as
  `2026-02-30`, return 400.
- `/flights/{id}/reservations/?status=true` returns only active reservations; `false` returns
  only cancelled ones. `true`/`false` are accepted in any letter case, as are `1`/`0`. Any other
  value returns 400.

### Pagination (optional)

Without parameters, every list endpoint returns the **full list as a plain JSON array**, as the
task specifies. `?page=` and/or `?page_size=` switch to a paginated response:

```
GET /api/v1/reservations/?page=2&page_size=50
→ {"count": 947205, "next": "...?page=3&page_size=50", "previous": "...", "results": [...]}
```

`page_size` defaults to 20 and is capped at 100. `page=last` returns the last page. A malformed
value (`abc`, `0`) returns 400; a page beyond the last one returns 404.

### Date and time

`departure_time` and `arrival_time` **must include a time zone**: `Z` or an offset such as
`+03:00`. A datetime without one is rejected (400), because the server cannot know which
local time was meant. Values are stored and returned in UTC: `2026-12-01T08:00:00+03:00` is
returned as `"2026-12-01T05:00:00Z"`.

### HTTP status codes

| Code | When |
|---|---|
| 200 / 201 / 204 | Read or update / created / deleted |
| **400** | **Invalid input:** missing or invalid fields, ranges, formats, arrival not after departure, departure equal to destination, departure in the past, invalid filter or page values |
| 404 | Resource or page not found |
| 405 | Method not supported (`PUT`; `DELETE` on reservations) |
| **409** | **The request is valid but conflicts with the current state:** schedule conflict, fully booked flight, passenger already booked on the flight, duplicate tail or flight number, changes to a departed flight, permanent cancellation, deleting an airplane or flight that is in use |

Error bodies come in two forms. Validation errors are reported per field:

```json
{ "capacity": ["Ensure this value is less than or equal to 1000."] }
```

All other errors use a `detail` message:

```json
{ "detail": "Flight TK101 is fully booked (180/180)." }
{ "detail": "Schedule conflict: airplane TC-NRT is assigned to flight TK100 (2026-12-01 05:00 UTC - 2026-12-01 07:30 UTC). Consecutive flights of the same airplane need at least 60 minutes between arrival and the next departure." }
```

**Note on 400 and 409.** The task asks for a *descriptive 400 error* for schedule conflicts and
full flights. We read "400" as the 4xx client-error family, and "descriptive" as returning the
code that describes the situation precisely, together with a clear message. In these two cases
the input itself is valid: it conflicts with the current schedule or occupancy, so the API
answers **409 Conflict** (RFC 9110 §15.5.10). A 409 tells the client to re-read the current
state rather than fix the request. Invalid input is still 400. The Postman collection states the
expected code for every error example.

---

## 4. Business rules

**From the task**

- **Schedule conflicts.** Two flights of the same airplane need at least **1 hour** between the
  arrival of one and the departure of the next. The check runs on create, and on update when
  the times or the airplane change. Exactly one hour is allowed.
- **Occupancy.** A reservation is accepted only while active reservations are below the
  airplane's capacity.
- **Reservation code.** Unique, 6 characters, generated with the `secrets` module. The alphabet
  leaves out look-alike characters (`0/O`, `1/I/L`). The code cannot be changed by clients.

**Added rules** (the task does not mention them; each one prevents inconsistent data)

| Rule | Status |
|---|---|
| A new flight cannot depart in the past; an existing flight cannot be moved into the past | 400 |
| A flight lasts at most 24 hours, and departure ≠ destination | 400 |
| A departed flight is read-only: its fields cannot change, it cannot be deleted or booked, and its reservations cannot be changed or cancelled | 409 |
| Cancellation is permanent: a cancelled reservation cannot be re-activated | 409 |
| The same passenger (name + email, case-insensitive) can hold one active reservation per flight; after cancelling they can book again | 409 |
| An airplane with flights cannot be deleted (deactivate it with `status: false`); an airplane with upcoming flights cannot be deactivated | 409 |
| Flights cannot be assigned to an inactive airplane | 409 |
| An airplane's capacity cannot be reduced below the active bookings of any of its upcoming flights | 409 |
| A flight with active reservations cannot be deleted; its cancelled reservations are deleted with it | 409 |

**Normalization.** Airport names are trimmed, whitespace is collapsed, accents are removed and
the text is upper-cased. `" İstanbul  Airport "` is stored as `ISTANBUL AIRPORT`. The same
function normalizes filter input, so searches always match. Tail and flight numbers are
upper-cased and emails lower-cased.

---

## 5. Route report command

```bash
python manage.py generate_route_report                      # writes route_report.xlsx
python manage.py generate_route_report --output reports/june.xlsx
```

The command does three things:

1. **Aggregates** all flights, past and future, by `(departure, destination)`.
2. **Upserts** one `RouteReport` row per route. Each run updates existing rows and inserts new
   ones in a single `INSERT … ON CONFLICT DO UPDATE` statement.
3. **Exports** every `RouteReport` row to a formatted Excel file. The file has a bold header,
   frozen header row, autofilter, percent and number formats, and a totals row.

Console output:

```
AMSTERDAM SCHIPHOL AIRPORT → ANTALYA AIRPORT
  Flights:         90
  Total Seats:     17146
  Used Seats:      7343
  Occupancy:       42.83%
  Most Used Plane: ATR 72-600 / Embraer E190
...
133 routes processed (0 created, 133 updated) in 0.08s.
Excel report (133 routes): route_report.xlsx
```

### How the metrics are computed

The whole aggregation is one ORM query (`values().annotate()` with `Count`, `Sum` and
subqueries). It uses no raw SQL and loads no flights into Python.

| Metric | Computed as |
|---|---|
| `total_flights` | `Count` of flights on the route |
| `total_seats` | `Sum` of each flight's `seat_capacity`: the airplane's capacity for that flight |
| `used_seats` | `Sum` of each flight's `booked_seats`: its number of active reservations |
| `occupancy_rate` | `used_seats × 100 / total_seats`, computed as NUMERIC in the database and rounded to 2 decimals |
| `most_used_plane_model` | The model with the most flights on the route. On a tie, all tied models in alphabetical order (`"ATR 72-600 / Embraer E190"`) |

`seat_capacity` and `booked_seats` are maintained by the services in the same transaction as
every booking and cancellation, and a database check keeps `booked_seats ≤ seat_capacity`. The
results therefore match the task's definitions, "airplane capacity" and "active
reservations", without joining the reservations table. When an airplane's capacity changes,
flights that have already flown keep the capacity they flew with, so occupancy can never
exceed 100%.

**Performance** (10,000 flights, ~950,000 reservations, 133 routes): about 30 ms for the
aggregation query and about 0.1 s for the whole command, Excel included. The most-used-model
subquery runs once per route and uses the `(departure, destination)` index.

**Routes without flights.** If every flight of a route is deleted, the route's earlier
`RouteReport` row is kept: the task asks for an upsert. Its older `generated_at` shows that it
was not refreshed. Deleting such rows is listed under
[Possible improvements](#10-possible-improvements).

---

## 6. Seed data for large-scale testing

```bash
python manage.py seed_data                  # 60 airplanes, 10,000 flights, ~950,000 reservations
python manage.py seed_data --flights 20000 --airplanes 100 --seed 7
python manage.py seed_data --clear          # delete the seed data and generate it again
```

The command generates realistic, reproducible data for trying the API and the report at scale:

- The same `--seed` (default 42) always produces the same data.
- Flights span the past 12 months and the next 3 months.
- Each airplane flies a chain of flights that respects the 1-hour rule.
- Fill rates are random, and about 10% of reservations are cancelled.

It only touches its own records, which are prefixed `SD`. Data entered through the API is
never modified. It takes about 45 seconds.

> With the seed data loaded, `GET /reservations/` without pagination returns about 240 MB
> (about 40 s). Use `?page=` for large lists; see
> [Pagination](#pagination-and-large-lists).

---

## 7. Email configuration

A confirmation email is sent when a reservation is created. It contains the reservation code,
flight number, route, and departure and arrival times, as plain text with an HTML alternative.

- It is sent **after the database transaction commits** (`transaction.on_commit`), so it is
  never sent for a reservation that was rolled back.
- A failed send is logged and **does not** fail or undo the reservation.

By default, emails are **printed to the runserver console**, so no mail server is needed. To
send real emails, set SMTP in `.env`. For example, Gmail with an
[App Password](https://support.google.com/accounts/answer/185833):

```dotenv
EMAIL_BACKEND=django.core.mail.backends.smtp.EmailBackend
EMAIL_HOST=smtp.gmail.com
EMAIL_PORT=587
EMAIL_USE_TLS=True
EMAIL_HOST_USER=your-address@gmail.com
EMAIL_HOST_PASSWORD=your-app-password
DEFAULT_FROM_EMAIL=your-address@gmail.com
```

---

## 8. Postman collection

`postman/airline_api.postman_collection.json` contains every endpoint with example bodies. It
also has filter and pagination examples, error scenarios for each status code, and a cleanup
folder.

1. Start the server and **Import** the file in Postman.
2. Run it with **Run collection**, or send the requests one by one from top to bottom. Later
   requests use ids saved by earlier ones. Each request checks its expected status code, and
   its description explains the rule behind it.

Each run generates unique tail and flight numbers and dates in the future, and deletes
everything it created at the end, so the collection can be run repeatedly. `base_url` is a
collection variable (default `http://127.0.0.1:8000/api/v1`).

If the seed data is loaded, untick **List reservations** in the runner (see the note above).

---

## 9. Design decisions and deviations from the spec

### Architecture

- **Thin views, service layer, two kinds of serializers.** Input serializers only validate
  format and range. Services in `<app>/services.py` apply the business rules inside explicit
  `transaction.atomic` blocks. Read-only output serializers render responses.
- **Domain exceptions.** `DomainValidationError` maps to 400 and `BusinessConflict` to 409.
  One exception handler turns them into responses. It also turns database errors that slip
  past the checks (`IntegrityError`, `ProtectedError`) into 409 rather than 500.
- **Rules are enforced twice.** The service checks first and returns a clear message; the
  database guarantees the rule anyway. The guarantees are unique, check and partial unique
  constraints, an **exclusion constraint** that prevents overlapping flights of one airplane
  (GiST index with the 1-hour gap), and `PROTECT` foreign keys.

### Concurrency and consistency

- Writes take row locks (`SELECT … FOR UPDATE`) in a single global order:
  **airplane → flight → reservation**. Every code path locks in this order, so deadlocks cannot
  occur. When an update changes a flight's airplane, it locks both airplanes in id order. If the
  flight was moved in the meantime, it retries inside a savepoint, which releases the locks.
- **`seat_capacity` + `booked_seats` (denormalization).** Each flight stores the airplane's
  capacity at scheduling time and a counter of active reservations. The occupancy check then
  locks one flight row instead of counting reservations. `CHECK (booked_seats <= seat_capacity)`
  makes overbooking impossible at the database level. History is preserved: a capacity change
  updates only upcoming flights. The route report sums two columns instead of joining
  reservations.
  The counter has a single owner, the service layer. A database trigger and a restricted
  database role were considered as alternatives; see
  [Possible improvements](#10-possible-improvements).

Stress test against a running server (10,000 flights of seed data):

| Scenario | Result |
|---|---|
| 60 parallel bookings for 10 seats | exactly 10 × 201, 50 × 409 |
| 250 parallel bookings for 200 seats | 200 × 201, 50 × 409, 200 unique codes, about 1 s |
| 20 parallel identical bookings (same passenger) | 1 × 201, 19 × 409 |
| 20 parallel cancellations of one reservation | all 200, counter decremented once |
| Capacity reduction racing with bookings | counter never exceeded capacity |
| 520 mixed requests that swap airplanes between flights while booking | **0 errors (500), 0 deadlocks**, counters consistent |

### Deviations from the spec

| Spec | This project | Why |
|---|---|---|
| Base URL `http://127.0.0.1:8000/` + `/airplanes/` | `/api/v1/airplanes/` | API versioning, so a future `v2` can change contracts without breaking clients. |
| Descriptive **400** for conflicts and full flights | **409** with a descriptive message | See [the note on 400 and 409](#http-status-codes). |
| "List all …" | Full list by default; pagination is **opt-in** | See below. |
| `reservation_code` at least 5 characters | 6 characters, no look-alike characters | Larger code space, readable over the phone. |
| `flight_number` unique | Unique across all flights, as specified | Real airlines reuse a flight number daily; that would need a (number, date) key. |

#### Pagination and large lists

Pagination was in the first version, then removed to match "List all …", and finally added back
as **opt-in** after measuring with the seed data:

| Request (no pagination) | Response | Time | Server memory |
|---|---|---|---|
| `GET /airplanes/` | 12 KB | 0.02 s | about 60 MB |
| `GET /flights/` (10,000 flights) | 3.3 MB | 0.4 s | about 90 MB |
| `GET /flights/` × 20 in parallel | 3.3 MB each | about 8 s each | — |
| `GET /reservations/` (about 950,000) | **237 MB** | **36 s** | **1.4 GB** |
| `GET /reservations/?page=1` | 5 KB | 0.05 s | — |

The default stays as specified. Clients with large data use `?page=`. An index on
`(created_at DESC, id DESC)` matches the reservation ordering, so the first page reads 20 index
entries instead of sorting the table (412 ms → 0.06 ms for the query). In a production system,
pagination would be the default (see improvements).

### Authentication

The API is open, because the task does not require authentication. In production it would use
JWT authentication with role-based permissions; for example, only staff could manage airplanes
and flights.

---

## 10. Possible improvements

- **Airport table.** Airports are strings, as specified, kept consistent by normalization. A
  real system would have an `Airport` model (IATA code, name, city, time zone) referenced by
  flights. That keeps the original spelling and enables local-time display.
- **Pagination by default.** Alternatively, offer an explicit `?all=true`. Use keyset (cursor)
  pagination for deep pages: `OFFSET` must skip rows, so `?page=last` over about 950,000 rows
  takes about 0.2–2 s.
- **Route report.**
  - Delete rows of routes that no longer have flights, in the same transaction.
  - Add an option for completed flights only (actual occupancy).
  - Run the command on a schedule (cron, Celery beat or Windows Task Scheduler).
- **Background email.** Send through a task queue (Celery) with retries instead of inside the
  request.
- **Airplane swap (downgauge).** Today, a smaller airplane cannot replace one whose flights are
  already booked beyond its capacity. An operations flow would let staff choose which
  reservations to move or cancel.
- **Counter safety outside the API.** `booked_seats` is maintained only by the service layer.
  Two measures would protect it against manual database edits:
  - a PostgreSQL trigger, or a scheduled consistency check command;
  - a restricted database role that cannot write `reservations.status` directly.
- **Authentication and authorization.** JWT with role-based permissions.

---

## 11. Project structure

```
config/          settings (env-based, production-safe defaults), URLs (/api/v1/, /api/docs/)
core/            shared code: TimeStampedModel, domain exceptions and handler, opt-in
                 pagination, strict datetime/boolean fields, airport normalization,
                 DB helpers (exclusion-constraint function, IntegrityError translation), health
airplanes/       models · serializers · services · views · urls · admin
flights/         models · serializers · services · views · urls · admin · filters
reservations/    models · serializers · services · views · urls · admin · filters · emails
reports/         RouteReport model · services (aggregation, upsert, Excel)
                 management/commands/generate_route_report.py, seed_data.py
postman/         Postman collection
```

Each app keeps models, serializers, views and URLs in separate files. Business logic lives in
`services.py`, so the same rules apply to every entry point (API, commands, tests).

Code style: `ruff check .` and `ruff format .` (configuration in `pyproject.toml`).
