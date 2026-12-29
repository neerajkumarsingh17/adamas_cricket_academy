"""GST Tax Invoice + Receipt ("Classic ledger" design).

- Receipt: issued the moment a payment is recorded — the Payment's own
  `confirmation_no` (RCT/{FY}/00001). Before approval its PDF shows
  "Awaiting verification"; after approval it references the invoice and
  shows "✓ Payment verified".
- Tax Invoice: issued only when Administration / Academy Head approve the
  payment against the bank statement (services.mark_settled ->
  issue_invoice), numbered ACA/{FY}/00001. Fees are GST-inclusive.

PDFs are rendered with WeasyPrint from templates/payment/*.html, using the
self-hosted fonts in pdf_assets/fonts (no network fetch at render time).
Once final, a PDF is stored (S3 in deployed environments) and served from
there; a pending receipt is rendered on demand and not stored.
"""

import datetime
import logging
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

from django.conf import settings
from django.core.files.base import ContentFile
from django.db import transaction
from django.template.loader import render_to_string
from django.utils import timezone

from .models import DocumentNumberCounter, Invoice, Payment, PaymentLedgerStatus, PaymentMode

logger = logging.getLogger(__name__)

ASSETS_DIR = Path(__file__).resolve().parent / "pdf_assets"
# Trailing slash: relative url()/src in the templates resolve *inside* it.
ASSETS_BASE_URL = ASSETS_DIR.as_uri() + "/"
GST_RATE = Decimal("0.18")
PAISE = Decimal("0.01")
RUPEE = Decimal("1")

INVOICE_SERIES = "ACA"
RECEIPT_SERIES = "RCT"


# --- Numbering --- #


def financial_year(on: datetime.date | None = None) -> str:
    """1 Apr 2026 – 31 Mar 2027 -> "2026-27"."""
    on = on or timezone.localdate()
    start = on.year if on.month >= 4 else on.year - 1
    return f"{start}-{(start + 1) % 100:02d}"


@transaction.atomic
def next_document_number(series: str, *, on: datetime.date | None = None) -> str:
    """ "ACA/2026-27/00001" — sequential per series and financial year. The
    counter row is locked for the rest of the caller's transaction, so two
    concurrent issues can't take the same number, and a rollback gives
    the number back (never skipped, never reused)."""
    fy = financial_year(on)
    DocumentNumberCounter.objects.get_or_create(series=series, financial_year=fy)
    counter = DocumentNumberCounter.objects.select_for_update().get(
        series=series, financial_year=fy
    )
    counter.last_value += 1
    counter.save(update_fields=["last_value"])
    return f"{series}/{fy}/{counter.last_value:05d}"


# --- GST --- #


def _is_home_state(state: str) -> bool:
    home = settings.ACADEMY_HOME_STATE.strip().lower()
    value = (state or "").strip().lower()
    return not value or value == home or value in settings.ACADEMY_HOME_STATE_ALIASES


def split_gst(total: Decimal, *, intra_state: bool) -> dict[str, Decimal | None]:
    """Split a GST-inclusive total. Taxable value is the total / 1.18
    rounded to the rupee; the rest is tax — halved into CGST + SGST
    (intra-state) or all IGST (inter-state). ₹2,500 -> 2,119.00 +
    190.50 + 190.50."""
    total = Decimal(total).quantize(PAISE)
    taxable = (total / (1 + GST_RATE)).quantize(RUPEE, rounding=ROUND_HALF_UP).quantize(PAISE)
    tax = total - taxable
    if intra_state:
        cgst = (tax / 2).quantize(PAISE, rounding=ROUND_HALF_UP)
        return {
            "taxable_value": taxable,
            "cgst_amount": cgst,
            "sgst_amount": tax - cgst,
            "igst_amount": None,
            "total_value": total,
        }
    return {
        "taxable_value": taxable,
        "cgst_amount": Decimal("0.00"),
        "sgst_amount": Decimal("0.00"),
        "igst_amount": tax,
        "total_value": total,
    }


