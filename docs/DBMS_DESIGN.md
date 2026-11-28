# Database Design, Relational Schema & Normalization

## 1. Application Tables (9 Custom Tables)
Django system tables (`auth_user`, `auth_group`, `django_session`, `django_admin_log`, `django_content_type`) are excluded from the count. Our application defines **9 custom tables** in `main/models.py`:

1. `main_authority` — Specialized agencies (`GBA`, `BWSSB`, `NHAI`)
2. `main_userprofile` — Role (`citizen`, `super_admin`, `officer`) and optional FK to `main_authority`
3. `main_ward` — Bengaluru wards and zones
4. `main_damagecategory` — Standardized road damage types
5. `main_routingrule` — **Junction table (M:N)** between `Authority` and `DamageCategory` parameterized by `road_type`
6. `main_complaint` — Core complaint entity with ticket ID, coordinates, severity, status, SLA due date, and photos
7. `main_statusupdate` — Audit timeline of every status change
8. `main_complaintsupport` — **Junction table (M:N)** between `User` and `Complaint` ("Me too" support)
9. `main_feedback` — 1:1 citizen rating (1–5) and comment after resolution

---

## 2. Entity-Relationship (ER) Diagram

```mermaid
erDiagram
    AUTH_USER ||--|| MAIN_USERPROFILE : "1:1 has"
    MAIN_AUTHORITY ||--o{ MAIN_USERPROFILE : "1:N employs officer"
    MAIN_AUTHORITY ||--o{ MAIN_ROUTINGRULE : "1:N handles"
    MAIN_DAMAGECATEGORY ||--o{ MAIN_ROUTINGRULE : "1:N routed by"
    MAIN_WARD ||--o{ MAIN_COMPLAINT : "1:N located in"
    MAIN_DAMAGECATEGORY ||--o{ MAIN_COMPLAINT : "1:N classifies"
    AUTH_USER ||--o{ MAIN_COMPLAINT : "1:N files"
    MAIN_AUTHORITY ||--o{ MAIN_COMPLAINT : "1:N assigned to"
    MAIN_COMPLAINT ||--o{ MAIN_STATUSUPDATE : "1:N has timeline"
    AUTH_USER ||--o{ MAIN_STATUSUPDATE : "1:N performs"
    MAIN_COMPLAINT ||--o{ MAIN_COMPLAINTSUPPORT : "1:N supported by"
    AUTH_USER ||--o{ MAIN_COMPLAINTSUPPORT : "1:N supports"
    MAIN_COMPLAINT ||--o| MAIN_FEEDBACK : "1:1 rated by"
```

---

## 3. Relational Schema & Constraints

- **`main_authority`** (`id` PK, `code` VARCHAR(10) UNIQUE NOT NULL, `name` VARCHAR(150) NOT NULL, `description` TEXT, `helpline` VARCHAR(20), `email` VARCHAR(254))
- **`main_userprofile`** (`id` PK, `user_id` FK->`auth_user.id` UNIQUE NOT NULL, `role` VARCHAR(20) NOT NULL DEFAULT `'citizen'`, `authority_id` FK->`main_authority.id` NULL, `phone` VARCHAR(15), `created_at` DATETIME NOT NULL)
  - **CHECK (`profile_role_valid`)**: `role IN ('citizen', 'super_admin', 'officer')`
  - **CHECK (`officer_has_authority`)**: `(role = 'officer' AND authority_id IS NOT NULL) OR (role <> 'officer' AND authority_id IS NULL)`
- **`main_ward`** (`id` PK, `name` VARCHAR(100) UNIQUE NOT NULL, `zone` VARCHAR(50) NOT NULL)
- **`main_damagecategory`** (`id` PK, `name` VARCHAR(100) UNIQUE NOT NULL, `description` TEXT, `default_severity` VARCHAR(10) NOT NULL DEFAULT `'Medium'`)
- **`main_routingrule`** (`id` PK, `category_id` FK->`main_damagecategory.id` NOT NULL, `authority_id` FK->`main_authority.id` NOT NULL, `road_type` VARCHAR(20) NOT NULL DEFAULT `'City Road'`)
  - **UNIQUE (`unique_category_road_type`)**: `(category_id, road_type)`
