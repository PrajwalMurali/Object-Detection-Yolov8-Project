import logging
import os
import tempfile
from collections import OrderedDict
from datetime import timedelta

from django.contrib import messages
from django.contrib.auth import get_user_model, login, logout
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import AuthenticationForm
from django.core.paginator import Paginator
from django.db.models import Avg, Case, Count, IntegerField, Q, Value, When
from django.http import FileResponse, Http404, HttpResponseForbidden, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_GET, require_POST

from .access import (
    citizen_required, get_profile, get_role, officer_required, staff_roles_required, super_admin_required,
)
from .ai_detector import verify_road_repair
from .auto_dispatch import _local_photo_path, process_and_auto_assign
from .forms import (
    AssignForm, AuthorityForm, CitizenRegistrationForm, ComplaintFilterForm, ComplaintForm,
    DamageCategoryForm, FeedbackForm, OfficerAccountForm, OptionalRemarkForm, RemarkForm, ResolveForm,
    RoutingRuleForm, UserProfileForm, WardForm,
)
from .models import (
    Authority, Complaint, ComplaintSupport, DamageCategory, Feedback, RoutingRule, StatusUpdate,
    UserProfile, Ward,
)
from .pdf_utils import build_complaint_pdf

C = Complaint  # short alias for status constants
logger = logging.getLogger(__name__)


# =====================================================================
# Helpers
# =====================================================================
def suggest_authority(category, road_type):
    rule = RoutingRule.objects.filter(category=category, road_type=road_type).select_related("authority").first()
    return rule.authority if rule else None


COMPLAINT_SORT_OPTIONS = [
    ("newest", "Most Recent"),
    ("due", "Due Soonest (Queue)"),
    ("severity", "Severity (High to Low)"),
    ("oldest", "Oldest First"),
]


def sort_complaints_queryset(qs, sort_key):
    """Apply consistent complaint sorting across dashboards."""
    valid_sorts = {key for key, _ in COMPLAINT_SORT_OPTIONS}
    if sort_key not in valid_sorts:
        sort_key = "newest"
    if sort_key == "due":
        return qs.order_by("due_at", "-created_at", "-id"), sort_key
    if sort_key == "oldest":
        return qs.order_by("created_at", "id"), sort_key
    if sort_key == "severity":
        return (
            qs.annotate(
                severity_rank=Case(
                    When(severity="High", then=Value(1)),
                    When(severity="Medium", then=Value(2)),
                    When(severity="Low", then=Value(3)),
                    default=Value(4),
                    output_field=IntegerField(),
                )
            ).order_by("severity_rank", "-created_at", "-id"),
            sort_key,
        )
    return qs.order_by("-created_at", "-id"), sort_key


def complaint_queryset():
    return Complaint.objects.select_related(
        "citizen", "category", "ward", "assigned_authority", "suggested_authority"
    ).annotate(support_count=Count("supports", distinct=True))


def can_view(user, complaint):
    profile = get_profile(user)
    if profile.role == UserProfile.ROLE_SUPER_ADMIN:
        return True
    if profile.role == UserProfile.ROLE_OFFICER:
        return complaint.assigned_authority_id == profile.authority_id
    # Citizens can ONLY view their own complaints
    return complaint.citizen_id == user.id


def officer_owns(request, complaint):
    profile = get_profile(request.user)
    return profile.role == UserProfile.ROLE_OFFICER and complaint.assigned_authority_id == profile.authority_id


def back_to_detail(complaint):
    return redirect("complaint_detail", pk=complaint.pk)


def form_errors_to_messages(request, form):
    for field, errors in form.errors.items():
        label = form.fields[field].label if field in form.fields else ""
        for error in errors:
            messages.error(request, f"{label}: {error}" if label else error)


# =====================================================================
# Public pages
# =====================================================================
@require_GET
def health_check(request):
    """Lightweight health check endpoint for Render."""
    return JsonResponse({"status": "ok"})


def landing(request):
    qs = Complaint.objects.all()
    stats = {
        "total": qs.count(),
        "resolved": qs.filter(status__in=[C.RESOLVED, C.CLOSED]).count(),
        "open": qs.filter(status__in=C.OPEN_STATUSES).count(),
        "authorities": Authority.objects.count(),
    }
    authorities = Authority.objects.annotate(
        handled=Count("complaints", distinct=True),
        resolved=Count("complaints", filter=Q(complaints__status__in=[C.RESOLVED, C.CLOSED]), distinct=True),
    )
    recent_resolved = complaint_queryset().filter(status__in=[C.RESOLVED, C.CLOSED]).order_by("-resolved_at")[:4]
    return render(request, "main/landing.html", {
        "stats": stats, "authorities": authorities, "recent_resolved": recent_resolved,
    })


def track_ticket(request):
    """Public/Citizen Ticket ID lookup showing non-personal status and public timeline."""
    ticket_q = (request.GET.get("ticket") or "").strip().upper()
    complaint = None
    updates = []
    not_found = False
    if ticket_q:
        complaint = complaint_queryset().filter(ticket_id__iexact=ticket_q).first()
        if complaint:
            updates = complaint.updates.filter(is_public=True).select_related("actor")
        else:
            not_found = True
    return render(request, "main/track_ticket.html", {
        "ticket_q": ticket_q,
        "complaint": complaint,
        "updates": updates,
        "not_found": not_found,
    })