# --- Amount in words (Indian system: thousand, lakh, crore) --- #

_ONES = (
    "Zero One Two Three Four Five Six Seven Eight Nine Ten Eleven Twelve Thirteen "
    "Fourteen Fifteen Sixteen Seventeen Eighteen Nineteen"
).split()
_TENS = "_ _ Twenty Thirty Forty Fifty Sixty Seventy Eighty Ninety".split()


def _below_hundred(n: int) -> str:
    if n < 20:
        return _ONES[n]
    tens, ones = divmod(n, 10)
    return _TENS[tens] + (f" {_ONES[ones]}" if ones else "")


def _below_thousand(n: int) -> str:
    hundreds, rest = divmod(n, 100)
    parts = []
    if hundreds:
        parts.append(f"{_ONES[hundreds]} Hundred")
    if rest:
        parts.append(_below_hundred(rest))
    return " ".join(parts)


def _integer_words(n: int) -> str:
    if n == 0:
        return "Zero"
    parts = []
    crore, n = divmod(n, 10_000_000)
    lakh, n = divmod(n, 100_000)
    thousand, n = divmod(n, 1000)
    if crore:
        parts.append(f"{_integer_words(crore)} Crore")
    if lakh:
        parts.append(f"{_below_hundred(lakh)} Lakh")
    if thousand:
        parts.append(f"{_below_hundred(thousand)} Thousand")
    if n:
        parts.append(_below_thousand(n))
    return " ".join(parts)


def amount_in_words(amount: Decimal) -> str:
    """2500 -> "Rupees Two Thousand Five Hundred Only";
    125000.5 -> "Rupees One Lakh Twenty Five Thousand and Fifty Paise Only"."""
    amount = Decimal(amount).quantize(PAISE)
    rupees = int(amount)
    paise = int((amount - rupees) * 100)
    words = f"Rupees {_integer_words(rupees)}"
    if paise:
        words += f" and {_below_hundred(paise)} Paise"
    return f"{words} Only"


# --- Who / what is billed --- #


def _person_name(person) -> str:
    return f"{person.first_name} {person.last_name}".strip()


def _billing_details(payment: Payment) -> dict:
    """Billed To, programme, schedule and place of supply for a payment:
    the student's primary guardian pays for the student; anyone else is
    billed in their own name."""
    from apps.academics.batch.models import BatchEnrollment
    from apps.admissions.admission.models import AdmissionIntake
    from apps.admissions.student.models import Student
    from apps.people.models import StudentGuardian

    person = payment.person
    student = Student.objects.filter(person=person).order_by("-admission_date").first()
    details = {
        "student": student,
        "billed_to_name": _person_name(person),
        "billed_to_detail": "",
        "program_label": "",
        "schedule_label": "",
        "place_of_supply": person.state or settings.ACADEMY_HOME_STATE,
    }
    if student is None:
        return details

    link = (
        StudentGuardian.objects.filter(student=student)
        .select_related("guardian__person")
        .order_by("-is_primary", "created_at")
        .first()
    )
    if link is not None:
        guardian = link.guardian.person
        details["billed_to_name"] = _person_name(guardian)
        details["billed_to_detail"] = (
            f"Parent/Guardian of {_person_name(person)} ({student.student_code})"
        )
        details["place_of_supply"] = guardian.state or person.state or settings.ACADEMY_HOME_STATE
    else:
        details["billed_to_detail"] = f"Student ({student.student_code})"

    intake = AdmissionIntake.objects.filter(admission_id=student.admission_id).first()
    programme = "Residential" if student.residential else "Non-Residential"
    if intake is not None and intake.days_per_week and not student.residential:
        programme += f" · {intake.days_per_week} days a week"
    details["program_label"] = f"Cricket coaching — {programme}"

    enrollment = (
        BatchEnrollment.objects.filter(student=student, is_active=True)
        .select_related("batch")
        .first()
    )
    if enrollment is not None:
        batch = enrollment.batch
        days = ", ".join(
            "Mon Tue Wed Thu Fri Sat Sun".split()[int(d) - 1]
            for d in batch.weekdays.split(",")
            if d.strip().isdigit()
        )
        details["schedule_label"] = (
            f"{batch.name} · {batch.get_session_display()} · {days} "
            f"{batch.start_time:%H:%M}–{batch.end_time:%H:%M}"
        )
    return details


