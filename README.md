# Road Damage Complaint & Analytics Portal

A full-stack Django & SQLite web application for reporting, routing, resolving, and analyzing road damage complaints across Bengaluru's three responsible authorities: **GBA**, **BWSSB**, and **NHAI**.

## Key Features
- **3 Role-Based Portals (Server-Side Enforced):**
  - **Citizen:** Instant self-registration, raise complaints with OpenStreetMap (Leaflet) pin picker + GPS, photo upload, status timeline, "Me too" AJAX support toggle, feedback rating & reopen workflow.
  - **Super Administrator (Control Room):** Central inbox with database-driven authority suggestion, quick assignment to GBA/BWSSB/NHAI, rejection of invalid/duplicate tickets, overdue SLA monitoring, repair verification, and master-data CRUD.
  - **Authority Officers (`GBA`, `BWSSB`, `NHAI`):** One dedicated login per authority; isolated queue to Accept, Post Progress, Return ("Not our jurisdiction"), or Resolve with mandatory after-repair photo proof.
- **DBMS & Schema Design (9 Application Tables):**
  - `Authority`, `UserProfile`, `Ward`, `DamageCategory`, `RoutingRule` (M:N junction), `Complaint`, `StatusUpdate`, `ComplaintSupport` (M:N junction), `Feedback` (1:1).
  - Enforces PK, FK, `UNIQUE`, `NOT NULL`, `DEFAULT`, and multiple `CHECK` constraints at the SQLite level.
- **Interactive Map & Analytics:**
  - Public Live Map (`/map/`) with severity markers and authority filter.
  - Chart.js Analytics Dashboard (`/analytics/`) powered by `/api/analytics/` Fetch API.

## Setup Instructions

```bash
git clone https://github.com/PrajwalMurali/Road-Damage-Analytics-Web-Application.git
cd Road-Damage-Analytics-Web-Application
python -m venv venv
venv\Scripts\activate
pip install -r requirements.txt
python manage.py migrate
python manage.py seed_portal_data
python manage.py collectstatic --noinput
python manage.py runserver
```

Open `http://127.0.0.1:8000/`.

## Demo Credentials (Synthetic Data)

| Role | Username | Password |
|---|---|---|
| Super Administrator | `admin` | `admin123` |
| GBA Officer | `gba` | `gba123` |
| BWSSB Officer | `bwssb` | `bwssb123` |
| NHAI Officer | `nhai` | `nhai123` |
| Citizen | `citizen` | `citizen123` |
| Citizen 2 | `asha` | `asha123` |

## DBMS & SQL Evidence
- ER diagram, relational schema, and 1NF–3NF normalization: [`docs/DBMS_DESIGN.md`](docs/DBMS_DESIGN.md)
- 12+ SQL queries for DB Browser for SQLite (`db.sqlite3`): [`docs/queries.sql`](docs/queries.sql)
- Project report & viva preparation: [`docs/PROJECT_REPORT_AND_VIVA.md`](docs/PROJECT_REPORT_AND_VIVA.md)
