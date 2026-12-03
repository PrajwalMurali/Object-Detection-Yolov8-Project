# Road Damage Complaint & YOLOv8 Analytics Portal

**Live Portal:** https://road-damage-analytics-web-application.onrender.com/

A full-stack **Django + YOLOv8 (ONNX) + Neon PostgreSQL** web application for AI-powered road damage detection, automated routing, resolution tracking, and civic analytics across Bengaluru's three responsible authorities: **GBA**, **BWSSB**, and **NHAI**.

## Key Features
- **AI Road Damage Detection (`YOLOv8s` + `RoadVision AI v4.0`):**
  - Trained custom **YOLOv8s** object detector (`train_yolo.py`, `models/road_damage_yolov8.pt`) on the Kaggle Road Damage Dataset (`pothole`, `crack`, `manhole`).
  - Automatic fallback to **RoadVision AI v4.0** (OpenCV multi-scale + Lab contrast + rim-edge verification) with severity scoring (0–100), bounding-box overlays, and auto-dispatch to the right authority.
- **3 Role-Based Portals (Server-Side Enforced):**
  - **Citizen:** Instant self-registration, Basic Profile Details modal (optional photo, DOB, address), raise complaints with OpenStreetMap (Leaflet) pin picker + GPS, status timeline, "Me too" AJAX support toggle, PDF export, feedback rating & reopen workflow.
  - **Super Administrator (Control Room):** Central inbox with AI-assisted authority suggestion, quick assignment to GBA/BWSSB/NHAI, rejection of invalid/duplicate tickets, overdue SLA monitoring, repair verification, and master-data CRUD.
  - **Authority Officers (`GBA`, `BWSSB`, `NHAI`):** Dedicated login per authority; isolated queue to Accept, Post Progress, Return ("Not our jurisdiction"), or Resolve with after-repair photo proof.
- **DBMS & Schema Design (9 Application Tables):**
  - `Authority`, `UserProfile`, `Ward`, `DamageCategory`, `RoutingRule` (M:N junction), `Complaint`, `StatusUpdate`, `ComplaintSupport` (M:N junction), `Feedback` (1:1).
  - Enforces PK, FK, `UNIQUE`, `NOT NULL`, `DEFAULT`, and multiple `CHECK` constraints at the SQLite level.
- **Interactive Map & Analytics:**
  - Public Live Map (`/map/`) with severity markers and authority filter.
  - Chart.js Analytics Dashboard (`/analytics/`) powered by `/api/analytics/` Fetch API.

## Setup Instructions

```bash
git clone https://github.com/PrajwalMurali/Object-Detection-Yolov8-Project.git
cd Object-Detection-Yolov8-Project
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
