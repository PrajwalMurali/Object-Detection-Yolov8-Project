# Project Report & Viva Guide

## 1. Problem Statement
Urban citizens frequently encounter road damage such as potholes, broken footpaths, waterlogging, and highway surface wear, but often do not know which civic agency is responsible (**GBA** for city roads, **BWSSB** for water/sewage-related road cuts and leaks, or **NHAI** for National Highways). Without centralized routing, accountability, and photographic verification, complaints are delayed or lost.

## 2. Objectives
1. Provide an instant-signup citizen portal to report road damage with GPS/OpenStreetMap coordinates and photo evidence.
2. Provide a central **Super Administrator Control Room** that reviews complaints, uses database-driven routing rules to suggest the right authority, and tracks SLA deadlines.
3. Give each authority (**GBA**, **BWSSB**, **NHAI**) a dedicated queue to accept, update, return (if misrouted), or resolve complaints with mandatory after-repair photo proof.
4. Deliver real-time analytics (Chart.js + Fetch API) on status distribution, hotspot wards, and authority SLA performance.

## 3. Modules & User Roles
- **Citizen:** Register instantly, raise complaints with Leaflet map pin + GPS, track status timeline, support existing complaints ("Me too" via AJAX), rate resolved work, or reopen unresolved issues.
- **Super Administrator (`admin`):** View Control Room inbox, assign/reassign complaints to GBA/BWSSB/NHAI, reject invalid/duplicate complaints, verify & close resolved complaints, manage master data (Authorities, Categories, Wards, Routing Rules), create authority logins.
- **Authority Officer (`gba`, `bwssb`, `nhai`):** Isolated queue showing only complaints assigned to their authority; Accept, Post Progress, Resolve (with after-photo), or Return to Super Admin.

## 4. Default Demo Credentials (Synthetic Data)
| Role | Username | Password |
|---|---|---|
| Super Administrator | `admin` | `admin123` |
| GBA Officer | `gba` | `gba123` |
| BWSSB Officer | `bwssb` | `bwssb123` |
| NHAI Officer | `nhai` | `nhai123` |
| Citizen 1 | `citizen` | `citizen123` |
| Citizen 2 | `asha` | `asha123` |

## 5. DB Browser for SQLite Walkthrough
1. Install DB Browser for SQLite from `https://sqlitebrowser.org/dl/`.
2. Click **Open Database** and select `db.sqlite3` inside the project folder.
3. Go to **Browse Data** to inspect the `main_*` tables (`main_complaint`, `main_authority`, `main_routingrule`, etc.) and take screenshots.
4. Go to **Execute SQL**, open `docs/queries.sql`, and run Queries 1–12 one by one (save screenshots of each query + output).
5. **Tip:** Make a copy of `db.sqlite3` before running Queries 11–12 (`INSERT`, `UPDATE`, `DELETE`), though Query 12 cleans up the test ward it creates.

## 6. Viva Preparation Questions & Answers
- **Q: Why are there 2 many-to-many relationships?**
  - `Authority <-> DamageCategory` via `RoutingRule` (parameterized by `road_type`: City Road vs National Highway).
  - `User <-> Complaint` via `ComplaintSupport` ("Me too" upvotes, with a `UNIQUE(complaint_id, user_id)` constraint so a user can upvote once).
- **Q: Give an example of a CHECK constraint in your database.**
  - `officer_has_authority` on `main_userprofile` guarantees at the SQLite level that an `officer` must have an `authority_id`, while `citizen` and `super_admin` must have `authority_id IS NULL`. Also `feedback_rating_1_to_5` and Bengaluru lat/lng bounds on `main_complaint`.
- **Q: Where do you use AJAX / Fetch API?**
  - 1) Live authority suggestion on the complaint form (`/api/suggest-authority/`), 2) "Me too" support toggle (`/api/complaints/<id>/support/`), 3) Public map markers (`/api/map/`), and 4) Analytics charts (`/api/analytics/`).
- **Q: How is role-based access enforced?**
  - Server-side via custom decorators in `main/access.py` (`@citizen_required`, `@super_admin_required`, `@officer_required`) plus `officer_owns()` checks so an officer from BWSSB receives `403 Forbidden` if they attempt to act on a GBA complaint.

