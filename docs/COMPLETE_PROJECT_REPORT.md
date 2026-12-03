# Road Damage Complaint & YOLOv8 Analytics Portal — Complete Project Report

**CHRIST (Deemed to be University), Bangalore Central Campus — Department of Statistics and Data Science**

| Field | Details |
| :--- | :--- |
| **Student Name** | Prajwal (Register No: `2648046`) |
| **Submitted To** | Dr. Heena Gupta |
| **Live Web Portal** | https://road-damage-analytics-web-application.onrender.com/ |
| **GitHub Repository** | https://github.com/PrajwalMurali/Object-Detection-Yolov8-Project |
| **Word Document** | `docs/COMPLETE_PROJECT_REPORT.docx` |

---

## 1. Introduction & Problem Statement
In Bengaluru, roads suffer daily from potholes, surface cracks, waterlogging, dug-up utility trenches, and overflowing manholes. Normally, a citizen does not know which government department is responsible:
- **GBA (Greater Bengaluru Authority)**: City roads, potholes, footpaths, and storm drains.
- **BWSSB (Bangalore Water Supply & Sewerage Board)**: Water pipeline leaks, sewage/manhole overflows, and dug-up water trenches.
- **NHAI (National Highways Authority of India)**: National Highways (`NH-44`, `NH-75`, etc.).

This project solves that with an end-to-end web portal where a citizen takes a photo, pins the GPS location, and lets AI automatically detect the damage, score severity, route the ticket to the right authority, and verify the after-repair photo before allowing closure.

---

## 2. How Everything Connects Together
Think of the project like a smart restaurant:
- **Frontend (HTML, CSS, JavaScript, Leaflet, Chart.js)**: The menu & dining table you see on your screen.
- **Backend (Django on Render)**: The kitchen manager receiving requests, calling the AI, saving data, and returning pages.
- **AI Inspector (YOLOv8s ONNX + OpenCV)**: Looks at the road photo, draws bounding boxes, and measures severity.
- **Database (Neon PostgreSQL)**: The permanent ledger storing users, logins, complaints, and timelines.
- **Cloud Photo Album (Cloudinary)**: Stores every uploaded photo and AI PNG detection overlay permanently.

---

## 3. Simple Explanation of Every Core Concept
- **Django**: A Python web framework that handles URLs, login security, HTML templates, forms, and database queries safely.
- **`db.sqlite3` vs PostgreSQL vs Neon**:
  - `db.sqlite3` is a local single-file database on your laptop — on free cloud servers, local files reset when the server sleeps or redeploys.
  - **PostgreSQL** is a production-grade database built for concurrent users.
  - **Neon** hosts PostgreSQL in the cloud 24/7 so users, logins, and complaints never disappear.
- **Cloudinary**: Cloud image storage (`res.cloudinary.com/dikhousw/...`) so uploaded photos and AI PNG overlays never break after server restarts.

---

## 4. Tech Stack Summary

| Layer | Technology Used | Role |
| :--- | :--- | :--- |
| **Frontend UI** | HTML5, CSS3, Vanilla JS | Responsive pages, modals, mobile menu, image previews |
| **Maps & Charts** | Leaflet.js, Chart.js | Bengaluru live map and SLA analytics charts |
| **Backend** | Python 3.11 + Django 5.2 + Gunicorn | Auth, role access control, forms, PDF export, APIs |
| **AI Detection** | YOLOv8s (ONNX Runtime) + OpenCV | Detects potholes, cracks, manholes & verifies repairs |
| **Database** | Neon PostgreSQL (`psycopg`, `dj-database-url`) | Permanent cloud storage for users, tickets, timelines |
| **Media Storage** | Cloudinary (`django-cloudinary-storage`) | Permanent cloud hosting for photos & AI PNG overlays |
| **Hosting** | Render + GitHub | Auto-deploys from `main` branch |

---

## 5. AI Model Training & Connection
- **Model**: Custom **YOLOv8s** exported to **ONNX** (`models/road_damage_yolov8.onnx`, 44.7 MB, runs via lightweight `onnxruntime`) + **RoadVision AI v4.0** (OpenCV fallback).
- **Training**: Trained locally in Python (`train_yolo.py`) on the Kaggle Road Damage Dataset (2,009 images: `pothole`, `crack`, `manhole`; 85/15 train/val split) using an NVIDIA GeForce RTX 5050 Laptop GPU for 50 epochs (`mAP50 = 0.565`).
- **Website Integration**:
  1. **Citizen Intake**: `analyze_road_image()` detects damage, renders a lossless PNG (`ai_<ticket>.png`), uploads both to Cloudinary, auto-assigns `GBA`/`BWSSB`/`NHAI`, and pops up the PNG detection modal.
  2. **Authority Repair Verification**: `verify_road_repair()` scans the after-repair photo — if potholes remain, resolution is blocked and the ticket stays `In Progress`.

---

## 6. Deployment & Citizen Data Flow
1. **Register & Login**: Citizen registers (5+ char password, 10-digit phone). Django hashes the password and saves it in **Neon PostgreSQL**.
2. **Submit Complaint**: Citizen uploads a photo + GPS pin. Django creates a Ticket ID.
3. **AI + Cloud Storage**: AI inspects the photo, creates the PNG overlay, uploads both to **Cloudinary**, and saves metadata in **Neon PostgreSQL**.
4. **Display on Frontend**: Citizen, Authority Officer, and Admin dashboards query Neon PostgreSQL, load images from Cloudinary, and render the Live Map, Analytics Charts, Detail Page, and PDF report.