- **`main_complaint`** (`id` PK, `ticket_id` VARCHAR(20) UNIQUE, `citizen_id` FK->`auth_user.id` NOT NULL, `reporter_name` VARCHAR(150), `reporter_phone` VARCHAR(15), `category_id` FK->`main_damagecategory.id` NOT NULL, `ward_id` FK->`main_ward.id` NOT NULL, `road_type` VARCHAR(20) NOT NULL DEFAULT `'City Road'`, `road_name` VARCHAR(150) NOT NULL, `landmark` VARCHAR(200), `latitude` DECIMAL(9,6) NOT NULL, `longitude` DECIMAL(9,6) NOT NULL, `description` TEXT NOT NULL, `severity` VARCHAR(10) NOT NULL DEFAULT `'Medium'`, `status` VARCHAR(20) NOT NULL DEFAULT `'Submitted'`, `photo`, `resolution_photo`, `suggested_authority_id` FK NULL, `assigned_authority_id` FK NULL, `created_at` DATETIME NOT NULL, `updated_at` DATETIME NOT NULL, `assigned_at` DATETIME NULL, `due_at` DATETIME NULL, `resolved_at` DATETIME NULL)
  - **CHECK (`complaint_latitude_in_bengaluru`)**: `latitude BETWEEN 12.70 AND 13.30`
  - **CHECK (`complaint_longitude_in_bengaluru`)**: `longitude BETWEEN 77.30 AND 77.90`
  - **CHECK (`complaint_severity_valid`)**: `severity IN ('Low', 'Medium', 'High')`
  - **CHECK (`complaint_status_valid`)**: `status IN ('Submitted','Assigned','In Progress','Resolved','Closed','Rejected','Returned','Reopened')`
  - **CHECK (`complaint_resolved_after_created`)**: `resolved_at IS NULL OR resolved_at >= created_at`
- **`main_statusupdate`** (`id` PK, `complaint_id` FK->`main_complaint.id` NOT NULL, `actor_id` FK->`auth_user.id` NULL, `from_status` VARCHAR(20), `to_status` VARCHAR(20) NOT NULL, `remark` TEXT, `is_public` BOOLEAN NOT NULL DEFAULT 1, `created_at` DATETIME NOT NULL)
- **`main_complaintsupport`** (`id` PK, `complaint_id` FK->`main_complaint.id` NOT NULL, `user_id` FK->`auth_user.id` NOT NULL, `created_at` DATETIME NOT NULL)
  - **UNIQUE (`unique_support_per_user`)**: `(complaint_id, user_id)`
- **`main_feedback`** (`id` PK, `complaint_id` FK->`main_complaint.id` UNIQUE NOT NULL, `rating` SMALLINT NOT NULL, `comment` TEXT, `created_at` DATETIME NOT NULL)
  - **CHECK (`feedback_rating_1_to_5`)**: `rating BETWEEN 1 AND 5`

---

## 4. Normalization (1NF, 2NF, 3NF)

### First Normal Form (1NF) — Atomic values, no repeating groups
- In an unnormalized design, a complaint row might store comma-separated supporter usernames (`"asha,ravi"`) or repeating columns (`update1_status, update2_status, update3_status`).
- We eliminate repeating groups by moving timeline events to `main_statusupdate` and citizen upvotes to `main_complaintsupport`. Every column holds a single atomic value.

### Second Normal Form (2NF) — No partial dependencies on composite keys
- In our junction tables `main_routingrule` and `main_complaintsupport`, uniqueness is defined on `(category_id, road_type)` and `(complaint_id, user_id)`.
- Every non-key attribute (`authority_id` in `main_routingrule`; `created_at` in `main_complaintsupport`) depends on the **entire** composite key, not just one half of it. Category descriptions live in `main_damagecategory` rather than being duplicated in `main_routingrule`.

### Third Normal Form (3NF) — No transitive dependencies
- In an unnormalized complaint table, storing `ward_name` + `ward_zone`, or `authority_code` + `authority_name` + `authority_helpline` directly inside `main_complaint` creates a transitive dependency (`complaint_id -> ward_id -> ward_zone`).
- **Update anomaly prevented:** If GBA's helpline changes, we update **one row** in `main_authority` instead of thousands of complaint rows.
- **Insertion anomaly prevented:** We can add a new ward (`Malleshwaram`) or authority before any complaint exists for it.
- **Deletion anomaly prevented:** Deleting a complaint does not delete the ward, damage category, or authority master data.

