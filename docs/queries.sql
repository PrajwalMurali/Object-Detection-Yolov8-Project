-- ============================================================================
-- Road Damage Complaint & Analytics Portal - DB Browser for SQLite Queries
-- Database: db.sqlite3 (run directly in DB Browser -> Execute SQL tab)
-- Note: Back up db.sqlite3 before running Query 11 and Query 12 (INSERT/UPDATE/DELETE).
-- ============================================================================

-- 1. SELECT: Retrieve all records from the authorities table
SELECT id, code, name, helpline, email
FROM main_authority;

-- 2. WHERE: Filter high-severity complaints that are not yet closed or rejected
SELECT ticket_id, road_name, road_type, severity, status, created_at
FROM main_complaint
WHERE severity = 'High'
  AND status NOT IN ('Closed', 'Rejected');

-- 3. ORDER BY / DISTINCT: Sort complaints newest-first and list distinct road types/wards
SELECT DISTINCT road_type
FROM main_complaint;

SELECT ticket_id, road_name, severity, status, created_at
FROM main_complaint
ORDER BY created_at DESC;

-- 4. Aggregate functions (COUNT, AVG, MIN, MAX): Summary of complaints and feedback ratings
SELECT COUNT(*) AS total_complaints,
       MIN(created_at) AS earliest_report,
       MAX(created_at) AS latest_report
FROM main_complaint;

SELECT COUNT(*) AS total_reviews,
       ROUND(AVG(rating), 2) AS average_rating,
       MIN(rating) AS lowest_rating,
       MAX(rating) AS highest_rating
FROM main_feedback;

-- 5. GROUP BY: Summarize complaint count by status and by severity
SELECT status, COUNT(*) AS complaint_count
FROM main_complaint
GROUP BY status
ORDER BY complaint_count DESC;

SELECT severity, COUNT(*) AS complaint_count
FROM main_complaint
GROUP BY severity;

-- 6. HAVING: Find wards with more than 1 complaint (hotspot wards)
SELECT w.name AS ward_name,
       w.zone,
       COUNT(c.id) AS total_complaints
FROM main_ward AS w
INNER JOIN main_complaint AS c ON c.ward_id = w.id
GROUP BY w.id, w.name, w.zone
HAVING COUNT(c.id) > 1
ORDER BY total_complaints DESC;

-- 7. INNER JOIN (2 tables): Retrieve complaints with their damage category name
SELECT c.ticket_id,
       dc.name AS damage_category,
       c.road_name,
       c.severity,
       c.status
FROM main_complaint AS c
INNER JOIN main_damagecategory AS dc ON c.category_id = dc.id
ORDER BY c.ticket_id;

-- 8. JOIN 3+ tables: Combine complaint, category, ward, and assigned authority
SELECT c.ticket_id,
       dc.name AS category,
       w.name AS ward,
       a.code AS assigned_authority,
       c.status
FROM main_complaint AS c
INNER JOIN main_damagecategory AS dc ON c.category_id = dc.id
INNER JOIN main_ward AS w ON c.ward_id = w.id
INNER JOIN main_authority AS a ON c.assigned_authority_id = a.id
ORDER BY a.code, c.ticket_id;

-- 9. LEFT JOIN: Identify complaints that have NOT received citizen feedback yet
SELECT c.ticket_id,
       c.road_name,
       c.status,
       f.rating
FROM main_complaint AS c
LEFT JOIN main_feedback AS f ON f.complaint_id = c.id
WHERE f.id IS NULL;

-- 10. Subquery (nested SELECT): Complaints with above-average "Me too" support counts
SELECT c.ticket_id,
       c.road_name,
       (SELECT COUNT(*) FROM main_complaintsupport cs WHERE cs.complaint_id = c.id) AS support_count
FROM main_complaint AS c
WHERE (SELECT COUNT(*) FROM main_complaintsupport cs WHERE cs.complaint_id = c.id) > (
    SELECT AVG(cnt)
    FROM (
        SELECT COUNT(*) AS cnt
        FROM main_complaintsupport
        GROUP BY complaint_id
    )
);

-- 11. INSERT: Insert a synthetic test ward and verify it
INSERT INTO main_ward (name, zone)
VALUES ('Malleshwaram', 'West');

SELECT * FROM main_ward WHERE name = 'Malleshwaram';

-- 12. UPDATE / DELETE: Modify the test ward zone, verify, then delete the test ward
UPDATE main_ward
SET zone = 'North-West'
WHERE name = 'Malleshwaram';

SELECT * FROM main_ward WHERE name = 'Malleshwaram';

DELETE FROM main_ward
WHERE name = 'Malleshwaram';

SELECT * FROM main_ward WHERE name = 'Malleshwaram';

-- Bonus: Inspect SQLite DDL & constraints created by Django migrations
SELECT name, sql
FROM sqlite_master
WHERE type = 'table' AND name LIKE 'main_%'
ORDER BY name;

