"""ModelForms and Forms used for data entry and validation."""
from io import BytesIO
from pathlib import Path

from django import forms
from django.contrib.auth.forms import UserCreationForm
from django.contrib.auth.models import User
from django.core.files.uploadedfile import InMemoryUploadedFile
from django.core.validators import RegexValidator
from PIL import Image, ImageOps

from .models import (
    LAT_MAX, LAT_MIN, LNG_MAX, LNG_MIN,
    Authority, Complaint, DamageCategory, Feedback, RoutingRule, UserProfile, Ward,
)

phone_validator = RegexValidator(r"^\d{10}$", "Enter a valid 10-digit phone number.")
MAX_PHOTO_MB = 15
MAX_IMAGE_DIM = 1600


def validate_photo(photo):
    if not photo:
        return photo
    if hasattr(photo, "size") and photo.size > MAX_PHOTO_MB * 1024 * 1024:
        raise forms.ValidationError(f"Photo must be smaller than {MAX_PHOTO_MB} MB.")
    try:
        photo.seek(0)
        with Image.open(photo) as img:
            img = ImageOps.exif_transpose(img)
            w, h = img.size
            needs_resize = max(w, h) > MAX_IMAGE_DIM or (getattr(photo, "size", 0) > 1_200_000)
            if needs_resize:
                img.thumbnail((MAX_IMAGE_DIM, MAX_IMAGE_DIM), Image.Resampling.LANCZOS)
                if img.mode not in ("RGB", "L"):
                    img = img.convert("RGB")
                elif img.mode == "L":
                    img = img.convert("RGB")
                buf = BytesIO()
                img.save(buf, format="JPEG", quality=86, optimize=True)
                buf.seek(0)
                stem = Path(getattr(photo, "name", "upload.jpg")).stem or "upload"
                return InMemoryUploadedFile(
                    buf,
                    field_name=getattr(photo, "field_name", "photo"),
                    name=f"{stem}.jpg",
                    content_type="image/jpeg",
                    size=buf.getbuffer().nbytes,
                    charset=None,
                )
        photo.seek(0)
    except Exception:
        if hasattr(photo, "seek"):
            photo.seek(0)
    return photo


