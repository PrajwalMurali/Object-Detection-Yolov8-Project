from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import BaseCommand
from django.utils import timezone

from main.models import (
    ROAD_CITY,
    ROAD_NH,
    Authority,
    Complaint,
    ComplaintSupport,
    DamageCategory,
    Feedback,
    StatusUpdate,
    Ward,
)


EXTRA_WARDS = [
    ("MG Road", "City"),
    ("Malleshwaram", "West"),
    ("Peenya", "West"),
    ("Marathahalli", "East"),
    ("RT Nagar", "North"),
    ("JP Nagar", "South"),
    ("Banashankari", "South"),
    ("BTM Layout", "South"),
]


class Command(BaseCommand):
    help = "Seed synthetic Bengaluru road-damage complaints, timelines, supports, and feedback."

    def add_arguments(self, parser):
        parser.add_argument(
            "--append",
            action="store_true",
            help="Append synthetic complaints even if complaints already exist in the database.",
        )

    def handle(self, *args, **options):
        call_command("create_default_users")

        if Complaint.objects.exists() and not options["append"]:
            self.stdout.write(self.style.WARNING("Complaints already exist; pass --append to add more synthetic data."))
            return

        for ward_name, zone in EXTRA_WARDS:
            Ward.objects.get_or_create(name=ward_name, defaults={"zone": zone})

        User = get_user_model()
        citizen = User.objects.get(username="citizen")
        asha = User.objects.get(username="asha")
        admin = User.objects.get(username="admin")
        officers = {
            "GBA": User.objects.get(username="gba"),
            "BWSSB": User.objects.get(username="bwssb"),
            "NHAI": User.objects.get(username="nhai"),
        }
        auths = {a.code: a for a in Authority.objects.all()}
        cats = {c.name: c for c in DamageCategory.objects.all()}
        wards = {w.name: w for w in Ward.objects.all()}

        now = timezone.now()

        # (category, road_type, road_name, ward_name, landmark, lat, lng, severity, status, assigned_auth, days_ago, description)
        samples = [
            ("Pothole", ROAD_CITY, "80 Feet Road", "Koramangala", "Near Sony World Signal", 12.9352, 77.6245, "High", "Submitted", None, 1, "Deep crater pothole causing two-wheeler skids near the junction."),
            ("Water Pipeline Leak", ROAD_CITY, "100 Feet Road", "Indiranagar", "Opposite CMH Hospital", 12.9784, 77.6408, "High", "Submitted", None, 0.5, "Main water pipe leaking continuously and flooding the left lane."),
            ("Pothole", ROAD_NH, "NH-44 Hosur Road", "Electronic City", "Near Toll Plaza", 12.8452, 77.6602, "High", "Assigned", "NHAI", 3, "Multiple potholes on the highway service merge lane."),
            ("Sewage Overflow / Manhole", ROAD_CITY, "4th Block Main Road", "Jayanagar", "Near Cool Joint", 12.9299, 77.5838, "High", "In Progress", "BWSSB", 4, "Broken manhole cover with sewage overflowing onto the carriageway."),
            ("Storm-Drain Waterlogging", ROAD_CITY, "ITPL Main Road", "Whitefield", "Near Hoodi Circle", 12.9915, 77.7159, "Medium", "Assigned", "GBA", 2, "Knee-deep water stagnation after evening rain."),
            ("Dug-up Road Not Restored", ROAD_CITY, "Dr. Rajkumar Road", "Rajajinagar", "Near Orion Mall", 13.0110, 77.5549, "Medium", "In Progress", "BWSSB", 6, "Trench dug for pipeline replacement left unpaved for 2 weeks."),
            ("Surface Crack / Uneven Road", ROAD_NH, "NH-44 Airport Road", "Hebbal", "Near Esteem Mall Flyover", 13.0499, 77.5916, "High", "Resolved", "NHAI", 5, "Severe rutting and surface cracks on flyover ramp."),
            ("Pothole", ROAD_CITY, "BBMP Main Road", "Yelahanka", "Near Mother Dairy Circle", 13.1007, 77.5963, "Medium", "Closed", "GBA", 12, "Cluster of potholes patched and resurfaced."),
            ("Broken Footpath / Divider", ROAD_CITY, "12th Main Road", "Indiranagar", "Near Metro Station", 12.9788, 77.6382, "Low", "Closed", "GBA", 20, "Collapsed pedestrian slab replaced."),
            ("Sewage Overflow / Manhole", ROAD_NH, "NH-75 Old Madras Road", "Whitefield", "Near KR Puram Bridge", 13.0012, 77.6954, "High", "Returned", "BWSSB", 2, "Waterlogging along highway median."),
            ("Water Pipeline Leak", ROAD_CITY, "Outer Ring Road", "BTM Layout", "Near Silk Board Junction", 12.9177, 77.6238, "High", "Reopened", "BWSSB", 8, "Leak restarted two days after initial patch."),
            ("Pothole", ROAD_CITY, "9th Main Road", "Jayanagar", "Near Bus Stand", 12.9250, 77.5938, "Low", "Rejected", None, 4, "Duplicate of an already active ticket."),
            ("Pothole", ROAD_NH, "NH-48 Tumkur Road", "Peenya", "Near Peenya Industrial Metro", 13.0329, 77.5273, "High", "In Progress", "NHAI", 3, "Heavy truck traffic caused deep wheel-track potholes near toll approach."),
            ("Storm-Drain Waterlogging", ROAD_NH, "NH-44 Bellary Road", "RT Nagar", "Near Mekhri Circle Underpass", 13.0135, 77.5835, "Medium", "Submitted", None, 1, "Drainage grate blocked on highway underpass ramp."),
            ("Broken Footpath / Divider", ROAD_CITY, "Sampige Road", "Malleshwaram", "Near 8th Cross Market", 13.0031, 77.5712, "Medium", "Assigned", "GBA", 8, "Damaged granite footpath kerb creating trip hazard for pedestrians."),
            ("Dug-up Road Not Restored", ROAD_CITY, "Outer Ring Road", "Marathahalli", "Near Karthik Nagar Flyover", 12.9592, 77.7010, "High", "Assigned", "BWSSB", 4, "Utility cut across two lanes left with loose gravel."),
            ("Surface Crack / Uneven Road", ROAD_CITY, "Church Street", "MG Road", "Near Brigade Road Junction", 12.9752, 77.6066, "Low", "Resolved", "GBA", 9, "Uneven cobblestone/asphalt patch leveled."),
            ("Water Pipeline Leak", ROAD_CITY, "24th Main Road", "JP Nagar", "Near 6th Phase Water Tank", 12.9063, 77.5857, "Medium", "Closed", "BWSSB", 14, "Valve leak repaired and road surface tarred."),
            ("Pothole", ROAD_CITY, "100 Feet Ring Road", "Banashankari", "Near Devegowda Petrol Bunk", 12.9255, 77.5468, "High", "In Progress", "GBA", 5, "Wide pothole at bus bay slowing peak-hour traffic."),
        ]

        severity_scores = {"High": 84.5, "Medium": 58.0, "Low": 31.0}

        for idx, (cat_name, r_type, road, ward_name, landmark, lat, lng, sev, status, auth_code, days_ago, desc) in enumerate(samples):
            created = now - timedelta(days=days_ago)
            suggested = (
                auths["NHAI"]
                if r_type == ROAD_NH
                else (
                    auths["BWSSB"]
                    if cat_name in ["Sewage Overflow / Manhole", "Water Pipeline Leak", "Dug-up Road Not Restored"]
                    else auths["GBA"]
                )
            )
            c = Complaint(
                citizen=citizen if idx % 2 == 0 else asha,
                reporter_name="Citizen Reporter" if idx % 2 == 0 else "Asha Nair",
                reporter_phone="9845012345" if idx % 2 == 0 else "9845067890",
                category=cats[cat_name],
                ward=wards[ward_name],
                road_type=r_type,
                road_name=road,
                landmark=landmark,
                latitude=lat,
                longitude=lng,
                description=desc,
                severity=sev,
                status=status,
                suggested_authority=suggested,
                assigned_authority=auths[auth_code] if auth_code else None,
                created_at=created,
                assigned_at=created + timedelta(hours=2) if auth_code else None,
                resolved_at=created + timedelta(hours=20) if status in ["Resolved", "Closed"] else None,
                detected_damage_type=cat_name,
                detected_cause="Subsurface moisture & heavy axle load wear" if r_type == ROAD_NH else "Utility trenching / monsoon runoff",
                severity_score=severity_scores[sev],
                severity_label=sev,
                ai_confidence=0.89 if sev == "High" else (0.82 if sev == "Medium" else 0.76),
                model_version="roadguard-v1",
                is_analyzed=True,
                analyzed_at=created + timedelta(minutes=1),
                is_notified=bool(auth_code),
            )
            c.save()

            StatusUpdate.objects.create(
                complaint=c,
                actor=c.citizen,
                from_status="",
                to_status=Complaint.SUBMITTED,
                remark="Complaint registered by citizen.",
                created_at=created,
            )
            if auth_code:
                StatusUpdate.objects.create(
                    complaint=c,
                    actor=admin,
                    from_status=Complaint.SUBMITTED,
                    to_status=Complaint.ASSIGNED,
                    remark=f"Assigned to {auths[auth_code].name}.",
                    created_at=created + timedelta(hours=2),
                )
            if status in ["In Progress", "Resolved", "Closed", "Reopened"]:
                StatusUpdate.objects.create(
                    complaint=c,
                    actor=officers[auth_code],
                    from_status=Complaint.ASSIGNED,
                    to_status=Complaint.IN_PROGRESS,
                    remark="Inspection team dispatched.",
                    created_at=created + timedelta(hours=6),
                )
            if status in ["Resolved", "Closed"]:
                StatusUpdate.objects.create(
                    complaint=c,
                    actor=officers[auth_code],
                    from_status=Complaint.IN_PROGRESS,
                    to_status=Complaint.RESOLVED,
                    remark="Repair completed and road reopened for traffic.",
                    created_at=created + timedelta(hours=20),
                )
            if status == "Closed":
                StatusUpdate.objects.create(
                    complaint=c,
                    actor=c.citizen,
                    from_status=Complaint.RESOLVED,
                    to_status=Complaint.CLOSED,
                    remark="Citizen confirmed repair.",
                    created_at=created + timedelta(hours=24),
                )
                Feedback.objects.create(
                    complaint=c,
                    rating=5 if idx % 2 == 0 else 4,
                    comment="Quick response and neat repair work.",
                    created_at=created + timedelta(hours=24),
                )
            if status == "Returned":
                StatusUpdate.objects.create(
                    complaint=c,
                    actor=officers[auth_code],
                    from_status=Complaint.ASSIGNED,
                    to_status=Complaint.RETURNED,
                    remark="Not our jurisdiction: falls on National Highway.",
                    created_at=created + timedelta(hours=5),
                )
            if status == "Reopened":
                StatusUpdate.objects.create(
                    complaint=c,
                    actor=c.citizen,
                    from_status=Complaint.RESOLVED,
                    to_status=Complaint.REOPENED,
                    remark="Water seepage is still visible.",
                    created_at=created + timedelta(hours=28),
                )
            if status == "Rejected":
                StatusUpdate.objects.create(
                    complaint=c,
                    actor=admin,
                    from_status=Complaint.SUBMITTED,
                    to_status=Complaint.REJECTED,
                    remark="Duplicate complaint.",
                    created_at=created + timedelta(hours=3),
                )

            if c.is_open:
                other = asha if c.citizen == citizen else citizen
                ComplaintSupport.objects.get_or_create(complaint=c, user=other)

        self.stdout.write(self.style.SUCCESS(f"Seeded {len(samples)} synthetic complaints successfully."))
