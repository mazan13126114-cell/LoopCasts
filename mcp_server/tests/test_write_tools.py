import asyncio
from datetime import date
from decimal import Decimal

import pytest

from apps.accounts.models import Account
from apps.billing.models import Invoice
from apps.core.models import MCPAudit
from apps.customers.models import Customer
from apps.orders.models import Order, Product
from mcp_server.server import mcp
from mcp_server import write_tools

pytestmark = pytest.mark.django_db


def call(name, **kwargs):
    """Call a registered tool by name through the server's tool manager."""
    tool = next(t for t in asyncio.run(mcp.list_tools()) if t.name == name)
    assert tool is not None
    return _FUNCS[name](**kwargs)


_FUNCS = {}


@pytest.fixture(autouse=True)
def _collect_funcs():
    if not _FUNCS:
        class Grab:
            def tool(self):
                def deco(fn):
                    _FUNCS[fn.__name__] = fn
                    return fn
                return deco
        write_tools.register(Grab())


@pytest.fixture
def writes_on(monkeypatch):
    monkeypatch.setenv("MCP_ALLOW_WRITES", "true")


def make_order(email="w@example.com"):
    c = Customer.objects.create(email=email, name="Wout Test", country="BE")
    p = Product.objects.get(code="yearly")
    return Order.objects.create(customer=c, product=p, order_date=date(2026, 7, 1), country="BE",
                                price_excl=Decimal("149.00"), vat_amount=Decimal("31.29"), total=Decimal("180.29"),
                                status="pending", source="web")


def test_write_tools_are_registered():
    names = {t.name for t in asyncio.run(mcp.list_tools())}
    assert {"pending_orders", "create_invoice_for_order", "mark_invoice_as_paid", "update_customer", "change_account"} <= names


def test_writes_refused_without_env(monkeypatch):
    monkeypatch.delenv("MCP_ALLOW_WRITES", raising=False)
    o = make_order()
    assert "error" in call("create_invoice_for_order", order_id=o.pk, confirm=True)
    assert Invoice.objects.count() == 0


def test_preview_changes_nothing_then_confirm_creates_invoice(writes_on):
    o = make_order()
    preview = call("create_invoice_for_order", order_id=o.pk)
    assert preview["preview"] is True and Invoice.objects.count() == 0
    done = call("create_invoice_for_order", order_id=o.pk, confirm=True)
    assert done["done"] and Invoice.objects.count() == 1
    assert MCPAudit.objects.filter(tool="create_invoice_for_order").count() == 1
    # second time refused: order is no longer pending
    assert "error" in call("create_invoice_for_order", order_id=o.pk, confirm=True)


def test_mark_paid_activates_account_and_returns_link(writes_on):
    o = make_order()
    inv = call("create_invoice_for_order", order_id=o.pk, confirm=True)["invoice_number"]
    assert call("mark_invoice_as_paid", invoice_number=inv)["preview"] is True
    done = call("mark_invoice_as_paid", invoice_number=inv, confirm=True)
    assert done["status"] == "paid" and "set_password_link" in done
    assert Account.objects.get(customer=o.customer).active


def test_update_customer_preview_confirm_and_audit_has_no_values(writes_on):
    make_order()
    p = call("update_customer", email="W@example.com", company="New Co BV", country="nl")
    assert p["changes"]["company"]["to"] == "New Co BV"
    call("update_customer", email="w@example.com", company="New Co BV", country="nl", confirm=True)
    c = Customer.objects.get(email="w@example.com")
    assert (c.company, c.country) == ("New Co BV", "NL")
    entry = MCPAudit.objects.get(tool="update_customer")
    assert "New Co" not in entry.summary and "company" in entry.summary
    assert "error" in call("update_customer", email="w@example.com", country="Belgium", confirm=True)


def test_change_account_end_date_and_deactivate(writes_on):
    o = make_order()
    acc = Account.objects.create(customer=o.customer, product=o.product, active=True,
                                 start_date=date(2026, 1, 1), end_date=date(2027, 1, 1))
    call("change_account", account_id=acc.pk, end_date="2027-06-30", active=False, confirm=True)
    acc.refresh_from_db()
    assert (acc.end_date, acc.active) == (date(2027, 6, 30), False)
    assert "error" in call("change_account", account_id=acc.pk, end_date="30/06/2027")


def test_customer_overview_lists_orders_and_invoices(writes_on):
    o = make_order()
    call("create_invoice_for_order", order_id=o.pk, confirm=True)
    data = call("customer_overview", email="W@example.com")
    assert data["orders"][0]["order_id"] == o.pk and data["invoices"][0]["status"] == "open"
    assert "Wout" not in str(data) and "error" in call("customer_overview", email="nobody@example.com")


def test_send_invoice_email_preview_then_send(writes_on, settings):
    from unittest.mock import patch
    settings.N8N_INVOICE_WEBHOOK = "http://n8n.test/invoice"
    o = make_order()
    inv = call("create_invoice_for_order", order_id=o.pk, confirm=True)["invoice_number"]
    with patch("apps.billing.notify.post_webhook", return_value=True) as hook:
        p = call("send_invoice_email", invoice_number=inv)
        assert p["preview"] and p["to"] == "w***@example.com" and not hook.called
        done = call("send_invoice_email", invoice_number=inv, confirm=True)
    assert done["done"] and hook.call_args.args[1]["invoice_number"] == inv
    assert MCPAudit.objects.filter(tool="send_invoice_email").count() == 1
    with patch("apps.billing.notify.post_webhook", return_value=False):
        assert "error" in call("send_invoice_email", invoice_number=inv, confirm=True)


def test_send_payment_confirmation_only_for_paid(writes_on, settings):
    from unittest.mock import patch
    settings.N8N_PAYMENT_WEBHOOK = "http://n8n.test/payment"
    o = make_order()
    inv = call("create_invoice_for_order", order_id=o.pk, confirm=True)["invoice_number"]
    assert "error" in call("send_payment_confirmation", invoice_number=inv, confirm=True)
    with patch("apps.billing.notify.post_webhook", return_value=True):
        call("mark_invoice_as_paid", invoice_number=inv, confirm=True)
    with patch("apps.billing.notify.post_webhook", return_value=True) as hook:
        done = call("send_payment_confirmation", invoice_number=inv, confirm=True)
    payload = hook.call_args.args[1]
    assert done["done"] and payload["end_date"] and payload["receipt_url"].endswith(f"{inv}.pdf")