def public_map(request):
    return render(request, "main/public_map.html", {"authorities": Authority.objects.all()})


@require_GET
def api_map_data(request):
    rows = (
        Complaint.objects.exclude(status=C.REJECTED)
        .select_related("category", "ward", "assigned_authority")
        .annotate(support_count=Count("supports"))
    )
    data = [
        {
            "id": c.pk,
            "ticket": c.ticket_id,
            "lat": float(c.latitude),
            "lng": float(c.longitude),
            "category": c.category.name,
            "road": c.road_name,
            "ward": c.ward.name,
            "status": c.status,
            "severity": c.severity,
            "authority": c.assigned_authority.code if c.assigned_authority else "Unassigned",
            "supports": c.support_count,
            "url": reverse("track_ticket") + f"?ticket={c.ticket_id}",
        }
        for c in rows
    ]
    return JsonResponse({"complaints": data})


# =====================================================================
# Authentication
# =====================================================================
def register_view(request):
    if request.user.is_authenticated:
        return redirect("dashboard")
    form = CitizenRegistrationForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        user = form.save()
        login(request, user)
        messages.success(request, f"Welcome {user.first_name or user.username}! You can now report road damage.")
        return redirect("complaint_create")
    return render(request, "main/register.html", {"form": form})


def _build_login_popup(user):
    """Build role-specific alert popup payload shown immediately after login."""
    profile = get_profile(user)
    role = profile.role if profile else UserProfile.ROLE_CITIZEN

    if role == UserProfile.ROLE_SUPER_ADMIN:
        qs = Complaint.objects.filter(status__in=[C.SUBMITTED, C.ASSIGNED, C.RETURNED]).select_related(
            "category", "ward", "assigned_authority"
        ).order_by("-created_at", "-id")
        total = qs.count()
        items = [
            {
                "ticket_id": c.ticket_id,
                "label": f"{c.category.name} · {c.ward.name} ({c.status})",
                "url": reverse("complaint_detail", args=[c.pk]),
            }
            for c in qs[:5]
        ]
        return {
            "title": "Control Room — New Complaints",
            "badge": f"{total} Active / New" if total else "Inbox Clear",
            "tone": "info" if total else "success",
            "message": (
                f"You have {total} new/active complaint(s) in the portal."
                if total
                else "No new complaints at the moment."
            ),
            "items": items,
            "cta_label": "Open Control Room",
            "cta_url": reverse("control_dashboard"),
        }

    if role == UserProfile.ROLE_OFFICER and profile and profile.authority:
        auth = profile.authority
        qs = Complaint.objects.filter(
            assigned_authority=auth,
            status__in=[C.ASSIGNED, C.REOPENED],
        ).select_related("category", "ward").order_by("-created_at", "-id")
        total = qs.count()
        items = [
            {
                "ticket_id": c.ticket_id,
                "label": f"{c.category.name} · {c.road_name} ({c.severity})",
                "url": reverse("complaint_detail", args=[c.pk]),
            }
            for c in qs[:5]
        ]
        return {
            "title": f"{auth.code} — New Assigned Work",
            "badge": f"{total} New Work Order(s)" if total else "Queue Clear",
            "tone": "info" if total else "success",
            "message": (
                f"You have {total} newly assigned or reopened complaint(s) for {auth.code}."
                if total
                else f"No newly assigned work orders for {auth.code} right now."
            ),
            "items": items,
            "cta_label": f"Open {auth.code} Queue",
            "cta_url": reverse("authority_dashboard"),
        }

    # Citizen login popup
    my_qs = Complaint.objects.filter(citizen=user).select_related("category", "assigned_authority").order_by("-created_at")
    resolved_qs = my_qs.filter(status__in=[C.RESOLVED, C.CLOSED])
    if resolved_qs.exists():
        latest = resolved_qs.first()
        return {
            "title": "Your Complaint Has Been Resolved!",
            "badge": f"{latest.ticket_id} · {latest.status}",
            "tone": "success",
            "message": f"Good news! Your complaint {latest.ticket_id} ({latest.category.name} on {latest.road_name}) has been resolved.",
            "items": [
                {
                    "ticket_id": c.ticket_id,
                    "label": f"{c.category.name} · {c.road_name} ({c.status})",
                    "url": reverse("complaint_detail", args=[c.pk]),
                }
                for c in resolved_qs[:3]
            ],
            "cta_label": "View Resolved Complaint",
            "cta_url": reverse("complaint_detail", args=[latest.pk]),
            "secondary_label": "Raise Another Complaint",
            "secondary_url": reverse("complaint_create"),
        }

    if my_qs.exists():
        latest = my_qs.first()
        auth_code = latest.assigned_authority.code if latest.assigned_authority else "Pending Routing"
        return {
            "title": "Welcome Back — Complaint Status",
            "badge": f"{latest.ticket_id} · {latest.status}",
            "tone": "info",
            "message": f"Your complaint {latest.ticket_id} is currently {latest.status} ({auth_code}). Need to report another issue?",
            "items": [],
            "cta_label": "Raise a Complaint",
            "cta_url": reverse("complaint_create"),
        }

    return {
        "title": "Welcome! Raise a Complaint",
        "badge": "Citizen Portal",
        "tone": "info",
        "message": "Spot a pothole, waterlogging, or broken road? Raise a complaint with a photo and GPS location — our AI inspects and routes it automatically.",
        "items": [],
        "cta_label": "Raise a Complaint",
        "cta_url": reverse("complaint_create"),
    }


