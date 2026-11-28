from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand

from main.models import (
    ROAD_CITY,
    ROAD_NH,
    Authority,
    DamageCategory,
    RoutingRule,
    UserProfile,
    Ward,
)


class Command(BaseCommand):
    help = "Create default authorities, wards, categories, routing rules, and user accounts."

    def handle(self, *args, **options):
        User = get_user_model()

        # 1. Authorities
        authorities_data = [
            {
                "code": "GBA",
                "name": "Greater Bengaluru Authority",
                "description": "Handles potholes, surface cracks, footpaths, and storm-water drain waterlogging on city roads.",
                "helpline": "080-22660000",
                "email": "gba-support@roadportal.local",
            },
            {
                "code": "BWSSB",
                "name": "Bangalore Water Supply & Sewerage Board",
                "description": "Handles sewage overflow, leaking/burst water pipelines, open manholes, and un-restored dug-up roads.",
                "helpline": "080-22238888",
                "email": "bwssb-support@roadportal.local",
            },
            {
                "code": "NHAI",
                "name": "National Highways Authority of India",
                "description": "Handles all road damage, waterlogging, and safety issues on National Highways (NH-44, NH-48, NH-75).",
                "helpline": "1033",
                "email": "nhai-support@roadportal.local",
            },
        ]
        authorities = {}
        for item in authorities_data:
            obj, _ = Authority.objects.update_or_create(code=item["code"], defaults=item)
            authorities[item["code"]] = obj

        # 2. Wards
        wards_data = [
            ("Koramangala", "South"),
            ("Indiranagar", "East"),
            ("Jayanagar", "South"),
            ("Whitefield", "East"),
            ("Yelahanka", "North"),
            ("Hebbal", "North"),
            ("Rajajinagar", "West"),
            ("Electronic City", "South"),
        ]
        for name, zone in wards_data:
            Ward.objects.get_or_create(name=name, defaults={"zone": zone})

        # 3. Damage Categories & Routing Rules
        categories_data = [
            ("Pothole", "High", "Deep or wide potholes on carriageway.", "GBA"),
            ("Surface Crack / Uneven Road", "Medium", "Alligator cracks, rutting, or uneven patching.", "GBA"),
            ("Storm-Drain Waterlogging", "Medium", "Rainwater stagnation due to blocked roadside drains.", "GBA"),
            ("Broken Footpath / Divider", "Low", "Damaged pedestrian kerb, median, or divider.", "GBA"),
            ("Sewage Overflow / Manhole", "High", "Overflowing sewage or damaged/open manhole cover.", "BWSSB"),
            ("Water Pipeline Leak", "High", "Burst or leaking underground water supply pipe.", "BWSSB"),
            ("Dug-up Road Not Restored", "Medium", "Road excavated for utility work and left unpaved.", "BWSSB"),
        ]
        for name, sev, desc, city_auth in categories_data:
            cat, _ = DamageCategory.objects.update_or_create(
                name=name, defaults={"default_severity": sev, "description": desc}
            )
            RoutingRule.objects.update_or_create(
                category=cat, road_type=ROAD_CITY, defaults={"authority": authorities[city_auth]}
            )
            RoutingRule.objects.update_or_create(
                category=cat, road_type=ROAD_NH, defaults={"authority": authorities["NHAI"]}
            )

        # 4. Super Admin
        admin_user, _ = User.objects.get_or_create(
            username="admin",
            defaults={"first_name": "Control Room Admin", "email": "admin@roadportal.local"},
        )
        admin_user.is_staff = True
        admin_user.is_superuser = True
        admin_user.set_password("admin123")
        admin_user.save()
        UserProfile.objects.update_or_create(
            user=admin_user,
            defaults={"role": UserProfile.ROLE_SUPER_ADMIN, "authority": None, "phone": "9845000001"},
        )

        # 5. Authority Officer Logins (one per authority)
        for code, pwd in [("gba", "gba123"), ("bwssb", "bwssb123"), ("nhai", "nhai123")]:
            auth_obj = authorities[code.upper()]
            u, _ = User.objects.get_or_create(
                username=code,
                defaults={"first_name": f"{auth_obj.code} Officer", "email": f"{code}@roadportal.local"},
            )
            u.is_staff = False
            u.is_superuser = False
            u.set_password(pwd)
            u.save()
            UserProfile.objects.update_or_create(
                user=u,
                defaults={"role": UserProfile.ROLE_OFFICER, "authority": auth_obj, "phone": "9845000010"},
            )

        # 6. Sample Citizens
        for uname, fname, pwd, phone in [
            ("citizen", "Ravi Kumar", "citizen123", "9845012345"),
            ("asha", "Asha Nair", "asha123", "9845054321"),
        ]:
            cu, _ = User.objects.get_or_create(
                username=uname,
                defaults={"first_name": fname, "email": f"{uname}@roadportal.local"},
            )
            cu.is_staff = False
            cu.is_superuser = False
            cu.set_password(pwd)
            cu.save()
            UserProfile.objects.update_or_create(
                user=cu,
                defaults={"role": UserProfile.ROLE_CITIZEN, "authority": None, "phone": phone},
            )

        self.stdout.write(
            self.style.SUCCESS(
                "Ready! Logins -> Super Admin: admin/admin123 | Officers: gba/gba123, bwssb/bwssb123, nhai/nhai123 | Citizens: citizen/citizen123, asha/asha123"
            )
        )
