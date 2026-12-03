"""Automated AI inspection, authority routing, and notification pipeline."""
from __future__ import annotations

import logging
import os
import re
import tempfile

from django.conf import settings
from django.core.files.base import ContentFile
from django.core.mail import send_mail
from django.utils import timezone

from .ai_detector import DamageAnalysisResult, analyze_road_image, render_annotated_image
from .models import ROAD_NH, Authority, Complaint, DamageCategory, RoutingRule, StatusUpdate, UserProfile

logger = logging.getLogger(__name__)

_HIGHWAY_PATTERN = re.compile(r"\b(NH[-\s]?\d+|National Highway|Expressway)\b", re.IGNORECASE)


def resolve_authority(complaint: Complaint):
    """AI Authority Decision Engine: combines location/road_type, AI damage category, and RoutingRule."""
    location_text = f"{complaint.road_name} {complaint.landmark}"
    if complaint.road_type != ROAD_NH and _HIGHWAY_PATTERN.search(location_text):
        complaint.road_type = ROAD_NH

    rule = (
        RoutingRule.objects.filter(category=complaint.category, road_type=complaint.road_type)
        .select_related("authority")
        .first()
    )
    if rule:
        return rule.authority

    if complaint.road_type == ROAD_NH:
        return Authority.objects.filter(code="NHAI").first()
    return Authority.objects.filter(code="GBA").first()


def notify_authority(complaint: Complaint) -> bool:
    """Send an automatic work-order alert to the assigned authority."""
    authority = complaint.assigned_authority
    if not authority:
        return False

    recipients = []
    if authority.email:
        recipients.append(authority.email)
    officer_emails = list(
        UserProfile.objects.filter(authority=authority, role=UserProfile.ROLE_OFFICER)
        .exclude(user__email="")
        .values_list("user__email", flat=True)
    )
    for email in officer_emails:
        if email not in recipients:
            recipients.append(email)

    if not recipients:
        return False

    subject = f"[{authority.code}] Auto-Assigned Road Damage Work Order: {complaint.ticket_id} ({complaint.severity})"
    body = (
        f"Dear {authority.name} ({authority.code}),\n\n"
        f"A road damage complaint has been automatically inspected and assigned to your department.\n\n"
        f"Ticket ID: {complaint.ticket_id}\n"
        f"Road: {complaint.road_name} ({complaint.road_type})\n"
        f"Ward: {complaint.ward}\n"
        f"Category: {complaint.category}\n"
        f"AI Detected Type: {complaint.detected_damage_type or complaint.category}\n"
        f"AI Severity: {complaint.severity} (Score: {complaint.severity_score or 'N/A'}/100)\n"
        f"Likely Cause: {complaint.detected_cause or 'N/A'}\n"
        f"SLA Due At: {complaint.due_at}\n"
        f"Location: {complaint.latitude}, {complaint.longitude}\n\n"
        f"Please log in to the Road Damage Portal to accept and dispatch a repair team.\n"
    )
    try:
        send_mail(
            subject=subject,
            message=body,
            from_email=getattr(settings, "DEFAULT_FROM_EMAIL", "noreply@roadportal.local"),
            recipient_list=recipients,
            fail_silently=True,
        )
        complaint.is_notified = True
        complaint.save(update_fields=["is_notified"])
        return True
    except Exception as exc:
        logger.warning("Failed to send authority notification for %s: %s", complaint.ticket_id, exc)
        return False


def _local_photo_path(field_file):
    """Return (local_path, is_temp) so AI works with both local disk and Cloudinary storage."""
    try:
        path = field_file.path
        if path and os.path.isfile(path):
            return path, False
    except Exception:
        pass
    suffix = os.path.splitext(getattr(field_file, "name", "") or ".jpg")[1] or ".jpg"
    tmp = tempfile.NamedTemporaryFile(suffix=suffix, delete=False)
    try:
        with field_file.open("rb") as src:
            tmp.write(src.read())
    finally:
        tmp.close()
    return tmp.name, True


def process_and_auto_assign(complaint: Complaint, actor=None, auto_category: bool = False) -> DamageAnalysisResult | None:
    """Run OpenCV/YOLO inspection on the uploaded photo and auto-assign without manual work."""
    analysis: DamageAnalysisResult | None = None
    local_path, is_temp = (None, False)
    if complaint.photo:
        try:
            local_path, is_temp = _local_photo_path(complaint.photo)
            analysis = analyze_road_image(local_path)
        except Exception as exc:
            logger.warning("AI image analysis failed for %s: %s", complaint.ticket_id, exc)

    now = timezone.now()
    if analysis is not None:
        complaint.detected_damage_type = analysis.detected_damage_type
        complaint.detected_cause = analysis.detected_cause
        complaint.severity_score = analysis.severity_score
        complaint.severity_label = analysis.severity_label
        complaint.ai_confidence = analysis.confidence
        complaint.detections_json = analysis.detections
        complaint.model_version = analysis.model_version
        complaint.is_analyzed = True
        complaint.analyzed_at = now
        complaint.severity = analysis.severity_label
        complaint.recalculate_due()

        if auto_category:
            matched_cat = DamageCategory.objects.filter(name__iexact=analysis.detected_damage_type).first()
            if matched_cat:
                complaint.category = matched_cat

        if not complaint.description or complaint.description.startswith("AI Auto-Report:"):
            complaint.description = (
                f"Citizen reported road damage on {complaint.road_name} ({complaint.road_type}). "
                f"Automated inspection identified {analysis.detected_damage_type.lower()} with "
                f"{analysis.severity_label.lower()} severity ({analysis.severity_score:.0f}/100)."
            )

        try:
            annotated_bytes = render_annotated_image(local_path, analysis) if local_path else None
            if annotated_bytes:
                filename = f"ai_{complaint.ticket_id or complaint.pk}.png"
                complaint.ai_annotated_photo.save(filename, ContentFile(annotated_bytes), save=False)
        except Exception as exc:
            logger.warning("Failed to save AI annotated photo for %s: %s", complaint.ticket_id, exc)

    if is_temp and local_path and os.path.isfile(local_path):
        try:
            os.remove(local_path)
        except OSError:
            pass

    target_authority = resolve_authority(complaint)
    complaint.suggested_authority = target_authority

    if target_authority is not None:
        complaint.assigned_authority = target_authority
        complaint.status = Complaint.ASSIGNED
        complaint.assigned_at = now
        complaint.save()

        if analysis is not None:
            remark = (
                f"Auto-assigned to {target_authority.code} by AI Road Inspection "
                f"({analysis.detected_damage_type}, Severity: {analysis.severity_label} "
                f"[{analysis.severity_score:.0f}/100], Cause: {analysis.detected_cause})."
            )
        else:
            remark = f"Auto-assigned to {target_authority.code} via routing rules."

        StatusUpdate.objects.create(
            complaint=complaint,
            actor=actor,
            from_status=Complaint.SUBMITTED,
            to_status=Complaint.ASSIGNED,
            remark=remark,
        )
        notify_authority(complaint)
    else:
        complaint.save()

    return analysis

