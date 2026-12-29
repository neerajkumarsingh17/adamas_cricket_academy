from datetime import timedelta
from pathlib import Path

import environ
from celery.schedules import crontab
from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parent.parent.parent

env = environ.Env()
environ.Env.read_env(BASE_DIR / ".env")

SECRET_KEY = env("SECRET_KEY")
DEBUG = env.bool("DEBUG", default=False)
ALLOWED_HOSTS = env.list("ALLOWED_HOSTS", default=[])

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

DJANGO_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    # pg_trgm/unaccent lookups for people.services.resolve_person() fuzzy matching.
    "django.contrib.postgres",
]

THIRD_PARTY_APPS = [
    "rest_framework",
    "rest_framework_simplejwt",
    "rest_framework_simplejwt.token_blacklist",
    "django_filters",
    "drf_spectacular",
]

AUTH_USER_MODEL = "iam.User"

LOCAL_APPS = [
    "apps.core",
    "apps.iam",
    "apps.audit",
    "apps.people",
    "apps.admissions.enquiry",
    "apps.admissions.trial",
    "apps.admissions.admission",
    "apps.admissions.student",
    "apps.admissions.parent",
    "apps.admissions.document",
    "apps.admissions.idcard",
    "apps.academics.batch",
    "apps.academics.attendance",
    "apps.finance.fee",
    "apps.finance.payment",
    "apps.engagement.communication",
]

INSTALLED_APPS = DJANGO_APPS + THIRD_PARTY_APPS + LOCAL_APPS

MIDDLEWARE = [
    "apps.core.middleware.RequestIDMiddleware",
    "apps.audit.middleware.CurrentRequestMiddleware",
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"

DATABASES = {
    "default": env.db("DATABASE_URL"),
}

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

# docs/06-conventions.md: timezone is Asia/Kolkata, store UTC, render IST.
LANGUAGE_CODE = "en-in"
TIME_ZONE = "Asia/Kolkata"
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"

REDIS_URL = env("REDIS_URL")
CELERY_BROKER_URL = env("CELERY_BROKER_URL")
CELERY_RESULT_BACKEND = REDIS_URL
CELERY_TASK_SERIALIZER = "json"
CELERY_ACCEPT_CONTENT = ["json"]
CELERY_TIMEZONE = TIME_ZONE

# The first periodic task in this codebase — keeps TrainingSession rows
# generated ~4 weeks ahead of every active batch's weekly schedule
# (apps.academics.batch.services.generate_sessions) without anyone having
# to remember to run the management command by hand.

# Fixed OTP codes for specific test mobile numbers only — "mobile:code,..."
# (any format normalize_mobile_e164 accepts). Every other number still gets
# a random code; blank by default so this is inert unless deliberately
# configured. Unlike DEV_STATIC_OTP (dev.py only, applies to every number),
# this is read in every environment, staging/prod included, but is scoped
# to numbers named here on purpose — SOP data is real users' PII, and a
# fixed code for *every* number would be a live OTP-login bypass.
OTP_TEST_NUMBERS = env("OTP_TEST_NUMBERS", default="")

CELERY_BEAT_SCHEDULE = {
    "generate-training-sessions-weekly": {
        "task": "batch.generate_sessions",
        "schedule": crontab(day_of_week=0, hour=2, minute=0),
    },
}

# docs/07-storage.md: AWS_S3_ENDPOINT_URL points at local MinIO in dev only and is
# unset in staging/production, so boto3 talks to real S3. No code branches on it.
AWS_STORAGE_BUCKET_NAME = env("AWS_STORAGE_BUCKET_NAME", default="")
AWS_S3_REGION_NAME = env("AWS_S3_REGION_NAME", default="ap-south-1")
# Blank (present but empty in .env) means real AWS S3 — None for boto3/
# django-storages, which reject "" as "Invalid endpoint".
AWS_S3_ENDPOINT_URL = env("AWS_S3_ENDPOINT_URL", default="") or None
AWS_DEFAULT_ACL = None
AWS_QUERYSTRING_EXPIRE = 300
AWS_S3_FILE_OVERWRITE = False
AWS_S3_SIGNATURE_VERSION = "s3v4"

# docs/07-storage.md assumes one bucket per environment
# (aca-oms-{dev|staging|prod}); this project instead shares one real
# bucket across environments, so every S3 key apps.admissions.document
# generates is namespaced under this prefix instead — same isolation,
# folder-based rather than bucket-based. Blank by default (nothing to
# namespace against once an environment has its own bucket);
# config/settings/dev.py sets its own default for the shared-bucket case.
AWS_S3_KEY_PREFIX = env("AWS_S3_KEY_PREFIX", default="")

STORAGES = {
    "default": {
        "BACKEND": "storages.backends.s3.S3Storage",
    },
    "staticfiles": {
        "BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage",
    },
}

NOTIFICATION_BACKEND = env("NOTIFICATION_BACKEND", default="console")

# Everything to stdout/stderr so `docker logs` shows it. Without this,
# Django with DEBUG=False only *emails* 500 tracebacks (to ADMINS, unset
# here) — production errors were invisible. LOG_LEVEL=DEBUG to dig deeper.
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "plain": {"format": "%(asctime)s %(levelname)s %(name)s: %(message)s"},
    },
    "handlers": {
        "console": {"class": "logging.StreamHandler", "formatter": "plain"},
    },
    "root": {"handlers": ["console"], "level": env("LOG_LEVEL", default="INFO")},
    "loggers": {
        # Unhandled view exceptions (the 500 tracebacks) are logged here.
        "django.request": {"handlers": ["console"], "level": "ERROR", "propagate": False},
        # PDF rendering (invoices/receipts): font subsetting logs every step
        # at INFO/DEBUG — keep only real problems.
        "fontTools": {"level": "WARNING"},
        "weasyprint": {"level": "WARNING"},
    },
}

