"""Role helpers and server-side access-control decorators."""
from functools import wraps

from django.contrib import messages
from django.contrib.auth.views import redirect_to_login
from django.db.models import Q
from django.shortcuts import redirect

from .models import Complaint, UserProfile


def get_profile(user):
    """Return the user's profile, creating one if it is missing."""
    if not user.is_authenticated:
        return None
    try:
        return user.profile
    except UserProfile.DoesNotExist:
        role = UserProfile.ROLE_SUPER_ADMIN if user.is_superuser else UserProfile.ROLE_CITIZEN
        return UserProfile.objects.create(user=user, role=role)


def get_role(user):
    profile = get_profile(user)
    return profile.role if profile else None


def role_required(*roles):
    """Allow the view only for logged-in users whose role is in ``roles``."""

    def decorator(view_func):
        @wraps(view_func)
        def wrapper(request, *args, **kwargs):
            if not request.user.is_authenticated:
                return redirect_to_login(request.get_full_path())
            if get_role(request.user) not in roles:
                messages.error(request, "You do not have permission to access that page.")
                return redirect("dashboard")
            return view_func(request, *args, **kwargs)

        return wrapper

    return decorator


citizen_required = role_required(UserProfile.ROLE_CITIZEN)
super_admin_required = role_required(UserProfile.ROLE_SUPER_ADMIN)
officer_required = role_required(UserProfile.ROLE_OFFICER)
staff_roles_required = role_required(UserProfile.ROLE_SUPER_ADMIN, UserProfile.ROLE_OFFICER)


def user_role(request):
    """Template context processor exposing ``role``, ``user_authority``, ``user_profile``, and ``nav_profile_form``."""
    profile = get_profile(request.user) if hasattr(request, "user") else None
    nav_profile_form = None
    if profile is not None:
        from .forms import UserProfileForm
        nav_profile_form = UserProfileForm(initial={
            "full_name": request.user.first_name or request.user.username,
            "phone": profile.phone or "",
            "date_of_birth": profile.date_of_birth,
            "address": profile.address or "",
        })
    login_popup = None
    if profile is not None and request.method == "GET":
        login_popup = request.session.pop("login_popup", None)
    control_alert_count = 0
    officer_alert_count = 0
    if profile is not None and profile.role == UserProfile.ROLE_SUPER_ADMIN:
        control_alert_count = Complaint.objects.filter(
            Q(status__in=[Complaint.SUBMITTED, Complaint.RETURNED])
            | Q(assigned_authority__isnull=True, status__in=Complaint.OPEN_STATUSES)
        ).distinct().count()
    elif profile is not None and profile.role == UserProfile.ROLE_OFFICER and profile.authority:
        officer_alert_count = Complaint.objects.filter(
            assigned_authority=profile.authority,
            status__in=[Complaint.ASSIGNED, Complaint.REOPENED],
        ).count()
    return {
        "role": profile.role if profile else None,
        "user_authority": profile.authority if profile else None,
        "user_profile": profile,
        "nav_profile_form": nav_profile_form,
        "login_popup": login_popup,
        "control_alert_count": control_alert_count,
        "officer_alert_count": officer_alert_count,
    }

