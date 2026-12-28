"""Write tools for the LoopCasts MCP server.

Every tool works in two calls: without confirm=True it only returns a preview of the change;
with confirm=True it executes and records an MCPAudit row. Writes are refused unless the
environment variable MCP_ALLOW_WRITES is true (set it only for the local Claude Desktop server).
"""
import os
from datetime import date
from typing import Annotated

from django.db import transaction

from apps.accounts.models import Account
from apps.accounts.services import set_password_link
from apps.billing.models import Invoice
from apps.billing.services import InvoiceError, create_invoice, mark_invoice_paid, record_payment
from apps.core.models import MCPAudit
from apps.customers.models import Customer
from apps.orders.models import Order

EDITABLE_CUSTOMER_FIELDS = ("name", "company", "address", "country", "vat_number")


def writes_enabled() -> bool:
    return os.environ.get("MCP_ALLOW_WRITES", "").strip().lower() in ("1", "true", "yes", "on")


def _refused():
    return {"error": "Write tools are disabled. Set MCP_ALLOW_WRITES=true in the MCP server's environment to enable them."}


def _audit(tool, obj, summary):
    MCPAudit.objects.create(tool=tool, object_type=type(obj).__name__, object_id=str(obj.pk), summary=summary[:300])


def _preview(action: str, details: dict) -> dict:
    return {"preview": True, "action": action, **details,
            "next_step": "Show this to the user. Call the same tool again with confirm=true only after they approve."}


