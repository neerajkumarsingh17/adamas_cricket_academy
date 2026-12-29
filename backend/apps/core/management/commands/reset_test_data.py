"""Wipe Student- and Parent-role data so testing can start from a fresh set.

    python manage.py reset_test_data                      # dry run: shows counts, changes nothing
    python manage.py reset_test_data --confirm <DB_NAME>  # really delete
    python manage.py reset_test_data --include-leads ...  # also every enquiry/trial/admission

DELETES: every Student (and profile, status history, guardian links, batch
enrolments, attendance, ID cards), every Guardian, every login whose roles
are only student/parent, their admissions (+ checklist, intake, consents,
fee lines), payments (ledger, online, admission), documents, approval
requests about them, the enquiries/trials those people came through, the
Person rows nothing kept still needs, and OTP keys in Redis.

KEEPS: staff and their logins, all master data, roles/permissions, batches,
training sessions, trial slots, AuditLog (never deleted — CLAUDE.md), and
StudentCodeSequence (codes continue, never reused).

A student/parent login that appears in AuditLog as an actor can't be
deleted (actor is PROTECT and audit rows are never deleted), so it is
deactivated and detached instead: person unlinked, login_id renamed so the
mobile is free to register again.

Development/testing only: refuses to run with prod/staging settings, is a
dry run unless --confirm names the database, and runs in one transaction
(any failure deletes nothing). Uploaded files in S3 are not removed.
"""

from collections import Counter

from django.conf import settings
from django.contrib.contenttypes.models import ContentType
from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction

PORTAL_ROLE_CODES = {"student", "parent"}


class _DryRun(Exception):
    pass


