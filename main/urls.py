from django.contrib.auth import views as auth_views
from django.urls import path, reverse_lazy

from . import views

urlpatterns = [
    # Public
    path("health/", views.health_check, name="health_check"),
    path("", views.landing, name="landing"),
    path("track/", views.track_ticket, name="track_ticket"),
    path("map/", views.public_map, name="public_map"),
    path("api/map/", views.api_map_data, name="api_map_data"),

    # Authentication
    path("register/", views.register_view, name="register"),
    path("login/", views.login_view, name="login"),
    path("logout/", views.logout_view, name="logout"),
    path("dashboard/", views.dashboard, name="dashboard"),
    path(
        "password-reset/",
        auth_views.PasswordResetView.as_view(
            template_name="registration/password_reset_form.html",
            email_template_name="registration/password_reset_email.html",
            subject_template_name="registration/password_reset_subject.txt",
            success_url=reverse_lazy("password_reset_done"),
        ),
        name="password_reset_request",
    ),
    path(
        "password-reset/done/",
        auth_views.PasswordResetDoneView.as_view(template_name="registration/password_reset_done.html"),
        name="password_reset_done",
    ),
    path(
        "reset/<uidb64>/<token>/",
        auth_views.PasswordResetConfirmView.as_view(
            template_name="registration/password_reset_confirm.html",
            success_url=reverse_lazy("password_reset_complete"),
        ),
        name="password_reset_confirm",
    ),
    path(
        "reset/done/",
        auth_views.PasswordResetCompleteView.as_view(template_name="registration/password_reset_complete.html"),
        name="password_reset_complete",
    ),

    # Citizen
    path("my-complaints/", views.my_complaints, name="my_complaints"),
    path("profile/update/", views.update_profile, name="update_profile"),
    path("complaints/new/", views.complaint_create, name="complaint_create"),
    path("complaints/<int:pk>/", views.complaint_detail, name="complaint_detail"),
    path("complaints/<int:pk>/pdf/", views.complaint_pdf, name="complaint_pdf"),
    path("complaints/<int:pk>/edit/", views.complaint_edit, name="complaint_edit"),
    path("complaints/<int:pk>/delete/", views.complaint_delete, name="complaint_delete"),
    path("complaints/<int:pk>/feedback/", views.complaint_feedback, name="complaint_feedback"),
    path("complaints/<int:pk>/reopen/", views.complaint_reopen, name="complaint_reopen"),

    # Super Administrator (Control Room)
    path("control/", views.control_dashboard, name="control_dashboard"),
    path("control/complaints/", views.control_complaints, name="control_complaints"),
    path("control/complaints/<int:pk>/assign/", views.complaint_assign, name="complaint_assign"),
    path("control/complaints/<int:pk>/reject/", views.complaint_reject, name="complaint_reject"),
    path("control/complaints/<int:pk>/close/", views.complaint_close, name="complaint_close"),
    path("control/officers/", views.officer_accounts, name="officer_accounts"),
    path("control/master/<str:kind>/", views.master_list, name="master_list"),
    path("control/master/<str:kind>/new/", views.master_form, name="master_create"),
    path("control/master/<str:kind>/<int:pk>/edit/", views.master_form, name="master_edit"),
    path("control/master/<str:kind>/<int:pk>/delete/", views.master_delete, name="master_delete"),

    # Authority Officer (GBA / BWSSB / NHAI)
    path("authority/", views.authority_dashboard, name="authority_dashboard"),
    path("authority/complaints/<int:pk>/accept/", views.complaint_accept, name="complaint_accept"),
    path("authority/complaints/<int:pk>/progress/", views.complaint_progress, name="complaint_progress"),
    path("authority/complaints/<int:pk>/resolve/", views.complaint_resolve, name="complaint_resolve"),
    path("authority/complaints/<int:pk>/return/", views.complaint_return, name="complaint_return"),

    # Analytics & AJAX APIs
    path("analytics/", views.analytics, name="analytics"),
    path("api/analytics/", views.api_analytics, name="api_analytics"),
    path("api/suggest-authority/", views.api_suggest_authority, name="api_suggest_authority"),
    path("api/complaints/<int:pk>/support/", views.api_toggle_support, name="api_toggle_support"),
]
