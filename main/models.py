"""Database models for the Road Damage Complaint Portal.

Application tables (9):
    main_authority, main_userprofile, main_ward, main_damagecategory,
    main_routingrule (junction: Authority <-> DamageCategory),
    main_complaint, main_statusupdate,
    main_complaintsupport (junction: User <-> Complaint), main_feedback
"""
from datetime import timedelta

from django.conf import settings
from django.db import models
from django.db.models import Q
from django.utils import timezone

# Bengaluru bounding box used by CHECK constraints and form validation.
LAT_MIN, LAT_MAX = 12.70, 13.30
LNG_MIN, LNG_MAX = 77.30, 77.90


class Authority(models.Model):
    """A government body that resolves complaints (GBA, BWSSB, NHAI)."""

    code = models.CharField(max_length=10, unique=True)
    name = models.CharField(max_length=150)
    description = models.TextField(blank=True)
    helpline = models.CharField(max_length=20, blank=True)
    email = models.EmailField(blank=True)

    class Meta:
        ordering = ["code"]
        verbose_name_plural = "authorities"

    def __str__(self):
        return self.code


class UserProfile(models.Model):
    ROLE_CITIZEN = "citizen"
    ROLE_SUPER_ADMIN = "super_admin"
    ROLE_OFFICER = "officer"
    ROLE_CHOICES = [
        (ROLE_CITIZEN, "Citizen"),
        (ROLE_SUPER_ADMIN, "Super Administrator"),
        (ROLE_OFFICER, "Authority Officer"),
    ]

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="profile")
    role = models.CharField(max_length=20, choices=ROLE_CHOICES, default=ROLE_CITIZEN)
    authority = models.ForeignKey(
        Authority, on_delete=models.PROTECT, null=True, blank=True, related_name="officers"
    )
    phone = models.CharField(max_length=15, blank=True)
    profile_photo = models.ImageField(upload_to="profiles/", blank=True, null=True)
    date_of_birth = models.DateField(null=True, blank=True)
    address = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                name="profile_role_valid",
                condition=Q(role__in=["citizen", "super_admin", "officer"]),
            ),
            # An officer MUST belong to an authority; other roles must NOT.
            models.CheckConstraint(
                name="officer_has_authority",
                condition=(Q(role="officer", authority__isnull=False) | (~Q(role="officer") & Q(authority__isnull=True))),
            ),
        ]

    def __str__(self):
        return f"{self.user.username} ({self.get_role_display()})"


class Ward(models.Model):
    name = models.CharField(max_length=100, unique=True)
    zone = models.CharField(max_length=50)

    class Meta:
        ordering = ["zone", "name"]

    def __str__(self):
        return f"{self.name} ({self.zone})"


class DamageCategory(models.Model):
    SEVERITY_CHOICES = [("Low", "Low"), ("Medium", "Medium"), ("High", "High")]

    name = models.CharField(max_length=100, unique=True)
    description = models.TextField(blank=True)
    default_severity = models.CharField(max_length=10, choices=SEVERITY_CHOICES, default="Medium")
    # Many-to-many with Authority through the RoutingRule junction table.
    authorities = models.ManyToManyField(Authority, through="RoutingRule", related_name="categories")

    class Meta:
        ordering = ["name"]
        verbose_name_plural = "damage categories"

    def __str__(self):
        return self.name


ROAD_CITY = "City Road"
ROAD_NH = "National Highway"
ROAD_TYPE_CHOICES = [(ROAD_CITY, "City Road"), (ROAD_NH, "National Highway")]


class RoutingRule(models.Model):
    """Junction table: which authority handles a category on a given road type."""

    category = models.ForeignKey(DamageCategory, on_delete=models.CASCADE, related_name="routing_rules")
    authority = models.ForeignKey(Authority, on_delete=models.CASCADE, related_name="routing_rules")
    road_type = models.CharField(max_length=20, choices=ROAD_TYPE_CHOICES, default=ROAD_CITY)

    class Meta:
        ordering = ["category__name", "road_type"]
        constraints = [
            models.UniqueConstraint(fields=["category", "road_type"], name="unique_category_road_type"),
        ]

    def __str__(self):
        return f"{self.category} on {self.road_type} -> {self.authority}"