# nginx terminates TLS and always sets X-Forwarded-Proto (overwriting any
# client-supplied value), so Django can tell the original request was HTTPS.
# Without this, SECURE_SSL_REDIRECT loops and absolute URLs (pagination
# `next`, presigned callbacks) come out as http://.
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")

# Login OTP (apps.iam.services). "console" generates the code locally and
# logs it; "msg91" has MSG91 generate, SMS and verify it (apps.iam.msg91).
OTP_SMS_BACKEND = env("OTP_SMS_BACKEND", default="console")
# Shown on the login screen when a mobile number isn't registered, only if
# no active Branch has a contact_number set (Branch master data wins).
ACADEMY_CONTACT_NUMBER = env("ACADEMY_CONTACT_NUMBER", default="")

# GST Tax Invoice / Receipt header (apps.finance.payment.invoicing). The
# defaults are the academy's own details; override any of them in .env —
# a new address or GSTIN needs no code release.
ACADEMY_LEGAL_NAME = env("ACADEMY_LEGAL_NAME", default="ADAMAS UNITED SPORTS PRIVATE LIMITED")
ACADEMY_BRAND_NAME = env("ACADEMY_BRAND_NAME", default="ADAMAS CRICKET ACADEMY")
ACADEMY_ADDRESS = env(
    "ACADEMY_ADDRESS",
    default=(
        "2nd Floor, Khalil House, Haute Street Corporate Park, Topsia Rd, Seal Lane, "
        "Topsia, Kolkata, West Bengal 700046"
    ),
)
ACADEMY_EMAIL = env("ACADEMY_EMAIL", default="cricketacademy@adamasunitedsports.com")
ACADEMY_GSTIN = env("ACADEMY_GSTIN", default="19ABACA5780D1ZQ")
# The academy's own state: a payer here is billed CGST 9% + SGST 9%,
# anyone else IGST 18%. A blank state on the payer counts as home state.
ACADEMY_HOME_STATE = env("ACADEMY_HOME_STATE", default="West Bengal")
ACADEMY_HOME_STATE_ALIASES = {"wb", "west bengal", "w.b.", "westbengal"}
# Stored on every invoice for GST returns; never printed on the PDF.
INVOICE_SAC_CODE = env("INVOICE_SAC_CODE", default="999659")
MSG91_API_KEY = env("MSG91_API_KEY", default="")
MSG91_TEMPLATE_ID = env("MSG91_TEMPLATE_ID", default="")
# OTP validity in minutes — sent to MSG91 as otp_expiry and as the DLT
# template's VAR2. Read from the existing `Message_validation_time` key.
MSG91_OTP_EXPIRY_MINUTES = env.int("Message_validation_time", default=5)
if OTP_SMS_BACKEND == "msg91" and not (MSG91_API_KEY and MSG91_TEMPLATE_ID):
    raise ImproperlyConfigured(
        "OTP_SMS_BACKEND=msg91 requires MSG91_API_KEY and MSG91_TEMPLATE_ID."
    )