def _description(payment: Payment) -> str:
    label = payment.payment_type.label
    if payment.billing_period:
        return f"{label} — {payment.billing_period:%B %Y}"
    return label


# --- Issuing --- #


def issue_invoice(payment: Payment, *, on: datetime.date | None = None) -> Invoice:
    """Create the Tax Invoice for an approved payment (called inside
    mark_settled's transaction). Refuses anything not approved."""
    if payment.status != PaymentLedgerStatus.SETTLED:
        raise ValueError("A Tax Invoice is only issued for an approved (settled) payment.")
    existing = Invoice.objects.filter(payment=payment).first()
    if existing is not None:
        return existing
    on = on or timezone.localdate()
    details = _billing_details(payment)
    amounts = split_gst(payment.amount, intra_state=_is_home_state(details["place_of_supply"]))
    return Invoice.objects.create(
        payment=payment,
        invoice_number=next_document_number(INVOICE_SERIES, on=on),
        financial_year=financial_year(on),
        date_of_issue=on,
        description=_description(payment),
        sac_code=settings.INVOICE_SAC_CODE,
        **details,
        **amounts,
    )


# --- Rendering --- #


def _company() -> dict:
    return {
        "legal_name": settings.ACADEMY_LEGAL_NAME,
        "brand_name": settings.ACADEMY_BRAND_NAME,
        "address": settings.ACADEMY_ADDRESS,
        "email": settings.ACADEMY_EMAIL,
        "gstin": settings.ACADEMY_GSTIN,
    }


def _user_name(user) -> str:
    if user is None:
        return ""
    if user.person_id:
        return _person_name(user.person)
    return user.login_id


def format_inr(value) -> str:
    """2500 -> "2,500.00", 125000 -> "1,25,000.00" (Indian digit grouping)."""
    amount = Decimal(value).quantize(PAISE)
    sign = "-" if amount < 0 else ""
    rupees, paise = f"{abs(amount):.2f}".split(".")
    if len(rupees) > 3:
        head, tail = rupees[:-3], rupees[-3:]
        groups: list[str] = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        if head:
            groups.insert(0, head)
        rupees = ",".join(groups) + "," + tail
    return f"{sign}{rupees}.{paise}"


def _date(value: datetime.date) -> str:
    return value.strftime("%d-%m-%Y")


# --- Document data ---
# Both PDFs are built from ONE generic shape (below) and rendered by two
# layout-only templates: templates/payment/invoice.html and receipt.html.
# Everything printed — labels, numbers, rows, totals, footer text — is
# decided here; a design change is a template edit only, a wording or
# value change is a change here only.
#
#   doc = {
#     "title", "label",                       # <title>, "TAX INVOICE"
#     "badge": {"text", "tone": ok|wait} | None,
#     "company": {legal_name, brand_name, address, email, gstin},
#     "meta": [{"label", "value", "mono"}],   # left column
#     "party": {"heading", "name", "lines": [..]},
#     "items": {"columns": [{"label", "num"}], "rows": [[{"value", "num", "mono"}]]},
#     "totals": [{"label", "value"}],         # before the bold total
#     "total": {"label", "value"},
#     "words",
#     "history": {"title", "columns", "rows"} | None,
#     "declaration", "signature": {"title", "for"} | None,
#   }