class StyledFormMixin:
    """Adds a CSS class to every widget."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            if not isinstance(field.widget, (forms.CheckboxInput, forms.RadioSelect, forms.HiddenInput)):
                field.widget.attrs.setdefault("class", "input")


# ---------------------------------------------------------------- accounts
class CitizenRegistrationForm(StyledFormMixin, UserCreationForm):
    first_name = forms.CharField(label="Full name", max_length=150)
    email = forms.EmailField()
    phone = forms.CharField(max_length=10, validators=[phone_validator], help_text="10-digit mobile number")

    class Meta:
        model = User
        fields = ["username", "first_name", "email", "phone"]

    def clean_username(self):
        username = self.cleaned_data["username"].strip()
        if User.objects.filter(username__iexact=username).exists():
            raise forms.ValidationError("This username is already taken.")
        return username

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        if User.objects.filter(email__iexact=email).exists():
            raise forms.ValidationError("An account with this email already exists.")
        return email

    def save(self, commit=True):
        user = super().save(commit=False)
        user.email = self.cleaned_data["email"]
        user.first_name = self.cleaned_data["first_name"]
        if commit:
            user.save()
            UserProfile.objects.create(
                user=user, role=UserProfile.ROLE_CITIZEN, phone=self.cleaned_data["phone"]
            )
        return user


class OfficerAccountForm(StyledFormMixin, forms.Form):
    authority = forms.ModelChoiceField(queryset=Authority.objects.all())
    username = forms.CharField(max_length=150)
    email = forms.EmailField(required=False)
    password = forms.CharField(widget=forms.PasswordInput, min_length=6)

    def clean_username(self):
        username = self.cleaned_data["username"].strip()
        if User.objects.filter(username__iexact=username).exists():
            raise forms.ValidationError("This username is already taken.")
        return username

    def clean_authority(self):
        authority = self.cleaned_data["authority"]
        if UserProfile.objects.filter(authority=authority, role=UserProfile.ROLE_OFFICER).exists():
            raise forms.ValidationError(f"{authority.code} already has a login (one login per authority).")
        return authority

    def save(self):
        data = self.cleaned_data
        user = User.objects.create_user(username=data["username"], email=data["email"], password=data["password"])
        UserProfile.objects.create(user=user, role=UserProfile.ROLE_OFFICER, authority=data["authority"])
        return user


class UserProfileForm(StyledFormMixin, forms.Form):
    full_name = forms.CharField(
        label="Full Name",
        max_length=150,
        required=True,
        widget=forms.TextInput(attrs={"placeholder": "Enter your full name"}),
    )
    phone = forms.CharField(
        label="Phone Number",
        max_length=10,
        required=False,
        validators=[phone_validator],
        widget=forms.TextInput(attrs={"placeholder": "10-digit mobile number"}),
    )
    date_of_birth = forms.DateField(
        label="Date of Birth",
        required=False,
        widget=forms.DateInput(attrs={"type": "date"}),
    )
    address = forms.CharField(
        label="Address",
        required=False,
        widget=forms.Textarea(attrs={"rows": 3, "placeholder": "House/Flat, Street, Area, Bengaluru"}),
    )
    profile_photo = forms.ImageField(
        label="Profile Photo",
        required=False,
        validators=[validate_photo],
    )
    remove_photo = forms.BooleanField(
        label="Remove current photo",
        required=False,
    )


# ---------------------------------------------------------------- complaints
class ComplaintForm(StyledFormMixin, forms.ModelForm):
    reporter_name = forms.CharField(label="Your Name", max_length=150, required=True,
                                    widget=forms.TextInput(attrs={"placeholder": "Enter your full name"}))
    reporter_phone = forms.CharField(label="Phone Number", max_length=10, required=True,
                                     validators=[phone_validator],
                                     widget=forms.TextInput(attrs={"placeholder": "10-digit mobile number"}))
    custom_category = forms.CharField(
        label="Or Type Custom Damage Type", max_length=100, required=False,
        widget=forms.TextInput(attrs={"placeholder": "e.g. Garbage Dumping, Fallen Tree"}),
    )
    custom_ward = forms.CharField(
        label="Or Type Custom Ward", max_length=100, required=False,
        widget=forms.TextInput(attrs={"placeholder": "e.g. HSR Layout"}),
    )

    class Meta:
        model = Complaint
        fields = [
            "reporter_name", "reporter_phone",
            "category", "road_type", "road_name", "ward", "landmark",
            "latitude", "longitude", "description", "photo",
        ]
        widgets = {
            "latitude": forms.HiddenInput(),
            "longitude": forms.HiddenInput(),
            "description": forms.Textarea(attrs={"rows": 4, "placeholder": "Describe the damage, size, risk to traffic..."}),
            "road_name": forms.TextInput(attrs={"placeholder": "e.g. Hosur Road"}),
            "landmark": forms.TextInput(attrs={"placeholder": "e.g. Near Forum Mall signal"}),
        }
        error_messages = {
            "latitude": {"required": "Please allow GPS or pin the location on the map."},
            "longitude": {"required": "Please allow GPS or pin the location on the map."},
        }

    def __init__(self, *args, require_photo=True, **kwargs):
        super().__init__(*args, **kwargs)
        self.user_selected_category = False
        for optional_field in ("category", "ward", "road_type", "road_name", "landmark", "description"):
            self.fields[optional_field].required = False
        self.fields["photo"].required = require_photo and not (self.instance and self.instance.photo)
        self.fields["photo"].widget.attrs["accept"] = "image/*"
        self.fields["category"].empty_label = "Auto-detected by AI (or select)"
        self.fields["ward"].empty_label = "Auto-tracked by GPS (or select)"

    def clean_photo(self):
        return validate_photo(self.cleaned_data.get("photo"))

    def clean_description(self):
        return (self.cleaned_data.get("description") or "").strip()

    def clean(self):
        cleaned = super().clean()
        cat = cleaned.get("category")
        custom_cat = (cleaned.get("custom_category") or "").strip()
        self.user_selected_category = bool(cat or custom_cat)
        if custom_cat and not cat:
            existing = DamageCategory.objects.filter(name__iexact=custom_cat).first()
            if existing:
                cleaned["category"] = existing
            else:
                cleaned["category"] = DamageCategory.objects.create(
                    name=custom_cat,
                    default_severity="Medium",
                    description="Citizen-submitted custom damage category.",
                )
        elif not cat:
            cleaned["category"] = (
                DamageCategory.objects.filter(name__iexact="Pothole").first()
                or DamageCategory.objects.first()
            )

        if not cleaned.get("road_type"):
            cleaned["road_type"] = Complaint._meta.get_field("road_type").default

        lat, lng = cleaned.get("latitude"), cleaned.get("longitude")
        if lat is not None and lng is not None:
            if not (LAT_MIN <= float(lat) <= LAT_MAX and LNG_MIN <= float(lng) <= LNG_MAX):
                raise forms.ValidationError("The pinned location must be inside Bengaluru.")

        if not (cleaned.get("road_name") or "").strip():
            if lat is not None and lng is not None:
                cleaned["road_name"] = f"GPS Location ({lat}, {lng})"
            else:
                cleaned["road_name"] = "Bengaluru Road"

        ward = cleaned.get("ward")
        custom_ward = (cleaned.get("custom_ward") or "").strip()
        if custom_ward and not ward:
            existing_w = Ward.objects.filter(name__iexact=custom_ward).first()
            if existing_w:
                cleaned["ward"] = existing_w
            else:
                cleaned["ward"] = Ward.objects.create(name=custom_ward, zone="City")
        elif not ward:
            cleaned["ward"] = Ward.objects.first()

        if not cleaned.get("description"):
            cleaned["description"] = "AI Auto-Report: Road damage submitted with GPS & photo for automated inspection."
        return cleaned


class AssignForm(StyledFormMixin, forms.ModelForm):
    remark = forms.CharField(required=False, widget=forms.Textarea(attrs={"rows": 2}),
                             help_text="Visible to the citizen and the authority.")

    class Meta:
        model = Complaint
        fields = ["assigned_authority", "severity"]
        labels = {"assigned_authority": "Assign to authority"}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["assigned_authority"].required = True
        if not self.instance.assigned_authority and self.instance.suggested_authority:
            self.initial["assigned_authority"] = self.instance.suggested_authority


class RemarkForm(StyledFormMixin, forms.Form):
    remark = forms.CharField(widget=forms.Textarea(attrs={"rows": 2}))


class OptionalRemarkForm(StyledFormMixin, forms.Form):
    remark = forms.CharField(required=False, widget=forms.Textarea(attrs={"rows": 2}))


class ResolveForm(StyledFormMixin, forms.ModelForm):
    remark = forms.CharField(widget=forms.Textarea(attrs={"rows": 2}), label="Work done")

    class Meta:
        model = Complaint
        fields = ["resolution_photo"]
        labels = {"resolution_photo": "After-repair photo"}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["resolution_photo"].required = True
        self.fields["resolution_photo"].widget.attrs["accept"] = "image/*"

    def clean_resolution_photo(self):
        return validate_photo(self.cleaned_data.get("resolution_photo"))


class FeedbackForm(StyledFormMixin, forms.ModelForm):
    class Meta:
        model = Feedback
        fields = ["rating", "comment"]
        widgets = {
            "rating": forms.Select(choices=[(i, f"{i} ★") for i in range(5, 0, -1)]),
            "comment": forms.Textarea(attrs={"rows": 2, "placeholder": "Optional comment"}),
        }

    def clean_rating(self):
        rating = self.cleaned_data["rating"]
        if not 1 <= rating <= 5:
            raise forms.ValidationError("Rating must be between 1 and 5.")
        return rating


class ComplaintFilterForm(forms.Form):
    q = forms.CharField(required=False, label="Search",
                        widget=forms.TextInput(attrs={"placeholder": "Ticket, road, landmark", "class": "input"}))
    status = forms.ChoiceField(required=False, choices=[("", "All statuses")] + Complaint.STATUS_CHOICES,
                               widget=forms.Select(attrs={"class": "input"}))
    authority = forms.ModelChoiceField(required=False, queryset=Authority.objects.all(), empty_label="All authorities",
                                       widget=forms.Select(attrs={"class": "input"}))
    category = forms.ModelChoiceField(required=False, queryset=DamageCategory.objects.all(), empty_label="All categories",
                                      widget=forms.Select(attrs={"class": "input"}))
    severity = forms.ChoiceField(required=False, choices=[("", "All severities")] + Complaint.SEVERITY_CHOICES,
                                 widget=forms.Select(attrs={"class": "input"}))


# ---------------------------------------------------------------- master data
class AuthorityForm(StyledFormMixin, forms.ModelForm):
    class Meta:
        model = Authority
        fields = ["code", "name", "description", "helpline", "email"]
        widgets = {"description": forms.Textarea(attrs={"rows": 3})}

    def clean_code(self):
        return self.cleaned_data["code"].strip().upper()


class DamageCategoryForm(StyledFormMixin, forms.ModelForm):
    class Meta:
        model = DamageCategory
        fields = ["name", "description", "default_severity"]
        widgets = {"description": forms.Textarea(attrs={"rows": 3})}


class WardForm(StyledFormMixin, forms.ModelForm):
    class Meta:
        model = Ward
        fields = ["name", "zone"]


class RoutingRuleForm(StyledFormMixin, forms.ModelForm):
    class Meta:
        model = RoutingRule
        fields = ["category", "road_type", "authority"]