class Complaint(models.Model):
    SEVERITY_CHOICES = DamageCategory.SEVERITY_CHOICES

    SUBMITTED = "Submitted"
    ASSIGNED = "Assigned"
    IN_PROGRESS = "In Progress"
    RESOLVED = "Resolved"
    CLOSED = "Closed"
    REJECTED = "Rejected"
    RETURNED = "Returned"
    REOPENED = "Reopened"
    STATUS_CHOICES = [(s, s) for s in [SUBMITTED, ASSIGNED, IN_PROGRESS, RESOLVED, CLOSED, REJECTED, RETURNED, REOPENED]]
    OPEN_STATUSES = [SUBMITTED, ASSIGNED, IN_PROGRESS, RETURNED, REOPENED]

    # Response deadline (hours) by severity.
    SLA_HOURS = {"High": 48, "Medium": 7 * 24, "Low": 15 * 24}

    ticket_id = models.CharField(max_length=20, unique=True, null=True, blank=True, editable=False)
    citizen = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="complaints")
    reporter_name = models.CharField(max_length=150, blank=True)
    reporter_phone = models.CharField(max_length=15, blank=True)
    category = models.ForeignKey(DamageCategory, on_delete=models.PROTECT, related_name="complaints")
    ward = models.ForeignKey(Ward, on_delete=models.PROTECT, related_name="complaints")
    road_type = models.CharField(max_length=20, choices=ROAD_TYPE_CHOICES, default=ROAD_CITY)
    road_name = models.CharField(max_length=150)
    landmark = models.CharField(max_length=200, blank=True)
    latitude = models.DecimalField(max_digits=9, decimal_places=6)
    longitude = models.DecimalField(max_digits=9, decimal_places=6)
    description = models.TextField()
    severity = models.CharField(max_length=10, choices=SEVERITY_CHOICES, default="Medium")
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default=SUBMITTED)
    photo = models.ImageField(upload_to="complaints/", blank=True, null=True)
    resolution_photo = models.ImageField(upload_to="resolutions/", blank=True, null=True)
    suggested_authority = models.ForeignKey(
        Authority, on_delete=models.SET_NULL, null=True, blank=True, related_name="suggested_complaints"
    )
    assigned_authority = models.ForeignKey(
        Authority, on_delete=models.SET_NULL, null=True, blank=True, related_name="complaints"
    )
    supporters = models.ManyToManyField(
        settings.AUTH_USER_MODEL, through="ComplaintSupport", related_name="supported_complaints", blank=True
    )
    created_at = models.DateTimeField(default=timezone.now)
    updated_at = models.DateTimeField(auto_now=True)
    assigned_at = models.DateTimeField(null=True, blank=True)
    due_at = models.DateTimeField(null=True, blank=True)
    resolved_at = models.DateTimeField(null=True, blank=True)

    # AI Road Inspection & Auto-Dispatch metadata
    ai_annotated_photo = models.ImageField(upload_to="ai_inspections/", blank=True, null=True)
    detected_damage_type = models.CharField(max_length=100, blank=True)
    detected_cause = models.CharField(max_length=255, blank=True)
    severity_score = models.FloatField(null=True, blank=True)
    severity_label = models.CharField(max_length=10, blank=True)
    ai_confidence = models.FloatField(null=True, blank=True)
    detections_json = models.JSONField(default=list, blank=True)
    model_version = models.CharField(max_length=64, blank=True)
    is_analyzed = models.BooleanField(default=False)
    analyzed_at = models.DateTimeField(null=True, blank=True)
    is_notified = models.BooleanField(default=False)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.CheckConstraint(
                name="complaint_latitude_in_bengaluru",
                condition=Q(latitude__gte=LAT_MIN, latitude__lte=LAT_MAX),
            ),
            models.CheckConstraint(
                name="complaint_longitude_in_bengaluru",
                condition=Q(longitude__gte=LNG_MIN, longitude__lte=LNG_MAX),
            ),
            models.CheckConstraint(
                name="complaint_severity_valid",
                condition=Q(severity__in=["Low", "Medium", "High"]),
            ),
            models.CheckConstraint(
                name="complaint_status_valid",
                condition=Q(status__in=[
                    "Submitted", "Assigned", "In Progress", "Resolved",
                    "Closed", "Rejected", "Returned", "Reopened",
                ]),
            ),
            models.CheckConstraint(
                name="complaint_resolved_after_created",
                condition=Q(resolved_at__isnull=True) | Q(resolved_at__gte=models.F("created_at")),
            ),
        ]

    def __str__(self):
        return f"{self.ticket_id or 'NEW'} - {self.category} at {self.road_name}"

    # ---- business logic -------------------------------------------------
    def save(self, *args, **kwargs):
        if self.due_at is None:
            self.due_at = self.created_at + timedelta(hours=self.SLA_HOURS.get(self.severity, 168))
        super().save(*args, **kwargs)
        if not self.ticket_id:
            self.ticket_id = f"RD-{self.created_at.year}-{self.pk:05d}"
            super().save(update_fields=["ticket_id"])

    def recalculate_due(self):
        self.due_at = self.created_at + timedelta(hours=self.SLA_HOURS.get(self.severity, 168))

    @property
    def is_open(self):
        return self.status in self.OPEN_STATUSES

    @property
    def is_overdue(self):
        return bool(self.due_at and self.is_open and timezone.now() > self.due_at)

    @property
    def status_slug(self):
        return self.status.lower().replace(" ", "-")

    def change_status(self, new_status, actor, remark="", is_public=True):
        """Change status and record it in the timeline (StatusUpdate)."""
        old_status = self.status
        self.status = new_status
        now = timezone.now()
        if new_status == self.ASSIGNED:
            self.assigned_at = now
        if new_status == self.RESOLVED:
            self.resolved_at = now
        if new_status == self.REOPENED:
            self.resolved_at = None
        self.save()
        return StatusUpdate.objects.create(
            complaint=self, actor=actor, from_status=old_status, to_status=new_status,
            remark=remark, is_public=is_public,
        )