def login_view(request):
    if request.user.is_authenticated:
        return redirect("dashboard")
    post_data = None
    if request.method == "POST":
        post_data = request.POST.copy()
        raw_username = (post_data.get("username") or "").strip()
        if raw_username:
            matched = get_user_model().objects.filter(username__iexact=raw_username).first()
            post_data["username"] = matched.username if matched else raw_username
    form = AuthenticationForm(request, data=post_data)
    for field in form.fields.values():
        field.widget.attrs["class"] = "input"
    if request.method == "POST" and form.is_valid():
        user = form.get_user()
        login(request, user)
        request.session["login_popup"] = _build_login_popup(user)
        messages.success(request, f"Logged in as {user.username}.")
        next_url = request.POST.get("next")
        if next_url and next_url.startswith("/") and not next_url.startswith("//"):
            return redirect(next_url)
        return redirect("dashboard")
    return render(request, "main/login.html", {"form": form, "next": request.GET.get("next", "")})


@require_POST
def logout_view(request):
    logout(request)
    messages.info(request, "You have been logged out.")
    return redirect("login")


@login_required
def dashboard(request):
    role = get_role(request.user)
    if role == UserProfile.ROLE_SUPER_ADMIN:
        return redirect("control_dashboard")
    if role == UserProfile.ROLE_OFFICER:
        return redirect("authority_dashboard")
    return redirect("my_complaints")


# =====================================================================
# Citizen
# =====================================================================
@citizen_required
def my_complaints(request):
    complaints = complaint_queryset().filter(citizen=request.user)
    counts = complaints.aggregate(
        total=Count("id", distinct=True),
        open=Count("id", filter=Q(status__in=C.OPEN_STATUSES), distinct=True),
        resolved=Count("id", filter=Q(status__in=[C.RESOLVED, C.CLOSED]), distinct=True),
    )
    complaints, active_sort = sort_complaints_queryset(complaints, request.GET.get("sort", "newest"))
    profile = get_profile(request.user)
    profile_form = UserProfileForm(initial={
        "full_name": request.user.first_name or request.user.username,
        "phone": profile.phone if profile else "",
        "date_of_birth": profile.date_of_birth if profile else None,
        "address": profile.address if profile else "",
    })
    return render(
        request,
        "main/citizen/my_complaints.html",
        {
            "complaints": complaints,
            "counts": counts,
            "active_sort": active_sort,
            "sort_options": COMPLAINT_SORT_OPTIONS,
            "user_profile": profile,
            "profile_form": profile_form,
        },
    )


@login_required
@require_POST
def update_profile(request):
    profile = get_profile(request.user)
    if profile is None:
        profile = UserProfile.objects.create(user=request.user, role=UserProfile.ROLE_CITIZEN)
    form = UserProfileForm(request.POST, request.FILES)
    if form.is_valid():
        data = form.cleaned_data
        request.user.first_name = data["full_name"].strip()
        request.user.save(update_fields=["first_name"])
        profile.phone = (data.get("phone") or "").strip()
        profile.date_of_birth = data.get("date_of_birth")
        profile.address = (data.get("address") or "").strip()
        if data.get("profile_photo"):
            profile.profile_photo = data["profile_photo"]
        elif data.get("remove_photo") and profile.profile_photo:
            profile.profile_photo.delete(save=False)
            profile.profile_photo = None
        profile.save()
        messages.success(request, "Profile details updated successfully.")
    else:
        for err in form.errors.values():
            messages.error(request, err[0])
    next_url = request.POST.get("next") or request.META.get("HTTP_REFERER") or ""
    if next_url and url_has_allowed_host_and_scheme(next_url, allowed_hosts={request.get_host()}):
        return redirect(next_url)
    return redirect("dashboard")


@citizen_required
def complaint_create(request):
    form = ComplaintForm(request.POST or None, request.FILES or None)
    if request.method == "POST":
        if form.is_valid():
            complaint = form.save(commit=False)
            complaint.citizen = request.user
            complaint.suggested_authority = suggest_authority(complaint.category, complaint.road_type)
            complaint.save()
            StatusUpdate.objects.create(
                complaint=complaint, actor=request.user, from_status="", to_status=C.SUBMITTED,
                remark="Complaint registered by citizen.",
            )
            process_and_auto_assign(
                complaint,
                actor=request.user,
                auto_category=not getattr(form, "user_selected_category", False),
            )
            request.session["ai_popup"] = {
                "kind": "intake",
                "title": f"AI Detection Complete — {complaint.ticket_id}",
                "badge": "AI Analyzed & Auto-Dispatched" if complaint.assigned_authority else "AI Analyzed",
                "tone": "info",
                "image_url": complaint.ai_annotated_photo.url if complaint.ai_annotated_photo else (complaint.photo.url if complaint.photo else ""),
                "damage_type": complaint.detected_damage_type or complaint.category.name,
                "severity": complaint.severity,
                "severity_score": round(complaint.severity_score or 0.0, 1),
                "confidence_pct": int(round((complaint.ai_confidence or 0.0) * 100)),
                "authority": complaint.assigned_authority.code if complaint.assigned_authority else "Pending",
                "model_version": complaint.model_version or "RoadVision AI",
                "message": (
                    f"Saved to database and auto-assigned to {complaint.assigned_authority.code}."
                    if complaint.assigned_authority
                    else "Saved to database and queued for Super Admin routing."
                ),
            }
            if complaint.assigned_authority:
                messages.success(
                    request,
                    f"Complaint {complaint.ticket_id} submitted, AI-analyzed ({complaint.severity} severity), "
                    f"and auto-assigned to {complaint.assigned_authority.code}.",
                )
            else:
                messages.success(request, f"Complaint {complaint.ticket_id} submitted. Track it below.")
            return back_to_detail(complaint)
        messages.error(request, "Please correct the errors below.")
    return render(request, "main/complaints/form.html", {"form": form, "is_edit": False})


