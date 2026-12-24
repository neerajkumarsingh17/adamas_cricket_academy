"""A student sees their own documents with their verification status, can
re-upload any that aren't verified yet, and can only view a verified one.
"""

import datetime
import io
from unittest.mock import MagicMock, patch

import pytest
from rest_framework.test import APIClient

from apps.admissions.document.models import Document, DocumentStatus
from apps.admissions.student.tests.factories import StudentFactory
from apps.core.tests.factories import DocumentTypeFactory
from apps.iam.models import Role, UserRole
from apps.iam.tests.factories import UserFactory

from .factories import DocumentFactory

PDF = b"%PDF-1.4 a new file"


def _s3():
    client = MagicMock()
    client.generate_presigned_url.return_value = "https://s3.example.com/presigned"
    client.head_object.return_value = {"ContentLength": len(PDF)}
    client.get_object.side_effect = lambda **_: {"Body": io.BytesIO(PDF)}
    return client


def _student_client():
    student = StudentFactory()
    admission = student.admission
    admission.person = student.person
    admission.save(update_fields=["person"])
    user = UserFactory(person=student.person)
    UserRole.objects.create(
        user=user, role=Role.objects.get(code="student"), valid_from=datetime.date(2020, 1, 1)
    )
    client = APIClient()
    client.force_authenticate(user)
    return client, student


def _reupload(client, document, filename="new.pdf"):
    s3 = _s3()
    body = {
        "document_type": str(document.document_type_id),
        "owner_type": document.owner_content_type.model,
        "owner_id": str(document.owner_object_id),
        "filename": filename,
        "mime": "application/pdf",
    }
    with patch("apps.admissions.document.services._s3_client", return_value=s3):
        presign = client.post("/api/v1/documents/presign/", body)
        if presign.status_code != 200:
            return presign, s3
        confirm = client.post(
            "/api/v1/documents/confirm/", {**body, "s3_key": presign.data["s3_key"]}
        )
    return confirm, s3


@pytest.mark.django_db
def test_student_sees_documents_from_their_admission_with_status(seeded_roles):
    client, student = _student_client()
    DocumentFactory(owner=student.admission, status=DocumentStatus.VERIFIED)
    DocumentFactory(owner=student, status=DocumentStatus.REJECTED, rejection_reason="Blurry")
    DocumentFactory(owner=StudentFactory())  # someone else's

    response = client.get("/api/v1/documents/mine/")

    assert response.status_code == 200
    statuses = sorted(d["status"] for d in response.data["results"])
    assert statuses == ["rejected", "verified"]
    rejected = next(d for d in response.data["results"] if d["status"] == "rejected")
    assert rejected["rejection_reason"] == "Blurry"


@pytest.mark.django_db
def test_mine_shows_only_the_newest_file_per_document_type(seeded_roles):
    client, student = _student_client()
    doc_type = DocumentTypeFactory()
    DocumentFactory(owner=student.admission, document_type=doc_type, original_filename="old.pdf")
    DocumentFactory(owner=student, document_type=doc_type, original_filename="new.pdf")

    response = client.get("/api/v1/documents/mine/")

    assert [d["original_filename"] for d in response.data["results"]] == ["new.pdf"]


@pytest.mark.django_db
def test_student_can_open_a_document_from_their_admission(seeded_roles):
    client, student = _student_client()
    document = DocumentFactory(owner=student.admission)

    with patch("apps.admissions.document.services._s3_client", return_value=_s3()):
        response = client.get(f"/api/v1/documents/{document.id}/download/")

    assert response.status_code == 200


@pytest.mark.django_db
def test_student_cannot_open_someone_elses_admission_document(seeded_roles):
    client, _ = _student_client()
    document = DocumentFactory(owner=StudentFactory().admission)

    response = client.get(f"/api/v1/documents/{document.id}/download/")

    assert response.status_code == 404


@pytest.mark.django_db
@pytest.mark.parametrize(
    "status", [DocumentStatus.REJECTED, DocumentStatus.SUBMITTED, DocumentStatus.EXPIRED]
)
def test_reupload_replaces_an_unverified_document_in_place(seeded_roles, status):
    client, student = _student_client()
    document = DocumentFactory(
        owner=student.admission, status=status, rejection_reason="Blurry", s3_key="old/key.pdf"
    )

    response, _ = _reupload(client, document)

    assert response.status_code == 201, response.data
    assert response.data["id"] == str(document.id)
    document.refresh_from_db()
    assert document.status == DocumentStatus.SUBMITTED
    assert document.original_filename == "new.pdf"
    assert document.rejection_reason == ""
    assert Document.objects.filter(document_type=document.document_type).count() == 1
    version = document.versions.get()
    assert (version.version_no, version.s3_key) == (1, "old/key.pdf")


@pytest.mark.django_db
def test_reupload_of_a_rejected_admission_document_resubmits_its_checklist_item(seeded_roles):
    from apps.admissions.admission.models import AdmissionChecklistItem

    client, student = _student_client()
    document = DocumentFactory(owner=student.admission, status=DocumentStatus.REJECTED)
    item = AdmissionChecklistItem.objects.create(
        admission=student.admission,
        document_type=document.document_type,
        document=document,
        status=DocumentStatus.REJECTED,
    )

    response, _ = _reupload(client, document)

    assert response.status_code == 201, response.data
    item.refresh_from_db()
    assert item.status == DocumentStatus.SUBMITTED


@pytest.mark.django_db
def test_a_verified_document_cannot_be_replaced(seeded_roles):
    client, student = _student_client()
    document = DocumentFactory(owner=student.admission, status=DocumentStatus.VERIFIED)

    response, _ = _reupload(client, document)

    assert response.status_code == 400
    assert "verified" in str(response.data).lower()
    document.refresh_from_db()
    assert document.status == DocumentStatus.VERIFIED
    assert not document.versions.exists()


@pytest.mark.django_db
def test_confirm_refuses_a_verified_document_even_without_presign(seeded_roles):
    """The lock is enforced at confirm too, and the orphaned upload is removed."""
    client, student = _student_client()
    document = DocumentFactory(owner=student, status=DocumentStatus.VERIFIED)
    s3 = _s3()

    with patch("apps.admissions.document.services._s3_client", return_value=s3):
        response = client.post(
            "/api/v1/documents/confirm/",
            {
                "document_type": str(document.document_type_id),
                "owner_type": "student",
                "owner_id": str(student.id),
                "s3_key": "documents/student/x/sneaky.pdf",
                "filename": "sneaky.pdf",
                "mime": "application/pdf",
            },
        )

    assert response.status_code == 400
    s3.delete_object.assert_called_once()
    document.refresh_from_db()
    assert document.original_filename == "file.pdf"


@pytest.mark.django_db
def test_mine_requires_documents_view(seeded_roles):
    user = UserFactory()
    UserRole.objects.create(
        user=user, role=Role.objects.get(code="transport"), valid_from=datetime.date(2020, 1, 1)
    )
    client = APIClient()
    client.force_authenticate(user)

    assert client.get("/api/v1/documents/mine/").status_code == 403
