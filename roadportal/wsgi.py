import os

from django.core.wsgi import get_wsgi_application

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "roadportal.settings")

application = get_wsgi_application()

if os.environ.get("VERCEL") and os.environ.get("DATABASE_URL"):
    try:
        from django.core.management import call_command
        call_command("migrate", interactive=False, verbosity=0)
        call_command("create_default_users", verbosity=0)
    except Exception:
        pass

app = application
