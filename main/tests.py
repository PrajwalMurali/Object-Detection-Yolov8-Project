from io import BytesIO

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.urls import reverse
from PIL import Image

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
