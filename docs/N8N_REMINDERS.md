# LoopCasts n8n Automation 2 - Daily reminders (overdue invoices and renewals)

## Context
LoopCasts is a Django school project (a fictional video-course company). The Django app runs at
http://127.0.0.1:8000 and n8n runs at http://localhost:5678. Two workflows already exist
("LoopCasts - Invoice Email" and "LoopCasts - Payment Confirmed") and use the existing "Gmail account" credential.

Build ONE new workflow: **LoopCasts - Daily Reminders**. Do not change any Django code and do not touch the two existing workflows.

## The rule behind the design
Django decides who gets a reminder (overdue, max 2 reminders, 14 days apart, daily cap, test mode).
n8n only asks Django for the list, sends the emails and tells Django what it sent.

## Django API the workflow uses
All calls need the header `Authorization: Bearer <API key>`. Ask me for the key and store it ONLY in an
n8n credential of type **Header Auth** named `LoopCasts API` (Name: `Authorization`, Value: `Bearer <key>`).
Never put the key in a node parameter.

### 1. GET http://127.0.0.1:8000/api/n8n/reminders/due/
Returns one JSON object:
```json
{
  "date": "2026-12-01",
  "test_mode": true,
  "invoices": [
    {
      "invoice_id": 41,
      "invoice_number": "2026-0287",
      "issue_date": "15/10/2026",
      "days_overdue": 47,
      "total": "180.29",
      "payment_reference": "+++002/0260/00287+++",
      "payment_url": "http://127.0.0.1:8000/order/pay/TOKEN/",
      "reminder_number": 1,
      "send_to": "test-mailbox@example.com",
      "test_note": "TEST MODE - this would have gone to s***@example.com"
    }
  ],
  "renewals": [
    {
      "account_id": 812,
      "product_name": "Yearly subscription",
      "end_date": "20/12/2026",
      "days_left": 19,
      "notice_number": 1,
      "renew_url": "http://127.0.0.1:8000/order/?product=yearly",
      "send_to": "test-mailbox@example.com",
      "test_note": "TEST MODE - this would have gone to j***@example.com"
    }
  ],
  "counts": { "invoices": 1, "renewals": 1 },
  "needs_personal_follow_up": 3
}
```
- `send_to` is already the right address (in test mode Django puts the test mailbox there). Always send to `send_to`.
- `test_note` is empty in live mode.
- `payment_reference` can be empty for monthly invoices (numbers like M26-01-001); then the invoice number is the reference.
- Either list can be empty.

### 2. POST http://127.0.0.1:8000/api/n8n/reminders/
Records that one email was sent. JSON body:
```json
{ "kind": "invoice", "id": 41 }
```
or
```json
{ "kind": "renewal", "id": 812 }
```
Safe to call twice (Django ignores a duplicate).

## Build it like this

1. **Schedule Trigger** "Every morning"
   - Every day at 08:00
   - Workflow settings: Timezone `Europe/Brussels`, Execution order `v1`

2. **HTTP Request** "Get reminders due"
   - GET `http://127.0.0.1:8000/api/n8n/reminders/due/`
   - Authentication: Generic Credential Type -> Header Auth -> `LoopCasts API`

3. From "Get reminders due", three branches. Place them top to bottom in this order on the canvas
   (with execution order v1, n8n runs branches top to bottom, so the summary runs last).

   **Branch A - overdue invoices (top)**
   a. **Split Out** "Invoices" - field to split out: `invoices`
   b. **Gmail** "Invoice reminder" (Send message, credential "Gmail account")
      - To: `{{ $json.send_to }}`
      - Subject: `{{ $json.reminder_number == 1 ? 'Small reminder' : 'Second reminder' }}: invoice {{ $json.invoice_number }}`
      - Email type: Text
      - Message:
        ```
        {{ $json.test_note }}

        Dear customer,

        A small reminder: we have not yet received the payment for invoice {{ $json.invoice_number }} of {{ $json.issue_date }} (EUR {{ $json.total }}).

        You can pay here: {{ $json.payment_url }}

        Or by bank transfer:
        Bank: KBC
        IBAN: BE00 1234 5678 9012
        BIC: KREDBEBB
        Reference: {{ $json.payment_reference || $json.invoice_number }}

        If you already paid, sorry, please ignore this mail.

        Kind regards,
        LoopCasts
        ```
      - Turn off "Append n8n attribution"
   c. **HTTP Request** "Record invoice reminder"
      - POST `http://127.0.0.1:8000/api/n8n/reminders/`, credential `LoopCasts API`
      - Body JSON: `{ "kind": "invoice", "id": {{ $('Invoices').item.json.invoice_id }} }`

   **Branch B - renewals (middle)**
   a. **Split Out** "Renewals" - field to split out: `renewals`
   b. **Gmail** "Renewal notice" (Send message, credential "Gmail account")
      - To: `{{ $json.send_to }}`
      - Subject: `Your LoopCasts {{ $json.product_name }} ends on {{ $json.end_date }}`
      - Email type: Text
      - Message:
        ```
        {{ $json.test_note }}

        Dear customer,

        Your {{ $json.product_name }} ends on {{ $json.end_date }} (in {{ $json.days_left }} days).

        Would you like to continue? Renew here: {{ $json.renew_url }}

        If you already renewed, please ignore this mail.

        Kind regards,
        LoopCasts
        ```
      - Turn off "Append n8n attribution"
   c. **HTTP Request** "Record renewal notice"
      - POST `http://127.0.0.1:8000/api/n8n/reminders/`, credential `LoopCasts API`
      - Body JSON: `{ "kind": "renewal", "id": {{ $('Renewals').item.json.account_id }} }`

   **Branch C - team summary (bottom)**
   a. **Gmail** "Team summary" (Send message, credential "Gmail account")
      - To: STAFF_EMAIL (my own Gmail address, the account connected in n8n)
      - Subject: `Daily reminders {{ $('Get reminders due').item.json.date }}: {{ $('Get reminders due').item.json.counts.invoices }} invoice, {{ $('Get reminders due').item.json.counts.renewals }} renewal`
      - Message:
        ```
        Invoice reminders sent: {{ $('Get reminders due').item.json.counts.invoices }}
        Renewal notices sent: {{ $('Get reminders due').item.json.counts.renewals }}
        Invoices needing a personal follow-up: {{ $('Get reminders due').item.json.needs_personal_follow_up }} (see http://127.0.0.1:8000/dashboard/)
        Test mode: {{ $('Get reminders due').item.json.test_mode }}
        ```
      - Turn off "Append n8n attribution"

4. Save and publish/activate the workflow.

## Test
- Django must be running at 127.0.0.1:8000.
- Run the workflow once manually. All emails go to the test mailbox (test mode).
- Run it a second time the same day: Django returns empty lists, so no reminders are sent and the summary says 0.
- If something fails, check the workflow's Executions tab.

## When you are done, tell me
- that the workflow is built and active,
- the result of the two test runs.
