import django_filters

from .models import Payment


class PaymentFilter(django_filters.FilterSet):
    """`date_from`/`date_to` are on payment_date (the day the money was
    paid), inclusive — the Payment approvals page defaults both to today.
    `status=confirmed` is "awaiting approval", `status=settled` "approved"."""

    date_from = django_filters.DateFilter(field_name="payment_date", lookup_expr="gte")
    date_to = django_filters.DateFilter(field_name="payment_date", lookup_expr="lte")

    class Meta:
        model = Payment
        fields = ["status", "payment_type", "payment_mode", "date_from", "date_to"]