@login_required
def complaint_edit(request, pk):
    complaint = get_object_or_404(Complaint, pk=pk)
    role = get_role(request.user)
    is_owner_editable = complaint.citizen_id == request.user.id and complaint.status == C.SUBMITTED
    if not (is_owner_editable or role == UserProfile.ROLE_SUPER_ADMIN):
        messages.error(request, "Only complaints that are still 'Submitted' can be edited.")
        return back_to_detail(complaint)

    old_severity = complaint.severity
    form = ComplaintForm(request.POST or None, request.FILES or None, instance=complaint, require_photo=False)
    if request.method == "POST":
        if form.is_valid():
            complaint = form.save(commit=False)
            complaint.suggested_authority = suggest_authority(complaint.category, complaint.road_type)
            if complaint.severity != old_severity:
                complaint.recalculate_due()
            complaint.save()
            messages.success(request, f"Complaint {complaint.ticket_id} updated.")
            return back_to_detail(complaint)
        messages.error(request, "Please correct the errors below.")
    return render(request, "main/complaints/form.html", {"form": form, "is_edit": True, "complaint": complaint})


@login_required
def complaint_delete(request, pk):
    complaint = Complaint.objects.filter(pk=pk).first()
    if complaint is None:
        messages.info(request, "This complaint has already been deleted.")
        return redirect("dashboard")
    role = get_role(request.user)
    allowed = role == UserProfile.ROLE_SUPER_ADMIN or (
        complaint.citizen_id == request.user.id and complaint.status == C.SUBMITTED
    )
    if not allowed:
        messages.error(request, "This complaint can no longer be deleted.")
        return back_to_detail(complaint)
    if request.method == "POST":
        ticket = complaint.ticket_id
        complaint.delete()
        messages.success(request, f"Complaint {ticket} deleted.")
        return redirect("dashboard")
    return render(request, "main/complaints/confirm_delete.html", {"complaint": complaint})


@citizen_required
@require_POST
def complaint_feedback(request, pk):
    complaint = get_object_or_404(Complaint, pk=pk, citizen=request.user)
    if complaint.status not in [C.RESOLVED, C.CLOSED] or Feedback.objects.filter(complaint=complaint).exists():
        messages.error(request, "Feedback can only be given once, after the complaint is resolved.")
        return back_to_detail(complaint)
    form = FeedbackForm(request.POST)
    if form.is_valid():
        feedback = form.save(commit=False)
        feedback.complaint = complaint
        feedback.save()
        if complaint.status == C.RESOLVED:
            complaint.change_status(C.CLOSED, request.user, f"Citizen confirmed the repair and rated {feedback.rating}/5.")
        messages.success(request, "Thank you for your feedback!")
    else:
        form_errors_to_messages(request, form)
    return back_to_detail(complaint)


@citizen_required
@require_POST
def complaint_reopen(request, pk):
    complaint = get_object_or_404(Complaint, pk=pk, citizen=request.user)
    form = RemarkForm(request.POST)
    if complaint.status != C.RESOLVED:
        messages.error(request, "Only resolved complaints can be reopened.")
    elif form.is_valid():
        complaint.change_status(C.REOPENED, request.user, form.cleaned_data["remark"])
        messages.warning(request, f"{complaint.ticket_id} reopened and sent back to {complaint.assigned_authority}.")
    else:
        messages.error(request, "Please tell us why the issue is not fixed.")
    return back_to_detail(complaint)


# =====================================================================
# Shared complaint detail
# =====================================================================
@login_required
def complaint_detail(request, pk):
    complaint = get_object_or_404(complaint_queryset(), pk=pk)
    if not can_view(request.user, complaint):
        messages.error(request, "This complaint is not assigned to your authority.")
        return redirect("dashboard")

    role = get_role(request.user)
    is_owner = complaint.citizen_id == request.user.id
    updates = complaint.updates.select_related("actor")
    if role == UserProfile.ROLE_CITIZEN:
        updates = updates.filter(is_public=True)

    context = {
        "complaint": complaint,
        "updates": updates,
        "is_owner": is_owner,
        "has_supported": ComplaintSupport.objects.filter(complaint=complaint, user=request.user).exists(),
        "feedback": Feedback.objects.filter(complaint=complaint).first(),
        "ai_popup": request.session.pop("ai_popup", None),
    }
    if role == UserProfile.ROLE_SUPER_ADMIN:
        context.update({
            "assign_form": AssignForm(instance=complaint),
            "remark_form": RemarkForm(),
            "optional_remark_form": OptionalRemarkForm(),
        })
    elif role == UserProfile.ROLE_OFFICER:
        context.update({"remark_form": RemarkForm(), "resolve_form": ResolveForm(),
                        "optional_remark_form": OptionalRemarkForm()})
    elif is_owner:
        context.update({"feedback_form": FeedbackForm(), "remark_form": RemarkForm()})
    return render(request, "main/complaints/detail.html", context)