def _table(columns: list[dict], rows: list[list[str]]) -> dict:
    """Each cell carries its column's alignment, so templates just loop."""
    return {
        "columns": columns,
        "rows": [
            [
                {"value": value, "num": col.get("num", False), "mono": col.get("mono", False)}
                for col, value in zip(columns, row, strict=True)
            ]
            for row in rows
        ],
    }


def _money(value) -> str:
    return f"₹{format_inr(value)}"


def _party(heading: str, details: dict) -> dict:
    lines = [
        details[key]
        for key in ("billed_to_detail", "program_label", "schedule_label", "place_of_supply")
        if details.get(key)
    ]
    return {"heading": heading, "name": details["billed_to_name"], "lines": lines}


def _gst_rows(invoice: Invoice) -> list[dict]:
    rows = [{"label": "Taxable value", "value": _money(invoice.taxable_value)}]
    if invoice.is_inter_state:
        rows.append({"label": "IGST @ 18%", "value": _money(invoice.igst_amount)})
    else:
        rows.append({"label": "CGST @ 9%", "value": _money(invoice.cgst_amount)})
        rows.append({"label": "SGST @ 9%", "value": _money(invoice.sgst_amount)})
    return rows


def _details_of(invoice: Invoice) -> dict:
    return {
        "billed_to_name": invoice.billed_to_name,
        "billed_to_detail": invoice.billed_to_detail,
        "program_label": invoice.program_label,
        "schedule_label": invoice.schedule_label,
        "place_of_supply": invoice.place_of_supply,
    }


def invoice_document(invoice: Invoice) -> dict:
    return {
        "title": f"Tax Invoice {invoice.invoice_number}",
        "label": "TAX INVOICE",
        "badge": None,
        "company": _company(),
        "meta": [
            {"label": "Invoice no.", "value": invoice.invoice_number, "mono": True},
            {"label": "Date of issue", "value": _date(invoice.date_of_issue), "mono": True},
            {"label": "Place of supply", "value": invoice.place_of_supply, "mono": False},
            {"label": "Reverse charge", "value": "No", "mono": False},
        ],
        "party": _party("Billed to", _details_of(invoice)),
        "items": _table(
            [
                {"label": "Description"},
                {"label": "Qty", "num": True},
                {"label": "Rate (₹)", "num": True},
                {"label": "Taxable value (₹)", "num": True},
            ],
            [
                [
                    invoice.description,
                    "1",
                    format_inr(invoice.taxable_value),
                    format_inr(invoice.taxable_value),
                ]
            ],
        ),
        "totals": _gst_rows(invoice),
        "total": {"label": "Total", "value": _money(invoice.total_value)},
        "words": amount_in_words(invoice.total_value),
        "history": None,
        "declaration": (
            "This is a system-generated invoice and is valid without a physical signature. "
            "Subject to West Bengal jurisdiction."
        ),
        "signature": {
            "title": "Authorised Signatory",
            "for": f"for {settings.ACADEMY_LEGAL_NAME}",
        },
    }