class Command(BaseCommand):
    help = "Delete all Student/Parent-role data for testing (dry run unless --confirm DB_NAME)."

    def add_arguments(self, parser):
        parser.add_argument(
            "--confirm",
            metavar="DB_NAME",
            help="The database name, typed out, to really delete. Omit for a dry run.",
        )
        parser.add_argument(
            "--include-leads",
            action="store_true",
            help="Also delete every enquiry, trial and admission (the whole funnel).",
        )

    def handle(self, *args, **options):
        module = settings.SETTINGS_MODULE or ""
        if module.endswith((".prod", ".staging")):
            raise CommandError(f"Refusing to run with {module}: development/testing only.")

        db = connection.settings_dict
        self.stdout.write(f"Database: {db.get('NAME')} on {db.get('HOST') or 'localhost'}")
        really = options["confirm"] is not None
        if really and options["confirm"] != db.get("NAME"):
            raise CommandError(f"--confirm must be exactly the database name ({db.get('NAME')!r}).")

        counts: Counter[str] = Counter()
        try:
            with transaction.atomic():
                self._wipe(counts, include_leads=options["include_leads"])
                if not really:
                    raise _DryRun
        except _DryRun:
            pass

        for label, n in sorted(counts.items()):
            if n:
                self.stdout.write(f"  {label}: {n}")
        if really:
            self._clear_otp_keys()
            self.stdout.write(self.style.SUCCESS("Deleted. Fresh Student/Parent data set."))
        else:
            self.stdout.write(
                self.style.WARNING(
                    "DRY RUN — nothing changed. Re-run with "
                    f"--confirm {db.get('NAME')} to delete the above."
                )
            )

    # ------------------------------------------------------------------ #

    def _wipe(self, counts: Counter, *, include_leads: bool) -> None:
        from apps.academics.attendance.models import Attendance
        from apps.academics.batch.models import BatchEnrollment
        from apps.admissions.admission.models import Admission
        from apps.admissions.document.models import Document
        from apps.admissions.enquiry.models import Enquiry
        from apps.admissions.idcard.models import IDCard
        from apps.admissions.student.models import Student
        from apps.admissions.trial.models import TrialRegistration
        from apps.audit.models import AuditLog
        from apps.core.models import ApprovalRequest
        from apps.finance.payment.models import AdmissionPayment, OnlinePayment, Payment
        from apps.iam.models import User
        from apps.people.models import Guardian, Person, Staff

        def delete(qs) -> None:
            _, per_model = qs.delete()
            counts.update(per_model)

        # Who goes ----------------------------------------------------------
        portal_users = (
            User.objects.filter(user_roles__role__code__in=PORTAL_ROLE_CODES)
            .exclude(user_roles__role__code__in=_other_role_codes())
            .distinct()
        )
        portal_user_ids = set(portal_users.values_list("id", flat=True))
        kept_person_ids = set(Staff.objects.values_list("person_id", flat=True)) | set(
            User.objects.exclude(id__in=portal_user_ids)
            .exclude(person_id__isnull=True)
            .values_list("person_id", flat=True)
        )

        student_ids = set(Student.objects.values_list("id", flat=True))
        person_ids = (
            set(Student.objects.values_list("person_id", flat=True))
            | set(Guardian.objects.values_list("person_id", flat=True))
            | set(portal_users.exclude(person_id__isnull=True).values_list("person_id", flat=True))
        )
        admissions = Admission.objects.filter(person_id__in=person_ids) | Admission.objects.filter(
            id__in=Student.objects.values("admission_id")
        )
        if include_leads:
            admissions = Admission.objects.all()
            person_ids |= set(Admission.objects.values_list("person_id", flat=True))
            person_ids |= set(
                Enquiry.objects.exclude(person_id__isnull=True).values_list("person_id", flat=True)
            )
            person_ids |= set(
                TrialRegistration.objects.exclude(person_id__isnull=True).values_list(
                    "person_id", flat=True
                )
            )
        person_ids -= kept_person_ids
        admission_ids = set(admissions.values_list("id", flat=True))

        if include_leads:
            enquiry_ids = set(Enquiry.objects.values_list("id", flat=True))
        else:
            enquiry_ids = set(
                Enquiry.objects.filter(person_id__in=person_ids).values_list("id", flat=True)
            ) | set(
                Admission.objects.filter(id__in=admission_ids)
                .exclude(enquiry_id__isnull=True)
                .values_list("enquiry_id", flat=True)
            )
        trial_ids = set(
            (
                TrialRegistration.objects.filter(enquiry_id__in=enquiry_ids)
                | TrialRegistration.objects.filter(person_id__in=person_ids)
                | TrialRegistration.objects.filter(
                    id__in=Admission.objects.filter(id__in=admission_ids)
                    .exclude(trial_registration_id__isnull=True)
                    .values("trial_registration_id")
                )
            ).values_list("id", flat=True)
        )
        # A kept trial must not point at a deleted enquiry (PROTECT).
        enquiry_ids |= set(
            TrialRegistration.objects.filter(id__in=trial_ids).values_list("enquiry_id", flat=True)
        )

        # Things hanging off students / people / admissions -----------------
        delete(Attendance.objects.filter(student_id__in=student_ids))
        delete(BatchEnrollment.objects.filter(student_id__in=student_ids))
        delete(IDCard.objects.filter(student_id__in=student_ids))
        delete(
            OnlinePayment.objects.filter(person_id__in=person_ids)
            | OnlinePayment.objects.filter(admission_id__in=admission_ids)
        )
        delete(Payment.objects.filter(person_id__in=person_ids))
        delete(AdmissionPayment.objects.filter(admission_id__in=admission_ids))

        owned = {
            Student: student_ids,
            Admission: admission_ids,
            Person: person_ids,
            Guardian: set(
                Guardian.objects.filter(person_id__in=person_ids).values_list("id", flat=True)
            ),
            Enquiry: enquiry_ids,
            TrialRegistration: trial_ids,
        }
        for model, ids in owned.items():
            ct = ContentType.objects.get_for_model(model)
            delete(Document.objects.filter(owner_content_type=ct, owner_object_id__in=ids))
            delete(ApprovalRequest.objects.filter(content_type=ct, object_id__in=ids))
        delete(ApprovalRequest.objects.filter(requested_by_id__in=portal_user_ids))

        # The records themselves (children cascade) ---------------------------
        delete(Student.objects.filter(id__in=student_ids))
        delete(Admission.objects.filter(id__in=admission_ids))
        delete(TrialRegistration.objects.filter(id__in=trial_ids))
        delete(Enquiry.objects.filter(id__in=enquiry_ids))
        delete(Guardian.objects.filter(person_id__in=person_ids))

        # Logins: delete, or detach the ones AuditLog still points at ---------
        audited = set(
            AuditLog.objects.filter(actor_id__in=portal_user_ids).values_list("actor_id", flat=True)
        )
        for user in User.objects.filter(id__in=audited):
            User.objects.filter(pk=user.pk).update(
                is_active=False,
                person=None,
                login_id=f"{user.login_id}~reset~{str(user.pk)[:8]}",
            )
        counts["iam.User (deactivated, kept for audit)"] += len(audited)
        delete(User.objects.filter(id__in=portal_user_ids - audited))

        # People nothing kept still needs ------------------------------------
        still_needed = set(
            User.objects.exclude(person_id__isnull=True).values_list("person_id", flat=True)
        )
        delete(Person.objects.filter(id__in=person_ids - still_needed - kept_person_ids))

    def _clear_otp_keys(self) -> None:
        try:
            import redis

            client = redis.from_url(settings.REDIS_URL)
            n = sum(client.delete(key) for key in client.scan_iter("otp:*"))
            self.stdout.write(f"  redis otp:* keys: {n}")
        except Exception as exc:  # Redis down must not undo a committed reset
            self.stdout.write(self.style.WARNING(f"  Could not clear OTP keys in Redis: {exc}"))


def _other_role_codes() -> list[str]:
    from apps.iam.models import Role

    return list(Role.objects.exclude(code__in=PORTAL_ROLE_CODES).values_list("code", flat=True))