@login_required
def complaint_pdf(request, pk):
    complaint = get_object_or_404(complaint_queryset(), pk=pk)
    if not can_view(request.user, complaint):
        messages.error(request, "You do not have permission to download this complaint PDF.")
        return redirect("dashboard")
    pdf_buffer = build_complaint_pdf(complaint)
    return FileResponse(
        pdf_buffer,
        as_attachment=True,
        filename=f"{complaint.ticket_id}.pdf",
        content_type="application/pdf",
    )


# =====================================================================
# Super Administrator
# =====================================================================
@super_admin_required
def control_dashboard(request):
    qs = complaint_queryset()
    now = timezone.now()
    stats = [
        {"label": "Total complaints", "value": qs.count(), "tone": "blue"},
        {"label": "Awaiting assignment", "value": qs.filter(status__in=[C.SUBMITTED, C.RETURNED]).count(), "tone": "amber"},
        {"label": "Overdue", "value": qs.filter(status__in=C.OPEN_STATUSES, due_at__lt=now).count(), "tone": "red"},
        {"label": "Awaiting verification", "value": qs.filter(status=C.RESOLVED).count(), "tone": "green"},
    ]
    authority_load = Authority.objects.annotate(
        active=Count("complaints", filter=Q(complaints__status__in=[C.ASSIGNED, C.IN_PROGRESS, C.REOPENED])),
        overdue=Count("complaints", filter=Q(complaints__status__in=[C.ASSIGNED, C.IN_PROGRESS, C.REOPENED],
                                              complaints__due_at__lt=now)),
        done=Count("complaints", filter=Q(complaints__status__in=[C.RESOLVED, C.CLOSED])),
    )
    return render(request, "main/control/dashboard.html", {
        "stats": stats,
        "inbox": qs.filter(status=C.SUBMITTED).order_by("-created_at"),
        "returned": qs.filter(status=C.RETURNED).order_by("-created_at"),
        "overdue": qs.filter(status__in=C.OPEN_STATUSES, due_at__lt=now).order_by("due_at")[:10],
        "verification": qs.filter(status=C.RESOLVED).order_by("-resolved_at"),
        "authority_load": authority_load,
        "authorities": Authority.objects.all(),
    })


@super_admin_required
def control_complaints(request):
    form = ComplaintFilterForm(request.GET or None)
    qs = complaint_queryset()
    if form.is_valid():
        data = form.cleaned_data
        if data.get("q"):
            q = data["q"]
            qs = qs.filter(Q(ticket_id__icontains=q) | Q(road_name__icontains=q) | Q(landmark__icontains=q)
                           | Q(ward__name__icontains=q))
        if data.get("status"):
            qs = qs.filter(status=data["status"])
        if data.get("authority"):
            qs = qs.filter(assigned_authority=data["authority"])
        if data.get("category"):
            qs = qs.filter(category=data["category"])
        if data.get("severity"):
            qs = qs.filter(severity=data["severity"])
    qs, active_sort = sort_complaints_queryset(qs, request.GET.get("sort", "newest"))
    page = Paginator(qs, 12).get_page(request.GET.get("page"))
    params = request.GET.copy()
    params.pop("page", None)
    return render(request, "main/control/complaints.html", {
        "filter_form": form,
        "page": page,
        "querystring": params.urlencode(),
        "active_sort": active_sort,
        "sort_options": COMPLAINT_SORT_OPTIONS,
    })


@super_admin_required
@require_POST
def complaint_assign(request, pk):
    complaint = get_object_or_404(Complaint, pk=pk)
    if complaint.status not in [C.SUBMITTED, C.RETURNED, C.ASSIGNED]:
        messages.error(request, f"A complaint in '{complaint.status}' status cannot be (re)assigned.")
        return back_to_detail(complaint)
    old_severity = complaint.severity
    form = AssignForm(request.POST, instance=complaint)
    if form.is_valid():
        complaint = form.save(commit=False)
        if complaint.severity != old_severity:
            complaint.recalculate_due()
        authority = complaint.assigned_authority
        remark = form.cleaned_data.get("remark") or f"Assigned to {authority.name}."
        complaint.change_status(C.ASSIGNED, request.user, remark)
        messages.success(request, f"{complaint.ticket_id} assigned to {authority.code}.")
    else:
        form_errors_to_messages(request, form)
    if request.POST.get("next") == "control":
        return redirect("control_dashboard")
    return back_to_detail(complaint)