def receipt_document(payment: Payment) -> dict:
    """Before approval: amount received, "Awaiting verification". After:
    against-invoice reference, GST breakdown, "✓ Payment verified"."""
    invoice = Invoice.objects.filter(payment=payment).first()
    details = _details_of(invoice) if invoice else _billing_details(payment)
    description = invoice.description if invoice else _description(payment)
    if invoice is not None:
        against = f"{invoice.invoice_number} · {_date(invoice.date_of_issue)}"
        item_columns = ["Rate (₹)", "Taxable value (₹)"]
        item_value = format_inr(invoice.taxable_value)
        totals = _gst_rows(invoice)
        badge = {"text": "✓ Payment verified", "tone": "ok"}
        verified_by = _user_name(payment.settled_by)
        declaration = (
            "This is a computer-generated receipt and does not need a signature. "
            "The payment has been matched against the bank statement."
        )
    else:
        against = "Issued once verified"
        item_columns = ["Amount (₹)", "Total (₹)"]
        item_value = format_inr(payment.amount)
        totals = []
        badge = {"text": "Awaiting verification", "tone": "wait"}
        verified_by = "Pending"
        declaration = (
            "This is a computer-generated receipt and does not need a signature. "
            "The payment will be matched against the bank statement; the Tax Invoice "
            "is issued once it is verified."
        )
    method = PaymentMode(payment.payment_mode).label
    if payment.reference_no:
        method = f"{method} · {payment.reference_no}"
    return {
        "title": f"Receipt {payment.confirmation_no}",
        "label": "RECEIPT",
        "badge": badge,
        "company": _company(),
        "meta": [
            {"label": "Receipt no.", "value": payment.confirmation_no, "mono": True},
            {"label": "Against invoice", "value": against, "mono": invoice is not None},
            {"label": "Date paid", "value": _date(payment.payment_date), "mono": True},
            {"label": "Place of supply", "value": details["place_of_supply"], "mono": False},
        ],
        "party": _party("Received from", details),
        "items": _table(
            [
                {"label": "Description"},
                {"label": "Qty", "num": True},
                {"label": item_columns[0], "num": True},
                {"label": item_columns[1], "num": True},
            ],
            [[description, "1", item_value, item_value]],
        ),
        "totals": totals,
        "total": {"label": "Amount received", "value": _money(payment.amount)},
        "words": amount_in_words(payment.amount),
        "history": {
            "title": "Payment history",
            **_table(
                [
                    {"label": "Payment method"},
                    {"label": "Date", "mono": True},
                    {"label": "Amount paid (₹)", "num": True},
                    {"label": "Verified by"},
                ],
                [[method, _date(payment.payment_date), format_inr(payment.amount), verified_by]],
            ),
        },
        "declaration": declaration,
        "signature": None,
    }


def _render(template: str, doc: dict) -> bytes:
    from weasyprint import HTML

    html = render_to_string(template, {"doc": doc})
    return HTML(string=html, base_url=ASSETS_BASE_URL).write_pdf()


def _file_name(number: str) -> str:
    return number.replace("/", "-") + ".pdf"


def render_invoice_pdf(invoice: Invoice) -> bytes:
    return _render("payment/invoice.html", invoice_document(invoice))


def render_receipt_pdf(payment: Payment) -> bytes:
    return _render("payment/receipt.html", receipt_document(payment))


def _stored_or_rendered(invoice: Invoice, field: str, name: str, render) -> bytes:
    """Serve the stored final PDF; on first request render and store it.
    Storage trouble (S3 down, misconfigured) never blocks the download:
    the freshly rendered PDF is served and storing is retried next time."""
    stored = getattr(invoice, field)
    if stored:
        try:
            with stored.open("rb") as fh:
                return fh.read()
        except Exception:
            logger.warning("Could not read stored %s for %s", field, invoice, exc_info=True)
    pdf = render()
    try:
        getattr(invoice, field).save(name, ContentFile(pdf), save=True)
    except Exception:
        logger.warning("Could not store %s for %s", field, invoice, exc_info=True)
    return pdf


def invoice_pdf_bytes(invoice: Invoice) -> bytes:
    """The stored PDF, rendering and storing it on first request."""
    return _stored_or_rendered(
        invoice, "pdf", _file_name(invoice.invoice_number), lambda: render_invoice_pdf(invoice)
    )


def receipt_pdf_bytes(payment: Payment) -> bytes:
    """A verified receipt is final: stored on first request like the
    invoice. A receipt still awaiting verification is rendered fresh."""
    invoice = Invoice.objects.filter(payment=payment).first()
    if invoice is None:
        return render_receipt_pdf(payment)
    return _stored_or_rendered(
        invoice,
        "receipt_pdf",
        _file_name(payment.confirmation_no),
        lambda: render_receipt_pdf(payment),
    )


def document_file_name(number: str) -> str:
    return _file_name(number)
