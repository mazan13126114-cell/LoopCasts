from django.db import migrations


def backfill(apps, schema_editor):
    """Paid web-order invoices that were paid on the payment page before payments were recorded."""
    Invoice = apps.get_model("billing", "Invoice")
    Payment = apps.get_model("billing", "Payment")
    paid = Invoice.objects.filter(status="paid", order__source="web", payments__isnull=True)
    for inv in paid:
        Payment.objects.create(
            booking_date=inv.paid_date or inv.issue_date, amount=inv.total, counterparty_name=inv.customer_name_snapshot,
            message=f"Invoice {inv.number}", matched_invoice=inv, match_method="online", imported_from="payment page (backfill)",
        )


class Migration(migrations.Migration):
    dependencies = [("billing", "0005_alter_payment_match_method"), ("orders", "0008_discount_claimed_fields")]
    operations = [migrations.RunPython(backfill, migrations.RunPython.noop)]