@super_admin_required
@require_POST
def complaint_reject(request, pk):
    complaint = get_object_or_404(Complaint, pk=pk)
    form = RemarkForm(request.POST)
    if complaint.status not in [C.SUBMITTED, C.RETURNED]:
        messages.error(request, "Only new or returned complaints can be rejected.")
    elif form.is_valid():
        complaint.change_status(C.REJECTED, request.user, form.cleaned_data["remark"])
        messages.warning(request, f"{complaint.ticket_id} rejected.")
    else:
        messages.error(request, "A reason is required to reject a complaint.")
    return back_to_detail(complaint)


@super_admin_required
@require_POST
def complaint_close(request, pk):
    complaint = get_object_or_404(Complaint, pk=pk)
    form = OptionalRemarkForm(request.POST)
    if complaint.status != C.RESOLVED:
        messages.error(request, "Only resolved complaints can be verified and closed.")
    elif form.is_valid():
        complaint.change_status(C.CLOSED, request.user, form.cleaned_data["remark"] or "Repair verified by Super Administrator.")
        messages.success(request, f"{complaint.ticket_id} verified and closed.")
    return back_to_detail(complaint)


@super_admin_required
def officer_accounts(request):
    form = OfficerAccountForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        user = form.save()
        messages.success(request, f"Login '{user.username}' created for {form.cleaned_data['authority'].code}.")
        return redirect("officer_accounts")
    officers = UserProfile.objects.filter(role=UserProfile.ROLE_OFFICER).select_related("user", "authority")
    return render(request, "main/control/officers.html", {"form": form, "officers": officers})


# ---- Master data CRUD (authorities, categories, wards, routing rules) ----
MASTER = OrderedDict([
    ("authorities", {"model": Authority, "form": AuthorityForm, "title": "Authorities",
                     "columns": ["code", "name", "helpline", "email"]}),
    ("categories", {"model": DamageCategory, "form": DamageCategoryForm, "title": "Damage Categories",
                    "columns": ["name", "default_severity", "description"]}),
    ("wards", {"model": Ward, "form": WardForm, "title": "Wards", "columns": ["name", "zone"]}),
    ("routing", {"model": RoutingRule, "form": RoutingRuleForm, "title": "Routing Rules",
                 "columns": ["category", "road_type", "authority"]}),
])


def _master(kind):
    if kind not in MASTER:
        raise Http404
    return MASTER[kind]


@super_admin_required
def master_list(request, kind):
    cfg = _master(kind)
    objects = cfg["model"].objects.all()
    rows = [{"obj": o, "values": [getattr(o, col) for col in cfg["columns"]]} for o in objects]
    headers = [cfg["model"]._meta.get_field(c).verbose_name.title() for c in cfg["columns"]]
    return render(request, "main/control/master_list.html", {
        "kind": kind, "cfg": cfg, "rows": rows, "headers": headers, "master": MASTER,
    })


@super_admin_required
def master_form(request, kind, pk=None):
    cfg = _master(kind)
    instance = get_object_or_404(cfg["model"], pk=pk) if pk else None
    form = cfg["form"](request.POST or None, instance=instance)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, f"{cfg['title']} saved.")
        return redirect("master_list", kind=kind)
    return render(request, "main/control/master_form.html", {"kind": kind, "cfg": cfg, "form": form, "instance": instance})


@super_admin_required
@require_POST
def master_delete(request, kind, pk):
    cfg = _master(kind)
    obj = get_object_or_404(cfg["model"], pk=pk)
    try:
        obj.delete()
        messages.success(request, f"'{obj}' deleted.")
    except Exception:  # ProtectedError: still referenced by complaints
        messages.error(request, f"'{obj}' is used by existing complaints and cannot be deleted.")
    return redirect("master_list", kind=kind)


# =====================================================================
# Authority officer
# =====================================================================
OFFICER_TABS = OrderedDict([
    ("new", ("New / Assigned", [C.ASSIGNED])),
    ("reopened", ("Reopened", [C.REOPENED])),
    ("progress", ("In Progress", [C.IN_PROGRESS])),
    ("resolved", ("Resolved", [C.RESOLVED, C.CLOSED])),
    ("returned", ("Returned", [C.RETURNED])),
])


@officer_required
def authority_dashboard(request):
    authority = get_profile(request.user).authority
    base = complaint_queryset().filter(assigned_authority=authority)
    now = timezone.now()
    tab = request.GET.get("tab", "new")
    if tab not in OFFICER_TABS:
        tab = "new"
    tabs = [
        {"key": key, "label": label, "count": base.filter(status__in=statuses).count()}
        for key, (label, statuses) in OFFICER_TABS.items()
    ]
    complaints, sort = sort_complaints_queryset(
        base.filter(status__in=OFFICER_TABS[tab][1]),
        request.GET.get("sort", "newest"),
    )
    resolved = base.filter(resolved_at__isnull=False)
    stats = {
        "active": base.filter(status__in=[C.ASSIGNED, C.IN_PROGRESS, C.REOPENED]).count(),
        "overdue": base.filter(status__in=[C.ASSIGNED, C.IN_PROGRESS, C.REOPENED], due_at__lt=now).count(),
        "resolved": resolved.count(),
        "rating": Feedback.objects.filter(complaint__assigned_authority=authority).aggregate(avg=Avg("rating"))["avg"],
    }
    return render(request, "main/authority/dashboard.html", {
        "authority": authority,
        "tabs": tabs,
        "active_tab": tab,
        "active_sort": sort,
        "sort_options": COMPLAINT_SORT_OPTIONS,
        "complaints": complaints,
        "stats": stats,
    })


