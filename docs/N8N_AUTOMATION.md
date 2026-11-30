# LoopCasts n8n Automation Setup

## Context
This is a Django school project called LoopCasts — a subscription video course platform.
You are helping set up n8n automation workflows that connect to this Django app.

## n8n access
- URL: http://localhost:5678
- Already installed and running locally on Windows
- Already has a Gmail credential connected

## Django app
- Running at: http://127.0.0.1:8000
- Project folder: C:\Users\mazan\Desktop\LoopCasts
- Language: Python / Django 5.2

## What needs to be automated

### Flow 1 — Invoice email (after order placed)
Trigger: Django sends a POST to n8n webhook after auto-creating an invoice.

Webhook receives this JSON:
```json
{
  "customer_email": "customer@example.com",
  "invoice_number": "2026-0287",
  "total": "180.29",
  "payment_reference": "+++002/0260/00196+++",
  "payment_url": "http://127.0.0.1:8000/order/pay/SIGNED_TOKEN/",
  "pdf_url": "http://127.0.0.1:8000/media/invoices/2026-0287.pdf"
}
```

n8n should:
1. Receive the webhook
2. Send a Gmail email to `customer_email` with:
   - Subject: `Your LoopCasts Invoice {{ invoice_number }}`
   - Body: invoice details + payment_url + bank details (IBAN: BE00 1234 5678 9012, BIC: KREDBEBB, Bank: KBC)
   - Attachment: fetch the PDF from `pdf_url` and attach it

Webhook path: `loopcasts-invoice`
Webhook URL (test): http://localhost:5678/webhook-test/loopcasts-invoice
Webhook URL (production): http://localhost:5678/webhook/loopcasts-invoice

---

### Flow 2 — Welcome email (after payment confirmed)
Trigger: Django sends a POST to n8n webhook after customer clicks "I have paid" and account is activated.

Webhook receives this JSON:
```json
{
  "customer_email": "customer@example.com",
  "invoice_number": "2026-0287",
  "product_name": "Yearly subscription",
  "set_password_url": "http://127.0.0.1:8000/accounts/set-password/ABC/TOKEN/",
  "receipt_url": "http://127.0.0.1:8000/media/receipts/2026-0287.pdf"
}
```

n8n should:
1. Receive the webhook
2. Send a Gmail email to `customer_email` with:
   - Subject: `Welcome to LoopCasts — set your password`
   - Body: welcome message + set_password_url + receipt attachment
3. Send a second Gmail email to staff (STAFF_EMAIL (your own Gmail address)) with:
   - Subject: `Payment received: {{ invoice_number }}`
   - Body: "Payment confirmed for invoice {{ invoice_number }} ({{ product_name }})"

Webhook path: `loopcasts-payment`
Webhook URL (test): http://localhost:5678/webhook-test/loopcasts-payment
Webhook URL (production): http://localhost:5678/webhook/loopcasts-payment

---

## Workflow 1 — step by step build instructions

1. Open http://localhost:5678
2. Create new workflow named `LoopCasts - Invoice Email`
3. Add node: **Webhook**
   - Method: POST
   - Path: `loopcasts-invoice`
   - Response mode: Immediately
4. Add node: **HTTP Request** (to fetch the PDF)
   - Method: GET
   - URL: `{{ $json.body.pdf_url }}`
   - Response format: File
5. Add node: **Gmail** → Send Message
   - Credential: use the existing Gmail credential
   - To: `{{ $('Webhook').item.json.body.customer_email }}`
   - Subject: `Your LoopCasts Invoice {{ $('Webhook').item.json.body.invoice_number }}`
   - Message type: Text
   - Body:
     ```
     Dear customer,

     Thank you for your order at LoopCasts.

     Invoice number: {{ $('Webhook').item.json.body.invoice_number }}
     Amount due: € {{ $('Webhook').item.json.body.total }}
     Payment reference: {{ $('Webhook').item.json.body.payment_reference }}

     To confirm your payment and activate your account, click the link below:
     {{ $('Webhook').item.json.body.payment_url }}

     Bank transfer details:
     Bank: KBC
     Account name: LoopCasts
     IBAN: BE00 1234 5678 9012
     BIC: KREDBEBB
     Reference: {{ $('Webhook').item.json.body.payment_reference }}

     This link works once and activates your account automatically.

     LoopCasts
     ```
   - Attachments: `data` from the HTTP Request node (the PDF binary)
6. Save and activate the workflow

---

## Workflow 2 — step by step build instructions

1. Create new workflow named `LoopCasts - Payment Confirmed`
2. Add node: **Webhook**
   - Method: POST
   - Path: `loopcasts-payment`
   - Response mode: Immediately
3. Add node: **HTTP Request** (fetch receipt PDF)
   - Method: GET
   - URL: `{{ $json.body.receipt_url }}`
   - Response format: File
4. Add node: **Gmail** → Send Message (welcome email to customer)
   - To: `{{ $('Webhook').item.json.body.customer_email }}`
   - Subject: `Welcome to LoopCasts — set your password`
   - Body:
     ```
     Welcome to LoopCasts!

     Your payment has been confirmed and your account is now active.

     Product: {{ $('Webhook').item.json.body.product_name }}
     Invoice: {{ $('Webhook').item.json.body.invoice_number }}

     Set your password here (this link works once):
     {{ $('Webhook').item.json.body.set_password_url }}

     Your payment receipt is attached.

     LoopCasts
     ```
   - Attachments: receipt PDF from HTTP Request node
5. Add node: **Gmail** → Send Message (staff notification)
   - To: STAFF_EMAIL (your own Gmail address)
   - Subject: `Payment received: {{ $('Webhook').item.json.body.invoice_number }}`
   - Body:
     ```
     Payment confirmed.

     Invoice: {{ $('Webhook').item.json.body.invoice_number }}
     Product: {{ $('Webhook').item.json.body.product_name }}
     Customer: {{ $('Webhook').item.json.body.customer_email }}
     ```
6. Save and activate the workflow

---

## Notes for the AI assistant doing this work

- The Gmail credential is already set up — reuse it, do not create a new one
- Use test webhook URLs while building, switch to production URLs when activating
- Both workflows must be **activated** (toggle in top right) before Django can trigger them
- The Django app sends the webhooks from `apps/billing/services.py`
- Do not change any Django code — only set up the n8n side
- After both workflows are built, tell the user the two production webhook URLs so they can be added to the Django .env file