def register(mcp):
    @mcp.tool()
    def pending_orders(limit: Annotated[int, "Max rows (1-50)"] = 20) -> dict:
        """List orders waiting for an invoice (status pending), oldest first, with their order id."""
        limit = max(1, min(int(limit), 50))
        qs = Order.objects.filter(status="pending").select_related("customer", "product").order_by("order_date", "id")
        rows = [
            {"order_id": o.pk, "order_date": o.order_date.isoformat() if o.order_date else None,
             "customer": str(o.customer), "product": o.product.name if o.product else None,
             "total": str(o.total), "source": o.source}
            for o in qs[:limit]
        ]
        return {"count": qs.count(), "orders": rows, "truncated": qs.count() > limit}

    @mcp.tool()
    def create_invoice_for_order(
        order_id: Annotated[int, "The order id (see pending_orders)"],
        confirm: Annotated[bool, "False = preview only, True = create the invoice"] = False,
    ) -> dict:
        """Create the next-numbered invoice (with PDF) for a pending order."""
        if not writes_enabled():
            return _refused()
        order = Order.objects.select_related("customer", "product").filter(pk=order_id).first()
        if order is None:
            return {"error": f"Order {order_id} not found."}
        if order.status != "pending":
            return {"error": f"Order {order_id} has status '{order.status}'; only pending orders can be invoiced."}
        if not confirm:
            return _preview("create invoice", {
                "order_id": order.pk, "customer": str(order.customer),
                "product": order.product.name if order.product else None, "total": str(order.total),
            })
        try:
            invoice = create_invoice(order)
        except InvoiceError as exc:
            return {"error": str(exc)}
        _audit("create_invoice_for_order", invoice, f"invoice {invoice.number} for order {order.pk}")
        return {"done": True, "invoice_number": invoice.number, "total": str(invoice.total), "status": invoice.status}

    @mcp.tool()
    def mark_invoice_as_paid(
        invoice_number: Annotated[str, "Invoice number, e.g. 2026-0287"],
        confirm: Annotated[bool, "False = preview only, True = mark paid and activate the account"] = False,
    ) -> dict:
        """Mark an open invoice as paid; this activates or extends the customer's account."""
        if not writes_enabled():
            return _refused()
        matches = list(Invoice.objects.filter(number=invoice_number.strip()).select_related("customer"))
        if not matches:
            return {"error": f"Invoice {invoice_number} not found."}
        if len(matches) > 1:
            return {"error": f"Invoice number {invoice_number} is used {len(matches)} times; fix the duplicate in the admin first."}
        invoice = matches[0]
        if invoice.status != "open":
            return {"error": f"Invoice {invoice_number} has status '{invoice.status}'; only open invoices can be marked paid."}
        if not confirm:
            return _preview("mark invoice paid", {
                "invoice_number": invoice.number, "customer": invoice.customer_name_snapshot, "total": str(invoice.total),
            })
        try:
            # notify=False: the console e-mail backend would write to stdout and break the stdio MCP connection.
            invoice, account = mark_invoice_paid(invoice, notify=False)
        except InvoiceError as exc:
            return {"error": str(exc)}
        record_payment(invoice, "manual", "Claude (MCP)")
        _audit("mark_invoice_as_paid", invoice, f"invoice {invoice.number} paid")
        result = {"done": True, "invoice_number": invoice.number, "status": invoice.status}
        if account is not None:
            result["account"] = {"id": account.pk, "end_date": account.end_date.isoformat() if account.end_date else None}
            user = account.customer.user
            if user is not None and not user.has_usable_password():
                result["set_password_link"] = set_password_link(user)
        return result

    @mcp.tool()
    def update_customer(
        email: Annotated[str, "The customer's e-mail address"],
        name: Annotated[str | None, "New full name"] = None,
        company: Annotated[str | None, "New company name"] = None,
        address: Annotated[str | None, "New address"] = None,
        country: Annotated[str | None, "New 2-letter country code, e.g. BE"] = None,
        vat_number: Annotated[str | None, "New VAT number"] = None,
        confirm: Annotated[bool, "False = preview only, True = save"] = False,
    ) -> dict:
        """Change a customer's name, company, address, country or VAT number. Existing invoices are not changed."""
        if not writes_enabled():
            return _refused()
        customer = Customer.objects.filter(email=email.strip().lower()).first()
        if customer is None:
            return {"error": "No customer with that e-mail address."}
        new = {"name": name, "company": company, "address": address, "country": country, "vat_number": vat_number}
        changes = {k: v.strip() for k, v in new.items() if v is not None and v.strip() != getattr(customer, k)}
        if "country" in changes:
            changes["country"] = changes["country"].upper()
            if len(changes["country"]) != 2 or not changes["country"].isalpha():
                return {"error": "Country must be a 2-letter code such as BE, NL or US."}
        if not changes:
            return {"error": "Nothing to change: give at least one new value that differs from the current one."}
        if not confirm:
            return _preview("update customer", {
                "customer_id": customer.pk,
                "changes": {k: {"from": getattr(customer, k), "to": v} for k, v in changes.items()},
            })
        for k, v in changes.items():
            setattr(customer, k, v)
        customer.save(update_fields=list(changes))
        _audit("update_customer", customer, "changed: " + ", ".join(sorted(changes)))
        return {"done": True, "customer_id": customer.pk, "changed_fields": sorted(changes)}

    @mcp.tool()
    def change_account(
        account_id: Annotated[int, "The account id"],
        end_date: Annotated[str | None, "New end date YYYY-MM-DD"] = None,
        active: Annotated[bool | None, "True to activate, False to deactivate"] = None,
        confirm: Annotated[bool, "False = preview only, True = save"] = False,
    ) -> dict:
        """Change an account's end date and/or switch it on or off."""
        if not writes_enabled():
            return _refused()
        account = Account.objects.select_related("customer", "product").filter(pk=account_id).first()
        if account is None:
            return {"error": f"Account {account_id} not found."}
        changes = {}
        if end_date is not None:
            try:
                new_end = date.fromisoformat(end_date)
            except ValueError:
                return {"error": "end_date must be YYYY-MM-DD."}
            if new_end != account.end_date:
                changes["end_date"] = new_end
        if active is not None and active != account.active:
            changes["active"] = active
        if not changes:
            return {"error": "Nothing to change."}
        if not confirm:
            return _preview("change account", {
                "account_id": account.pk, "customer": str(account.customer),
                "product": account.product.name if account.product else None,
                "changes": {k: {"from": str(getattr(account, k)), "to": str(v)} for k, v in changes.items()},
            })
        with transaction.atomic():
            for k, v in changes.items():
                setattr(account, k, v)
            account.save(update_fields=list(changes))
            _audit("change_account", account, "changed: " + ", ".join(sorted(changes)))
        return {"done": True, "account_id": account.pk, "active": account.active,
                "end_date": account.end_date.isoformat() if account.end_date else None}
