from django.contrib import admin

from .models import (
    Authority,
    Complaint,
    ComplaintSupport,
    DamageCategory,
    Feedback,
    RoutingRule,
    StatusUpdate,
    UserProfile,
    Ward,
)

admin.site.register(Authority)
admin.site.register(UserProfile)
admin.site.register(Ward)
admin.site.register(DamageCategory)
admin.site.register(RoutingRule)
admin.site.register(Complaint)
admin.site.register(StatusUpdate)
admin.site.register(ComplaintSupport)
admin.site.register(Feedback)
