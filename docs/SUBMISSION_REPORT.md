# Combined DBMS + Full Stack Project Report
**Project Title:** Road Damage Complaint & Analytics Portal  
**Tech Stack:** HTML5, CSS3, JavaScript (Leaflet + Chart.js + Fetch API), Python, Django, SQLite (`db.sqlite3`), DB Browser for SQLite, Git & GitHub

---

## 1. Problem Statement
Citizens in urban areas regularly face road damage such as potholes, waterlogging, sewage overflows, and highway surface defects, but do not know which civic authority is responsible (**GBA** for city roads, **BWSSB** for water/sewerage-related road cuts, **NHAI** for National Highways, or **BBMP** for civic sanitation). Without a centralized routing portal, complaints are misdirected, lack photographic proof, and cannot be tracked for SLA compliance.

## 2. Objectives
1. Provide instant citizen registration and complaint submission with live GPS / map pinning, photo evidence, and downloadable PDF receipts.
2. Provide a **Super Administrator Control Room** to review incoming complaints, route them to the responsible authority using database-driven rules, and monitor overdue SLAs.
3. Provide dedicated **Authority Officer Portals** (`GBA`, `BWSSB`, `NHAI`, and any admin-added authority) to accept, update, return, or resolve complaints with mandatory after-repair photo proof.
4. Demonstrate core **DBMS concepts** (9 normalized tables, 1:1 / 1:N / M:N relationships with junction tables, PK/FK/UNIQUE/NOT NULL/DEFAULT/CHECK constraints, 1NF–3NF normalization, and 12 SQL queries in DB Browser for SQLite).
5. Demonstrate **Full Stack concepts** (Django MVT, ModelForms, CRUD, role-based server-side access control, CSRF protection, responsive UI, and Fetch API / AJAX interactions).

## 3. System Requirements
- **Frontend:** HTML5, CSS3, Vanilla JavaScript (ES6 Fetch API), Leaflet.js (Esri World Street Map tiles), Chart.js
- **Backend:** Python 3.11, Django 5.2, Pillow (image validation), ReportLab (PDF generation)
- **Database:** SQLite (`db.sqlite3`) managed via Django Migrations & ORM, inspected via DB Browser for SQLite
- **Version Control & Deployment:** Git, GitHub, Gunicorn, WhiteNoise, Render

## 4. Modules & User Roles
| Role | Access & Responsibilities |
|---|---|
| **Public / Unauthenticated** | View landing page, live color-coded authority map (`/map/`), and public Ticket ID tracker (`/track/`). |
| **Citizen** | Instant registration (`/register/`), raise complaints with map pin + GPS + photo (`/complaints/new/`), view **only their own** complaints (`/my-complaints/`), download PDF receipt, edit/delete while `Submitted`, rate resolved repairs, or reopen unresolved issues. |
| **Super Administrator** | Central Control Room (`/control/`), assign complaints to authorities, reject invalid/duplicate tickets, verify & close resolved repairs, manage Officer logins (`/control/officers/`), and full CRUD on Master Data (Authorities, Categories, Wards, Routing Rules). |
| **Authority Officer** | Isolated queue (`/authority/`) showing only complaints assigned to their authority; Accept, Post Progress, Return ("Not our jurisdiction"), or Resolve (after-repair photo required) + download PDF. |

## 5. Asynchronous (AJAX / Fetch API) Features
1. **Live Authority Suggestion (`/api/suggest-authority/`):** As the citizen selects a Damage Category and Road Type, JavaScript queries the backend `RoutingRule` table via `fetch()` and displays the suggested authority and helpline without reloading the page.
2. **"Me too" Support Toggle (`/api/complaints/<id>/support/`):** Uses `fetch()` POST with `X-CSRFToken` to toggle citizen support in the `main_complaintsupport` junction table and update the counter live.
3. **Live Map Data (`/api/map/`) & Analytics (`/api/analytics/`):** Dynamically loads JSON markers for Leaflet and aggregates for Chart.js dashboards.

---

## 6. Database Design (Summary)
See [`docs/DBMS_DESIGN.md`](DBMS_DESIGN.md) for the complete ER diagram, relational schema, constraints, and 1NF–3NF normalization proof across all **9 custom tables**:
`main_authority`, `main_userprofile`, `main_ward`, `main_damagecategory`, `main_routingrule`, `main_complaint`, `main_statusupdate`, `main_complaintsupport`, `main_feedback`.

---

## 7. Evidence Checklist (Screenshots to Attach Before Submission)

### A. DB Browser for SQLite Evidence
1. `db.sqlite3` opened in DB Browser showing all `main_*` tables (`Database Structure` tab).
2. `Browse Data` tab showing sample records in `main_complaint`, `main_authority`, `main_routingrule`, etc.
3. `Execute SQL` tab screenshots for all **12 queries** from [`docs/queries.sql`](queries.sql):
   - [ ] Query 1: `SELECT` (all authorities)
   - [ ] Query 2: `WHERE` (high-severity open complaints)
   - [ ] Query 3: `ORDER BY / DISTINCT`
   - [ ] Query 4: Aggregate functions (`COUNT`, `AVG`, `MIN`, `MAX`)
   - [ ] Query 5: `GROUP BY`
   - [ ] Query 6: `HAVING`
   - [ ] Query 7: `INNER JOIN` (2 tables)
   - [ ] Query 8: `JOIN` (3+ tables)
   - [ ] Query 9: `LEFT JOIN`
   - [ ] Query 10: Subquery (nested `SELECT`)
   - [ ] Query 11: `INSERT` + verification
   - [ ] Query 12: `UPDATE` / `DELETE` + verification

### B. Full Stack Application Evidence
- [ ] Citizen Registration & Login screens
- [ ] Raise Complaint form with Leaflet Map + GPS + Live Authority Suggestion (AJAX)
- [ ] Citizen "My Complaints" & Downloaded PDF Receipt
- [ ] Super Admin Control Room & Master Data CRUD (Authorities / Categories / Wards / Routing Rules)
- [ ] Authority Officer Queue & After-Repair Photo Resolution
- [ ] Public Live Map (color-coded by authority) & Analytics Dashboard (Chart.js)

