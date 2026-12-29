from .base import *  # noqa: F403

DEBUG = False

# Notifications are queued via Celery (docs/01-data-model.md section 4:
# "Dispatch is always async via Celery") — eager execution means tests can
# assert on the dispatched result without a running broker/worker.
CELERY_TASK_ALWAYS_EAGER = True
CELERY_TASK_EAGER_PROPAGATES = True

# The payment-link flows keep their test coverage while the feature is
# paused in base.py; test_payment_links_paused.py turns it off explicitly.
PAYMENT_LINKS_ENABLED = True

# Never send real SMS from tests, whatever the developer's .env says —
# MSG91 calls are mocked in apps/iam/tests/test_otp.py.
OTP_SMS_BACKEND = "console"

# LOCAL-SETUP.md: the test suite must not touch MinIO/S3 — it fails on
# someone else's machine otherwise. Presign calls are mocked in test code.
STORAGES = {
    "default": {
        "BACKEND": "django.core.files.storage.InMemoryStorage",
    },
    "staticfiles": {
        "BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage",
    },
}
