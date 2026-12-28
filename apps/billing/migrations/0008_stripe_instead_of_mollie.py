from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("billing", "0007_invoice_mollie_payment_id_alter_payment_match_method")]

    operations = [
        migrations.RenameField("invoice", "mollie_payment_id", "checkout_session_id"),
        migrations.AlterField(
            "invoice", "checkout_session_id",
            models.CharField(blank=True, max_length=80, help_text="Last Stripe Checkout session started for this invoice (cs_...)."),
        ),
        migrations.AlterField(
            "payment", "match_method",
            models.CharField(blank=True, max_length=20, choices=[
                ("reference", "Reference"), ("amount_name", "Amount and name"), ("manual", "Manual"),
                ("online", "Online payment page"), ("stripe", "Stripe")]),
        ),
    ]