class StatusUpdate(models.Model):
    """Timeline / audit trail of every action taken on a complaint."""

    complaint = models.ForeignKey(Complaint, on_delete=models.CASCADE, related_name="updates")
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="status_updates")
    from_status = models.CharField(max_length=20, blank=True)
    to_status = models.CharField(max_length=20)
    remark = models.TextField(blank=True)
    is_public = models.BooleanField(default=True)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["created_at", "id"]

    def __str__(self):
        return f"{self.complaint.ticket_id}: {self.from_status} -> {self.to_status}"


class ComplaintSupport(models.Model):
    """Junction table: citizens who press "Me too" on a complaint."""

    complaint = models.ForeignKey(Complaint, on_delete=models.CASCADE, related_name="supports")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="supports")
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["complaint", "user"], name="unique_support_per_user"),
        ]

    def __str__(self):
        return f"{self.user} supports {self.complaint.ticket_id}"


class Feedback(models.Model):
    complaint = models.OneToOneField(Complaint, on_delete=models.CASCADE, related_name="feedback")
    rating = models.PositiveSmallIntegerField()
    comment = models.TextField(blank=True)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        constraints = [
            models.CheckConstraint(name="feedback_rating_1_to_5", condition=Q(rating__gte=1, rating__lte=5)),
        ]

    def __str__(self):
        return f"{self.complaint.ticket_id}: {self.rating}/5"