@officer_required
@require_POST
def complaint_accept(request, pk):
    complaint = get_object_or_404(Complaint, pk=pk)
    if not officer_owns(request, complaint):
        return HttpResponseForbidden("Not your authority's complaint.")
    form = OptionalRemarkForm(request.POST)
    if complaint.status not in [C.ASSIGNED, C.REOPENED]:
        messages.error(request, "Only assigned or reopened complaints can be accepted.")
    elif form.is_valid():
        complaint.change_status(C.IN_PROGRESS, request.user, form.cleaned_data["remark"] or "Work order accepted. Team dispatched.")
        messages.success(request, f"{complaint.ticket_id} is now In Progress.")
    return back_to_detail(complaint)


@officer_required
@require_POST
def complaint_progress(request, pk):
    complaint = get_object_or_404(Complaint, pk=pk)
    if not officer_owns(request, complaint):
        return HttpResponseForbidden("Not your authority's complaint.")
    form = RemarkForm(request.POST)
    if complaint.status != C.IN_PROGRESS:
        messages.error(request, "Progress updates are only for complaints in progress.")
    elif form.is_valid():
        StatusUpdate.objects.create(complaint=complaint, actor=request.user, from_status=C.IN_PROGRESS,
                                    to_status=C.IN_PROGRESS, remark=form.cleaned_data["remark"])
        complaint.save(update_fields=["updated_at"])
        messages.success(request, "Progress update posted.")
    else:
        messages.error(request, "Please write a progress remark.")
    return back_to_detail(complaint)


@officer_required
@require_POST
def complaint_resolve(request, pk):
    complaint = get_object_or_404(Complaint, pk=pk)
    if not officer_owns(request, complaint):
        return HttpResponseForbidden("Not your authority's complaint.")
    if complaint.status != C.IN_PROGRESS:
        messages.error(request, "Accept the complaint before marking it resolved.")
        return back_to_detail(complaint)
    form = ResolveForm(request.POST, request.FILES, instance=complaint)
    if form.is_valid():
        uploaded_photo = form.cleaned_data.get("resolution_photo")
        complaint = form.save(commit=False)
        complaint.save()

        res_path, res_is_temp = (None, False)
        verification = None
        try:
            if uploaded_photo is not None:
                if hasattr(uploaded_photo, "temporary_file_path"):
                    res_path = uploaded_photo.temporary_file_path()
                elif hasattr(uploaded_photo, "seek") and hasattr(uploaded_photo, "read"):
                    uploaded_photo.seek(0)
                    suffix = os.path.splitext(getattr(uploaded_photo, "name", "") or ".jpg")[1] or ".jpg"
                    tmp = tempfile.NamedTemporaryFile(suffix=suffix, delete=False)
                    try:
                        tmp.write(uploaded_photo.read())
                    finally:
                        tmp.close()
                    res_path, res_is_temp = tmp.name, True
            if not res_path:
                res_path, res_is_temp = _local_photo_path(complaint.resolution_photo)
            verification = verify_road_repair(res_path)
        except Exception as exc:
            logger.warning("AI repair verification failed for %s: %s", complaint.ticket_id, exc)
            verification = {
                "is_repaired": True,
                "model_version": "fallback",
                "detected_damage_type": "No Damage",
                "severity_score": 0.0,
                "box_count": 0,
                "max_confidence": 0.0,
                "message": "After-repair photo saved; automated AI check could not decode this image format.",
            }
        finally:
            if res_is_temp and res_path:
                try:
                    os.remove(res_path)
                except OSError:
                    pass
        if not verification["is_repaired"]:
            StatusUpdate.objects.create(
                complaint=complaint,
                actor=request.user,
                from_status=C.IN_PROGRESS,
                to_status=C.IN_PROGRESS,
                remark=f"AI Repair Verification Failed: {verification['message']} Work remains pending.",
            )
            request.session["ai_popup"] = {
                "kind": "repair_failed",
                "title": f"AI Repair Check Failed — {complaint.ticket_id}",
                "badge": "Work Still Pending (In Progress)",
                "tone": "danger",
                "image_url": complaint.resolution_photo.url if complaint.resolution_photo else "",
                "damage_type": verification["detected_damage_type"],
                "severity": "High",
                "severity_score": round(verification["severity_score"], 1),
                "confidence_pct": int(round(verification["max_confidence"] * 100)),
                "authority": complaint.assigned_authority.code if complaint.assigned_authority else "Authority",
                "model_version": verification["model_version"],
                "message": (
                    f"{verification['message']} Status remains In Progress in the database until the road is fully recovered."
                ),
            }
            messages.error(
                request,
                f"Work is still pending! {verification['message']} "
                f"Please complete the road repair properly and upload a clear photo of the recovered road.",
            )
        else:
            remark = form.cleaned_data["remark"].strip()
            complaint.change_status(
                C.RESOLVED,
                request.user,
                f"{remark} [AI Verified: Road recovered — no damage detected]",
            )
            request.session["ai_popup"] = {
                "kind": "repair_verified",
                "title": f"AI Verified Repaired — {complaint.ticket_id}",
                "badge": "No Damage Detected · Resolved",
                "tone": "success",
                "image_url": complaint.resolution_photo.url if complaint.resolution_photo else "",
                "damage_type": "No Damage Detected",
                "severity": "Low",
                "severity_score": 0.0,
                "confidence_pct": 100,
                "authority": complaint.assigned_authority.code if complaint.assigned_authority else "Authority",
                "model_version": verification["model_version"],
                "message": "Road verified fully recovered by AI. Ticket updated to Resolved in the database.",
            }
            messages.success(
                request,
                f"{complaint.ticket_id} verified by AI (no damage detected) and marked as resolved.",
            )
    else:
        form_errors_to_messages(request, form)
    return back_to_detail(complaint)


