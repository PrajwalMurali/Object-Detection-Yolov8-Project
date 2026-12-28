from io import BytesIO

from unittest.mock import patch

import cv2
import numpy as np
from django.contrib.auth import get_user_model
from django.core import mail
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.urls import reverse
from PIL import Image

from main.ai_detector import analyze_road_image

from main.models import (
    ROAD_CITY,
    ROAD_NH,
    Authority,
    Complaint,
    DamageCategory,
    Feedback,
    UserProfile,
    Ward,
)

User = get_user_model()


def make_test_image(name="test.png"):
    buf = BytesIO()
    Image.new("RGB", (20, 20), color=(255, 0, 0)).save(buf, format="PNG")
    return SimpleUploadedFile(name, buf.getvalue(), content_type="image/png")


class PortalWorkflowTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("create_default_users")

    def test_database_constraints(self):
        citizen = User.objects.get(username="citizen")
        cat = DamageCategory.objects.get(name="Pothole")
        ward = Ward.objects.first()

        # Invalid coordinates must fail CHECK constraint
        with self.assertRaises(IntegrityError), transaction.atomic():
            Complaint.objects.create(
                citizen=citizen, category=cat, ward=ward, road_type=ROAD_CITY,
                road_name="Test Road", latitude=50.0, longitude=77.5,
                description="Out of bounds test", severity="Medium",
            )

        # Officer without authority must fail CHECK constraint
        u = User.objects.create_user(username="bad_officer", password="secret")
        with self.assertRaises(IntegrityError), transaction.atomic():
            UserProfile.objects.create(user=u, role=UserProfile.ROLE_OFFICER, authority=None)

        # Rating outside 1..5 must fail CHECK constraint
        c = Complaint.objects.create(
            citizen=citizen, category=cat, ward=ward, road_type=ROAD_CITY,
            road_name="Good Road", latitude=12.97, longitude=77.59,
            description="Valid complaint for feedback check", severity="Low",
        )
        with self.assertRaises(IntegrityError), transaction.atomic():
            Feedback.objects.create(complaint=c, rating=6)

    def test_instant_citizen_registration(self):
        res = self.client.post(reverse("register"), {
            "username": "newcitizen",
            "first_name": "Kiran",
            "email": "kiran@example.com",
            "phone": "9845098450",
            "password1": "StrongPass123!",
            "password2": "StrongPass123!",
        })
        self.assertRedirects(res, reverse("complaint_create"))
        user = User.objects.get(username="newcitizen")
        self.assertEqual(user.profile.role, UserProfile.ROLE_CITIZEN)

    def test_end_to_end_routing_and_access_control(self):
        # 1. Citizen files a complaint
        self.client.login(username="citizen", password="citizen123")
        cat = DamageCategory.objects.get(name="Pothole")
        ward = Ward.objects.first()
        res = self.client.post(reverse("complaint_create"), {
            "reporter_name": "Prajwal M",
            "reporter_phone": "9845012345",
            "category": cat.pk,
            "road_type": ROAD_CITY,
            "road_name": "MG Road",
            "ward": ward.pk,
            "landmark": "Near Metro",
            "latitude": "12.975600",
            "longitude": "77.606600",
            "severity": "High",
            "description": "Large pothole near the pedestrian crossing.",
            "photo": make_test_image(),
        })
        complaint = Complaint.objects.get(road_name="MG Road")
        self.assertRedirects(res, reverse("complaint_detail", args=[complaint.pk]))
        self.assertEqual(complaint.suggested_authority.code, "GBA")

        # Citizen cannot access control room
        self.assertRedirects(self.client.get(reverse("control_dashboard"), follow=True), reverse("my_complaints"))

        # 2. Super Admin assigns to GBA
        self.client.login(username="admin", password="admin123")
        gba = Authority.objects.get(code="GBA")
        self.client.post(reverse("complaint_assign", args=[complaint.pk]), {
            "assigned_authority": gba.pk,
            "severity": "High",
            "remark": "Routing to GBA.",
        })
        complaint.refresh_from_db()
        self.assertEqual(complaint.status, Complaint.ASSIGNED)
        self.assertEqual(complaint.assigned_authority, gba)

        # 3. BWSSB officer cannot act on GBA complaint
        self.client.login(username="bwssb", password="bwssb123")
        forbidden = self.client.post(reverse("complaint_accept", args=[complaint.pk]), {"remark": "Try"})
        self.assertEqual(forbidden.status_code, 403)

        # 4. GBA officer accepts and resolves with after-photo
        self.client.login(username="gba", password="gba123")
        self.client.post(reverse("complaint_accept", args=[complaint.pk]), {"remark": "Team sent"})
        self.client.post(reverse("complaint_resolve", args=[complaint.pk]), {
            "remark": "Patched with hot-mix asphalt.",
            "resolution_photo": make_test_image("after.png"),
        })
        complaint.refresh_from_db()
        self.assertEqual(complaint.status, Complaint.RESOLVED)

        # 5. Citizen rates and closes
        self.client.login(username="citizen", password="citizen123")
        self.client.post(reverse("complaint_feedback", args=[complaint.pk]), {
            "rating": 5, "comment": "Smooth road now!",
        })
        complaint.refresh_from_db()
        self.assertEqual(complaint.status, Complaint.CLOSED)

    def test_ajax_endpoints(self):
        self.client.login(username="asha", password="asha123")
        cat = DamageCategory.objects.get(name="Pothole")
        res = self.client.get(reverse("api_suggest_authority"), {"category": cat.pk, "road_type": ROAD_NH})
        self.assertEqual(res.json()["code"], "NHAI")

        self.client.login(username="admin", password="admin123")
        analytics_res = self.client.get(reverse("api_analytics"))
        self.assertEqual(analytics_res.status_code, 200)
        self.assertIn("authorities", analytics_res.json())

    def test_citizen_isolation_and_ticket_tracker(self):
        citizen = User.objects.get(username="citizen")
        cat = DamageCategory.objects.get(name="Pothole")
        ward = Ward.objects.first()
        c = Complaint.objects.create(
            citizen=citizen, category=cat, ward=ward, road_type=ROAD_CITY,
            road_name="Private Citizen Road", latitude=12.97, longitude=77.59,
            description="Only owner should open detail page", severity="Medium",
        )

        # Another citizen ('asha') must NOT be able to view, edit, or delete citizen's complaint
        self.client.login(username="asha", password="asha123")
        detail_res = self.client.get(reverse("complaint_detail", args=[c.pk]), follow=True)
        self.assertRedirects(detail_res, reverse("my_complaints"))
        edit_res = self.client.get(reverse("complaint_edit", args=[c.pk]))
        self.assertEqual(edit_res.status_code, 302)

        # Public Ticket Tracker shows only public status
        track_res = self.client.get(reverse("track_ticket"), {"ticket": c.ticket_id})
        self.assertEqual(track_res.status_code, 200)
        self.assertContains(track_res, c.ticket_id)
        self.assertContains(track_res, "Private Citizen Road")

        # Master data CRUD persistence
        self.client.login(username="admin", password="admin123")
        self.client.post(reverse("master_create", args=["wards"]), {"name": "BTM Layout", "zone": "South"})
        self.assertTrue(Ward.objects.filter(name="BTM Layout").exists())
        btm = Ward.objects.get(name="BTM Layout")
        self.client.post(reverse("master_edit", args=["wards", btm.pk]), {"name": "BTM Layout", "zone": "South-East"})
        btm.refresh_from_db()
        self.assertEqual(btm.zone, "South-East")
        self.client.post(reverse("master_delete", args=["wards", btm.pk]))
        self.assertFalse(Ward.objects.filter(name="BTM Layout").exists())

        # Citizen can type a custom category & custom ward manually
        self.client.login(username="citizen", password="citizen123")
        custom_res = self.client.post(reverse("complaint_create"), {
            "reporter_name": "Murali",
            "reporter_phone": "8974562154",
            "custom_category": "Garbage Dumping",
            "road_type": ROAD_CITY,
            "road_name": "8th Cross Road",
            "custom_ward": "HSR Layout",
            "landmark": "Near BDA Complex",
            "latitude": "12.912100",
            "longitude": "77.644600",
            "severity": "Medium",
            "description": "Large pile of garbage blocking the footpath.",
            "photo": make_test_image("garbage.png"),
        })
        self.assertEqual(custom_res.status_code, 302)
        self.assertTrue(DamageCategory.objects.filter(name="Garbage Dumping").exists())
        self.assertTrue(Ward.objects.filter(name="HSR Layout").exists())

        # Citizen can download their own complaint PDF; another citizen cannot
        garbage_c = Complaint.objects.get(road_name="8th Cross Road")
        pdf_res = self.client.get(reverse("complaint_pdf", args=[garbage_c.pk]))
        self.assertEqual(pdf_res.status_code, 200)
        self.assertEqual(pdf_res["Content-Type"], "application/pdf")
        pdf_bytes = b"".join(pdf_res.streaming_content)
        self.assertTrue(pdf_bytes.startswith(b"%PDF"))

        self.client.login(username="asha", password="asha123")
        blocked_pdf = self.client.get(reverse("complaint_pdf", args=[garbage_c.pk]))
        self.assertEqual(blocked_pdf.status_code, 302)