# Online fee collection (direct-admission desk checkout + payment links).
# PAYMENT_GATEWAY picks the adapter in apps.finance.payment.gateways —
# switching provider is a new adapter plus its own keys below, nothing
# else. Blank, or a gateway whose keys are blank, simply hides the online
# options; cash collection works without any of this.
PAYMENT_GATEWAY = env("PAYMENT_GATEWAY", default="")
# "Send payment link" (texting the payer a gateway link) — paused for now.
# Set PAYMENT_LINKS_ENABLED=true in .env to bring it back; links already
# sent can still be resent or cancelled while it is off.
PAYMENT_LINKS_ENABLED = env.bool("PAYMENT_LINKS_ENABLED", default=False)

# Razorpay — test-mode keys (rzp_test_...) in dev.
RAZORPAY_KEY_ID = env("RAZORPAY_KEY_ID", default="")
RAZORPAY_KEY_SECRET = env("RAZORPAY_KEY_SECRET", default="")
# Dashboard -> Webhooks -> secret for /api/v1/payments/gateway/razorpay/webhook/.
# Optional: without it, staff use "Check payment status" instead.
RAZORPAY_WEBHOOK_SECRET = env("RAZORPAY_WEBHOOK_SECRET", default="")

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "rest_framework_simplejwt.authentication.JWTAuthentication",
    ],
    "DEFAULT_PERMISSION_CLASSES": [
        "rest_framework.permissions.IsAuthenticated",
    ],
    "DEFAULT_FILTER_BACKENDS": [
        "django_filters.rest_framework.DjangoFilterBackend",
    ],
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
    "DEFAULT_PAGINATION_CLASS": "apps.core.pagination.DefaultCursorPagination",
    "EXCEPTION_HANDLER": "apps.core.exceptions.exception_handler",
    "DEFAULT_THROTTLE_RATES": {
        # docs/02-api-spec.md: "public, rate-limited, captcha" for the
        # website enquiry widget. No rate is specified in the docs —
        # 10/hour per IP is a conservative starting point against scripted
        # abuse, tunable without a code change once real traffic is seen.
        "public_enquiry": "10/hour",
    },
}

SIMPLE_JWT = {
    # "Short-lived access, rotating refresh, old refresh blacklisted on
    # use" — docs/02-api-spec.md, Auth section.
    "ACCESS_TOKEN_LIFETIME": timedelta(minutes=15),
    "REFRESH_TOKEN_LIFETIME": timedelta(days=7),
    "ROTATE_REFRESH_TOKENS": True,
    "BLACKLIST_AFTER_ROTATION": True,
    # last_login_at (docs/01-data-model.md section 1) is updated explicitly
    # in apps.iam views instead, since OTP login doesn't go through
    # simplejwt's own TokenObtainPairView at all.
    "UPDATE_LAST_LOGIN": False,
    "USER_ID_FIELD": "id",
    "USER_ID_CLAIM": "user_id",
}

SPECTACULAR_SETTINGS = {
    "TITLE": "ACA-OMS API",
    "DESCRIPTION": "Adamas Cricket Academy Operations & Athlete Management System",
    "VERSION": "1.0.0",
    "SERVE_INCLUDE_SCHEMA": True,
    # drf-spectacular names an enum from the field's owning model+field
    # name, not the Python choices-class name — apps.finance.payment.
    # Payment.status and apps.admissions.trial.TrialRegistration.
    # payment_status both auto-name to "PaymentStatusEnum" despite having
    # completely different values (confirmed/settled/void vs
    # not_applicable/pending/paid/waived), silently mismapping one of them
    # in the generated frontend types. Keyed by a hash of the actual
    # choice values, not the name, so this only affects this one enum.
    "ENUM_NAME_OVERRIDES": {
        "PaymentLedgerStatusEnum": "apps.finance.payment.models.PaymentLedgerStatus",
        # Same problem: AttendanceCorrection.status auto-names to a
        # collision hash ("StatusE94Enum") because three other models also
        # have a `status` field. The values were correct, but a hash suffix
        # changes whenever another status enum is added anywhere, breaking
        # every frontend reference to it — a stable name doesn't.
        "CorrectionStatusEnum": "apps.academics.attendance.models.CorrectionStatus",
    },
}