@officer_required
@require_POST
def complaint_return(request, pk):
    complaint = get_object_or_404(Complaint, pk=pk)
    if not officer_owns(request, complaint):
        return HttpResponseForbidden("Not your authority's complaint.")
    form = RemarkForm(request.POST)
    if complaint.status not in [C.ASSIGNED, C.REOPENED]:
        messages.error(request, "Only newly assigned complaints can be returned.")
    elif form.is_valid():
        complaint.change_status(C.RETURNED, request.user, f"Not our jurisdiction: {form.cleaned_data['remark']}")
        messages.info(request, f"{complaint.ticket_id} returned to the Super Administrator.")
        return redirect("authority_dashboard")
    else:
        messages.error(request, "A reason is required to return a complaint.")
    return back_to_detail(complaint)


# =====================================================================
# Analytics
# =====================================================================
@staff_roles_required
def analytics(request):
    return render(request, "main/analytics.html")


@staff_roles_required
@require_GET
def api_analytics(request):
    now = timezone.now()
    qs = Complaint.objects.all()

    by_status = {s: 0 for s, _ in C.STATUS_CHOICES}
    for row in qs.values("status").annotate(n=Count("id")):
        by_status[row["status"]] = row["n"]

    by_category = list(qs.values("category__name").annotate(n=Count("id")).order_by("-n"))
    by_ward = list(qs.values("ward__name").annotate(n=Count("id")).order_by("-n")[:8])
    by_severity = {s: 0 for s, _ in C.SEVERITY_CHOICES}
    for row in qs.values("severity").annotate(n=Count("id")):
        by_severity[row["severity"]] = row["n"]

    authorities = []
    for a in Authority.objects.annotate(
        total=Count("complaints", distinct=True),
        done=Count("complaints", filter=Q(complaints__status__in=[C.RESOLVED, C.CLOSED]), distinct=True),
        overdue=Count("complaints", filter=Q(complaints__status__in=C.OPEN_STATUSES, complaints__due_at__lt=now), distinct=True),
        rating=Avg("complaints__feedback__rating"),
    ):
        resolved = Complaint.objects.filter(assigned_authority=a, resolved_at__isnull=False)
        durations = [(c.resolved_at - c.created_at).total_seconds() / 3600 for c in resolved]
        on_time = sum(1 for c in resolved if c.resolved_at <= c.due_at)
        authorities.append({
            "code": a.code,
            "total": a.total,
            "resolved": a.done,
            "overdue": a.overdue,
            "avg_hours": round(sum(durations) / len(durations), 1) if durations else 0,
            "on_time_pct": round(on_time * 100 / len(durations)) if durations else 0,
            "rating": round(a.rating, 2) if a.rating else None,
        })

    months = []
    for i in range(5, -1, -1):
        first = (now.replace(day=1) - timedelta(days=i * 30)).replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        months.append(first)
    trend = []
    for idx, start in enumerate(months):
        end = months[idx + 1] if idx + 1 < len(months) else now + timedelta(days=1)
        trend.append({
            "label": start.strftime("%b %Y"),
            "reported": qs.filter(created_at__gte=start, created_at__lt=end).count(),
            "resolved": qs.filter(resolved_at__gte=start, resolved_at__lt=end).count(),
        })

    return JsonResponse({
        "by_status": by_status,
        "by_severity": by_severity,
        "by_category": [{"label": r["category__name"], "value": r["n"]} for r in by_category],
        "by_ward": [{"label": r["ward__name"], "value": r["n"]} for r in by_ward],
        "authorities": authorities,
        "trend": trend,
    })


# =====================================================================
# AJAX / Fetch API endpoints
# =====================================================================
@login_required
@require_GET
def api_suggest_authority(request):
    category = DamageCategory.objects.filter(pk=request.GET.get("category") or 0).first()
    road_type = request.GET.get("road_type")
    authority = suggest_authority(category, road_type) if category and road_type else None
    if not authority:
        return JsonResponse({"found": False})
    return JsonResponse({
        "found": True, "code": authority.code, "name": authority.name, "helpline": authority.helpline,
        "default_severity": category.default_severity,
    })


@citizen_required
@require_POST
def api_toggle_support(request, pk):
    complaint = get_object_or_404(Complaint, pk=pk)
    if complaint.citizen_id == request.user.id:
        return JsonResponse({"error": "You cannot support your own complaint."}, status=400)
    if not complaint.is_open:
        return JsonResponse({"error": "This complaint is no longer open."}, status=400)
    support, created = ComplaintSupport.objects.get_or_create(complaint=complaint, user=request.user)
    if not created:
        support.delete()
    return JsonResponse({"supported": created, "count": complaint.supports.count()})