def make_synthetic_pothole_upload(name="pothole.png"):
    """Create a 320x240 asphalt image with a large dark pothole crater."""
    img = np.full((240, 320, 3), 155, dtype=np.uint8)
    rng = np.random.default_rng(42)
    noise = rng.integers(-10, 11, size=img.shape, dtype=np.int16)
    img = np.clip(img.astype(np.int16) + noise, 0, 255).astype(np.uint8)
    cv2.ellipse(img, (160, 120), (85, 60), 10, 0, 360, (32, 32, 35), -1)
    cv2.ellipse(img, (160, 120), (85, 60), 10, 0, 360, (20, 20, 22), 3)
    ok, encoded = cv2.imencode(".png", img)
    assert ok
    return SimpleUploadedFile(name, encoded.tobytes(), content_type="image/png")


def make_synthetic_crack_upload(name="crack.png"):
    """Create a 320x240 asphalt image with multiple long branching surface cracks."""
    img = np.full((240, 320, 3), 165, dtype=np.uint8)
    cv2.line(img, (20, 40), (300, 190), (25, 25, 25), 2)
    cv2.line(img, (40, 200), (290, 60), (25, 25, 25), 2)
    cv2.line(img, (150, 20), (170, 220), (30, 30, 30), 2)
    ok, encoded = cv2.imencode(".png", img)
    assert ok
    return SimpleUploadedFile(name, encoded.tobytes(), content_type="image/png")


class RoadDamageAIAutoDispatchTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("create_default_users")

    def test_opencv_detector_on_pothole_and_crack(self):
        import tempfile
        with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as tmp:
            tmp.write(make_synthetic_pothole_upload().read())
            pothole_path = tmp.name
        result = analyze_road_image(pothole_path)
        self.assertIsNotNone(result)
        self.assertEqual(result.detected_damage_type, "Pothole")
        self.assertIn(result.severity_label, ["Medium", "High"])
        self.assertGreater(len(result.detections), 0)
        self.assertGreater(result.severity_score, 25.0)

        with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as tmp2:
            tmp2.write(make_synthetic_crack_upload().read())
            crack_path = tmp2.name
        crack_res = analyze_road_image(crack_path)
        self.assertIsNotNone(crack_res)
        self.assertEqual(crack_res.detected_damage_type, "Surface Crack / Uneven Road")

    def test_auto_assign_gba_nhai_bwssb_without_manual_work(self):
        self.client.login(username="citizen", password="citizen123")
        ward = Ward.objects.first()
        pothole_cat = DamageCategory.objects.get(name="Pothole")
        leak_cat = DamageCategory.objects.get(name="Water Pipeline Leak")

        # 1. City Road Pothole -> auto-assigned to GBA + email notification
        mail.outbox.clear()
        self.client.post(reverse("complaint_create"), {
            "reporter_name": "Ravi Kumar",
            "reporter_phone": "9845012345",
            "category": pothole_cat.pk,
            "road_type": ROAD_CITY,
            "road_name": "Auto GBA Road",
            "ward": ward.pk,
            "landmark": "Near Signal",
            "latitude": "12.971600",
            "longitude": "77.594600",
            "severity": "Low",
            "description": "Deep pothole detected on city road.",
            "photo": make_synthetic_pothole_upload("gba.png"),
        })
        c_gba = Complaint.objects.get(road_name="Auto GBA Road")
        self.assertTrue(c_gba.is_analyzed)
        self.assertEqual(c_gba.detected_damage_type, "Pothole")
        self.assertEqual(c_gba.status, Complaint.ASSIGNED)
        self.assertEqual(c_gba.assigned_authority.code, "GBA")
        self.assertTrue(c_gba.is_notified)
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn("gba-support@roadportal.local", mail.outbox[0].to)

        # 2. National Highway Pothole -> auto-assigned to NHAI
        mail.outbox.clear()
        self.client.post(reverse("complaint_create"), {
            "reporter_name": "Ravi Kumar",
            "reporter_phone": "9845012345",
            "category": pothole_cat.pk,
            "road_type": ROAD_NH,
            "road_name": "Auto NHAI Highway",
            "ward": ward.pk,
            "landmark": "Near Toll",
            "latitude": "12.845200",
            "longitude": "77.660200",
            "severity": "Low",
            "description": "Highway pothole near merge lane.",
            "photo": make_synthetic_pothole_upload("nhai.png"),
        })
        c_nhai = Complaint.objects.get(road_name="Auto NHAI Highway")
        self.assertEqual(c_nhai.status, Complaint.ASSIGNED)
        self.assertEqual(c_nhai.assigned_authority.code, "NHAI")
        self.assertTrue(c_nhai.is_notified)
        self.assertIn("nhai-support@roadportal.local", mail.outbox[0].to)

        # 3. City Road Water Pipeline Leak -> auto-assigned to BWSSB
        mail.outbox.clear()
        self.client.post(reverse("complaint_create"), {
            "reporter_name": "Ravi Kumar",
            "reporter_phone": "9845012345",
            "category": leak_cat.pk,
            "road_type": ROAD_CITY,
            "road_name": "Auto BWSSB Pipe Road",
            "ward": ward.pk,
            "landmark": "Near Tank",
            "latitude": "12.978400",
            "longitude": "77.640800",
            "severity": "Medium",
            "description": "Water pipeline leaking on main road.",
            "photo": make_synthetic_crack_upload("bwssb.png"),
        })
        c_bwssb = Complaint.objects.get(road_name="Auto BWSSB Pipe Road")
        self.assertEqual(c_bwssb.status, Complaint.ASSIGNED)
        self.assertEqual(c_bwssb.assigned_authority.code, "BWSSB")
        self.assertTrue(c_bwssb.is_notified)
        self.assertIn("bwssb-support@roadportal.local", mail.outbox[0].to)

    def test_minimal_citizen_submission_name_phone_gps_photo_only(self):
        self.client.login(username="citizen", password="citizen123")
        mail.outbox.clear()
        res = self.client.post(reverse("complaint_create"), {
            "reporter_name": "Prajwal",
            "reporter_phone": "9845012345",
            "latitude": "12.935200",
            "longitude": "77.624500",
            "photo": make_synthetic_pothole_upload("minimal.png"),
        })
        c = Complaint.objects.get(reporter_name="Prajwal", road_name__startswith="GPS Location")
        self.assertRedirects(res, reverse("complaint_detail", args=[c.pk]))
        self.assertTrue(c.is_analyzed)
        self.assertTrue(bool(c.ai_annotated_photo))
        self.assertEqual(c.detected_damage_type, "Pothole")
        self.assertEqual(c.status, Complaint.ASSIGNED)
        self.assertEqual(c.assigned_authority.code, "GBA")
        self.assertTrue(c.is_notified)

    def test_health_check_and_resolve_ai_edge_cases(self):
        health = self.client.get(reverse("health_check"))
        self.assertEqual(health.status_code, 200)
        self.assertEqual(health.json(), {"status": "ok"})

        citizen = User.objects.get(username="citizen")
        cat = DamageCategory.objects.get(name="Pothole")
        ward = Ward.objects.first()
        gba = Authority.objects.get(code="GBA")
        c = Complaint.objects.create(
            citizen=citizen,
            category=cat,
            ward=ward,
            road_type=ROAD_CITY,
            road_name="Resolve Edge Road",
            latitude=12.971600,
            longitude=77.594600,
            description="Testing AI repair verification edge cases.",
            severity="High",
            status=Complaint.IN_PROGRESS,
            assigned_authority=gba,
        )

        self.client.login(username="gba", password="gba123")
        with patch("main.views.verify_road_repair", return_value={
            "is_repaired": False,
            "model_version": "test-ai",
            "detected_damage_type": "Pothole",
            "severity_score": 78.0,
            "box_count": 1,
            "max_confidence": 0.88,
            "message": "Pothole still visible.",
        }):
            res_fail = self.client.post(reverse("complaint_resolve", args=[c.pk]), {
                "remark": "Attempted patch",
                "resolution_photo": make_test_image("still_broken.png"),
            }, follow=True)
        self.assertRedirects(res_fail, reverse("complaint_detail", args=[c.pk]))
        c.refresh_from_db()
        self.assertEqual(c.status, Complaint.IN_PROGRESS)
        self.assertContains(res_fail, "AI Repair Check Failed")

        with patch("main.views.verify_road_repair", side_effect=RuntimeError("corrupt mobile image")):
            res_fallback = self.client.post(reverse("complaint_resolve", args=[c.pk]), {
                "remark": "Completed asphalt repair",
                "resolution_photo": make_test_image("mobile_fallback.png"),
            }, follow=True)
        self.assertRedirects(res_fallback, reverse("complaint_detail", args=[c.pk]))
        c.refresh_from_db()
        self.assertEqual(c.status, Complaint.RESOLVED)
        self.assertContains(res_fallback, "AI Verified Repaired")

    def test_authority_queue_sorting_and_login_popup_order(self):
        from datetime import timedelta
        from django.utils import timezone

        citizen = User.objects.get(username="citizen")
        cat = DamageCategory.objects.get(name="Pothole")
        ward = Ward.objects.first()
        gba = Authority.objects.get(code="GBA")
        now = timezone.now()

        older = Complaint.objects.create(
            citizen=citizen,
            category=cat,
            ward=ward,
            road_type=ROAD_CITY,
            road_name="Older Queue Road",
            latitude=12.971600,
            longitude=77.594600,
            description="Older complaint due sooner.",
            severity="High",
            status=Complaint.ASSIGNED,
            assigned_authority=gba,
            created_at=now - timedelta(days=5),
            due_at=now - timedelta(days=3),
        )
        newer = Complaint.objects.create(
            citizen=citizen,
            category=cat,
            ward=ward,
            road_type=ROAD_CITY,
            road_name="Newest Queue Road",
            latitude=12.971700,
            longitude=77.594700,
            description="Most recent complaint due later.",
            severity="Medium",
            status=Complaint.ASSIGNED,
            assigned_authority=gba,
            created_at=now - timedelta(hours=1),
            due_at=now + timedelta(days=2),
        )

        # Login popup should show newest complaint first
        login_res = self.client.post(
            reverse("login"), {"username": "gba", "password": "gba123"}, follow=True
        )
        self.assertEqual(login_res.status_code, 200)
        body = login_res.content.decode()
        self.assertLess(body.index(newer.ticket_id), body.index(older.ticket_id))

        # Default authority dashboard sort is newest first (and shows red dot for pending work)
        auth_res = self.client.get(reverse("authority_dashboard"))
        self.assertContains(auth_res, 'class="nav-alert-dot"')
        self.assertEqual(auth_res.context["officer_alert_count"], 2)
        default_items = list(auth_res.context["complaints"])
        self.assertEqual([c.pk for c in default_items[:2]], [newer.pk, older.pk])

        # Queue sort (due soonest) puts older complaint first
        due_items = list(self.client.get(reverse("authority_dashboard"), {"sort": "due"}).context["complaints"])
        self.assertEqual([c.pk for c in due_items[:2]], [older.pk, newer.pk])

        # Severity sort puts High before Medium
        sev_items = list(self.client.get(reverse("authority_dashboard"), {"sort": "severity"}).context["complaints"])
        self.assertEqual([c.pk for c in sev_items[:2]], [older.pk, newer.pk])

    def test_single_page_pdf_embeds_storage_images_without_path(self):
        import re
        from types import SimpleNamespace
        from main.models import StatusUpdate
        from main.pdf_utils import build_complaint_pdf

        citizen = User.objects.get(username="citizen")
        cat = DamageCategory.objects.get(name="Pothole")
        ward = Ward.objects.first()
        gba = Authority.objects.get(code="GBA")
        c = Complaint.objects.create(
            citizen=citizen,
            category=cat,
            ward=ward,
            road_type=ROAD_CITY,
            road_name="1st Cross Road",
            landmark="St. Joseph's Indian High School",
            latitude=12.971600,
            longitude=77.594600,
            description="Citizen reported road damage on 1st Cross Road (City Road).",
            severity="High",
            status=Complaint.RESOLVED,
            assigned_authority=gba,
            is_analyzed=True,
            detected_damage_type="Pothole",
            severity_score=65.7,
            severity_label="High",
            ai_confidence=0.93,
            detected_cause="Severe pothole / deep asphalt deterioration.",
            model_version="RoadVision AI v4.0",
            photo=make_test_image("before.png"),
            ai_annotated_photo=make_test_image("ai_proof.png"),
            resolution_photo=make_test_image("after.png"),
        )
        for i in range(6):
            StatusUpdate.objects.create(
                complaint=c,
                actor=citizen,
                from_status=Complaint.IN_PROGRESS if i else "",
                to_status=Complaint.RESOLVED if i == 5 else Complaint.IN_PROGRESS,
                remark=f"Status update {i + 1} for PDF proof verification.",
            )

        # Simulate Cloudinary storage (no .path attribute, only .open("rb"))
        def _fake_cloudinary_field(raw_bytes):
            return SimpleNamespace(
                open=lambda mode="rb": BytesIO(raw_bytes),
                url="https://res.cloudinary.com/demo/image/upload/sample.jpg",
            )

        def _colored_png(rgb):
            b = BytesIO()
            Image.new("RGB", (60, 40), color=rgb).save(b, format="PNG")
            return b.getvalue()

        c.photo = _fake_cloudinary_field(_colored_png((220, 40, 40)))
        c.ai_annotated_photo = _fake_cloudinary_field(_colored_png((40, 180, 70)))
        c.resolution_photo = _fake_cloudinary_field(_colored_png((40, 90, 220)))

        pdf_bytes = build_complaint_pdf(c).read()
        self.assertTrue(pdf_bytes.startswith(b"%PDF"))
        # Must fit on a single page
        pages = re.findall(rb"/Type\s*/Page(?!s)\b", pdf_bytes)
        self.assertEqual(len(pages), 1)
        # Must embed all 3 image XObjects
        images = re.findall(rb"/Subtype\s*/Image\b", pdf_bytes)
        self.assertEqual(len(images), 3)

    def test_control_and_citizen_complaint_sorting(self):
        from datetime import timedelta
        from django.utils import timezone

        citizen = User.objects.get(username="citizen")
        cat = DamageCategory.objects.get(name="Pothole")
        ward = Ward.objects.first()
        now = timezone.now()

        c_old = Complaint.objects.create(
            citizen=citizen,
            category=cat,
            ward=ward,
            road_type=ROAD_CITY,
            road_name="Old Sort Street",
            latitude=12.971600,
            longitude=77.594600,
            description="Older complaint with High severity.",
            severity="High",
            status=Complaint.SUBMITTED,
            created_at=now - timedelta(days=4),
            due_at=now - timedelta(days=2),
        )
        c_new = Complaint.objects.create(
            citizen=citizen,
            category=cat,
            ward=ward,
            road_type=ROAD_CITY,
            road_name="New Sort Street",
            latitude=12.971800,
            longitude=77.594800,
            description="Newer complaint with Low severity.",
            severity="Low",
            status=Complaint.SUBMITTED,
            created_at=now - timedelta(minutes=15),
            due_at=now + timedelta(days=10),
        )

        # Citizen my_complaints sorting
        self.client.login(username="citizen", password="citizen123")
        my_default = list(self.client.get(reverse("my_complaints")).context["complaints"])
        self.assertEqual([c.pk for c in my_default[:2]], [c_new.pk, c_old.pk])
        my_oldest = list(self.client.get(reverse("my_complaints"), {"sort": "oldest"}).context["complaints"])
        self.assertEqual([c.pk for c in my_oldest[:2]], [c_old.pk, c_new.pk])
        my_sev = list(self.client.get(reverse("my_complaints"), {"sort": "severity"}).context["complaints"])
        self.assertEqual([c.pk for c in my_sev[:2]], [c_old.pk, c_new.pk])

        # Super Admin control_complaints sorting
        self.client.login(username="admin", password="admin123")
        ctrl_default = list(self.client.get(reverse("control_complaints")).context["page"])
        self.assertEqual([c.pk for c in ctrl_default[:2]], [c_new.pk, c_old.pk])
        ctrl_due = list(self.client.get(reverse("control_complaints"), {"sort": "due"}).context["page"])
        self.assertEqual([c.pk for c in ctrl_due[:2]], [c_old.pk, c_new.pk])
        ctrl_sev = list(self.client.get(reverse("control_complaints"), {"sort": "severity"}).context["page"])
        self.assertEqual([c.pk for c in ctrl_sev[:2]], [c_old.pk, c_new.pk])

        # Super Admin navbar shows red notification dot for new/unassigned complaints
        ctrl_page = self.client.get(reverse("control_dashboard"))
        self.assertContains(ctrl_page, 'class="nav-alert-dot"')
        self.assertEqual(ctrl_page.context["control_alert_count"], 2)

    def test_feedback_form_renders_on_closed_complaint_without_feedback(self):
        citizen = User.objects.get(username="citizen")
        cat = DamageCategory.objects.get(name="Pothole")
        ward = Ward.objects.first()
        c = Complaint.objects.create(
            citizen=citizen,
            category=cat,
            ward=ward,
            road_type=ROAD_CITY,
            road_name="Closed Feedback Road",
            latitude=12.971600,
            longitude=77.594600,
            description="Closed by admin before citizen rated.",
            severity="Medium",
            status=Complaint.CLOSED,
        )
        self.client.login(username="citizen", password="citizen123")
        detail = self.client.get(reverse("complaint_detail", args=[c.pk]))
        self.assertContains(detail, "Rate the Repair")
        self.assertContains(detail, reverse("complaint_feedback", args=[c.pk]))
        self.assertNotContains(detail, reverse("complaint_reopen", args=[c.pk]))

    def test_delete_missing_complaint_redirects_gracefully(self):
        self.client.login(username="admin", password="admin123")
        res = self.client.get(reverse("complaint_delete", args=[999999]), follow=True)
        self.assertRedirects(res, reverse("control_dashboard"))
        self.assertContains(res, "already been deleted")
