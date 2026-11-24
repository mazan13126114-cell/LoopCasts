# LoopCasts Admin - Project Log

(Written in simple English for my teacher.)

## 30-second pitch

LoopCasts is a small Belgian company that sells video courses: a monthly plan, a yearly plan, a team licence and single courses.
Today the owners run everything by hand in Excel files, e-mails and a bank app, so invoices get numbered twice, payments are
matched by eye, and accounts stay active after they expire. This app (Django, plain HTML pages) brings customers, orders,
invoices, bank payments, accounts, courses and the newsletter list into one database, cleans the old data, and checks the business
rules (VAT, invoice numbers, payment references) automatically.

## Architecture in one picture

```mermaid
flowchart LR
    RAW[data/raw files<br/>Excel, CSV, SQL, eml] -->|import commands| DB[(Database)]
    DB --> ADMIN[Django admin]
    DB --> PUBLIC[Public order form]
    BANK[Bank CSV upload] --> DB
    DB --> DASH[Staff dashboard]
    DB -.later.-> MCP[MCP server]
```

## Glossary

- **Django**: a Python framework for building web apps.
- **Model**: a Python class that describes one database table (e.g. Customer).
- **Migration**: a file that tells the database how to create or change tables for the models.
- **Admin**: Django's built-in back office where staff can view and edit data.
- **Management command**: a script run with `python manage.py <name>`.
- **Idempotent**: running it twice gives the same result as running it once (no duplicates).
- **VAT reverse charge**: for an EU company with a VAT number, we charge 0% and the customer reports the VAT in their own country.
- **Structured reference**: the Belgian payment message `+++000/0000/00097+++` whose last two digits are a check number.
- **ORM**: the layer that lets us read and write the database using Python objects instead of SQL.
- **Template**: an HTML file with placeholders that Django fills in.
- **.gitignore**: a file listing things git must never commit (e.g. private data).

## Step log

### Step 0 - Project skeleton
- **Date / commit**: 2026-11-24 / a2dda06
- **What I did and why**: Created the Django project and eight apps (core, customers, orders, billing, accounts, courses, marketing,
  imports), settings read from environment variables, `.gitignore`, README and this log. Why: every later step (models, imports, pages)
  needs a clean base, and the company's customer data must never end up in git.
- **Files**: `config/` (settings, urls), `apps/*` (one folder per area), `.gitignore` (blocks `data/raw/`, databases, `.env`),
  `requirements.txt`, `README.md`, `PROJECT_LOG.md`, `pytest.ini`, `.env.example`, `apps/core/tests.py`.
  The teacher's files moved: `dropbox/` -> `data/raw/` (private, ignored), handbook and story -> `docs/`.
- **How it works**: settings come from environment variables (a local `.env` file), SQLite is used locally and Postgres when
  `DATABASE_URL` is set. Timezone is Europe/Brussels.
- **Decisions and alternatives**: apps live inside an `apps/` package to keep the root tidy. A separate settings file per environment
  was possible, but one settings file driven by environment variables is simpler.
- **Problems met**: the first commit (made by me, before the AI assistant started) already contained the raw company files, including
  the passwords file, and was pushed. It was not rewritten (history stays as it is). From this step on the files are removed from
  git tracking and ignored, but they remain in the old commit history. The passwords in that file should be considered exposed.
- **How to say this to the teacher**: "I set up a Django project with one app per business area. Settings come from environment
  variables so no secrets are in the code. I moved the raw company data to a git-ignored folder, but I had committed it once by
  mistake, so I treat the old passwords as exposed."
- **Likely teacher questions**: (1) Why separate apps? Each area has its own models and pages, so the code stays organised.
  (2) Why environment variables? Secrets stay out of git and the same code runs locally and in production.
  (3) Why was private data in git? It was my mistake in the first commit; I explain the fix and the limit (history is not rewritten).
- **Demo**: `python manage.py check`, `pytest`, `python manage.py runserver`, open http://127.0.0.1:8000/admin/.

### Step 1 - Data model
- **Date / commit**: 2026-11-24 / 318da5d
- **What I did and why**: Created the 11 database models (Customer, Product, Order, Invoice, Payment, Account, Course, Video,
  NewsletterContact, ImportIssue, plus a small InvoiceCounter helper) and registered them in the admin with search, filters and date
  hierarchy. The four products are seeded by a migration (15, 149, 599, 39 euro excl. VAT; team = 5 seats). Why: the company keeps this
  information in separate Excel files, the website database and e-mails; one database lets us link them.
- **Files**: `apps/*/models.py` (the tables), `apps/*/admin.py` (admin screens), `apps/*/migrations/` (table creation, product seed),
  `apps/orders/tests.py` (seed, lowercase email, unique reference).
- **How it works**: each model is one table. Money uses Decimal fields (never float). Emails are lowercased on save. Orders get an optional
  `legacy_reference` that is unique when filled, so a re-run of an import cannot create the same order twice.
- **Decisions and alternatives**: (1) `Product` and `Order` live in the `orders` app. (2) The brief says invoice number is unique, but the
  old register has duplicate numbers (2026-0029 and 2026-0071), and the dashboard must show duplicates. So the database does not force
  uniqueness on `Invoice.number`; new numbers come from a locked counter (Step 2) and cannot duplicate, and old duplicates are reported
  as import issues. (3) I added a nullable `Invoice.customer` link and an `InvoiceCounter` table (one row per year) beyond the brief.
- **Problems met**: none.
- **How to say this to the teacher**: "I turned the Excel sheets into database tables with proper types and constraints. Money is
  Decimal so there are no rounding surprises. I kept invoice numbers non-unique in the database only so that the old duplicate
  numbers can be imported and reported instead of lost."
- **Likely teacher questions**: (1) Why Decimal? Floats cannot store 0.1 exactly, which is wrong for money. (2) Why a seed migration?
  The prices are part of the database setup, so every fresh install has them. (3) Why does an order have `legacy_reference`? To make imports idempotent.
- **Demo**: `python manage.py migrate`, `python manage.py createsuperuser`, `runserver`, open /admin/ and look at Products.
### Step 2 - Business rules (VAT, payment reference, invoice numbers)
- **Date / commit**: 2026-11-24 / (hash added in the next step's commit)
- **What I did and why**: Wrote three small modules with unit tests: `vat.py` (which VAT applies), `reference.py` (Belgian payment
  reference with check digits) and `numbering.py` (next invoice number, gap/duplicate finder). Why: the old Excel files have duplicate
  and missing invoice numbers and some wrong VAT; these rules are the single source of truth for the app and for checking old data.
- **Files**: `apps/billing/vat.py`, `apps/billing/reference.py`, `apps/billing/numbering.py`, `apps/billing/tests.py` (VAT examples, rounding,
  reference check digits, consecutive numbers, two simultaneous requests).
- **How it works**: Belgium pays 21%; an EU company with a VAT number outside Belgium pays 0% (reverse charge); EU private people pay 21%;
  outside the EU 0%. VAT is rounded half up using Decimal (149.00 -> 31.29 -> total 180.29). The payment reference is 10 digits plus
  (those digits mod 97, or 97 if 0), e.g. +++000/0000/00097+++; for an invoice it is built from year and sequence (2026-0029 -> 20260029).
  The next invoice number is taken inside a database transaction: the counter row for the year is locked (an UPDATE plus
  `select_for_update`), so two people clicking at the same moment get different numbers.
- **Decisions and alternatives**: Reading "the last invoice" in Python and adding 1 was rejected because two requests can read the same
  value. A Belgian company is charged 21% even with a VAT number (domestic sale). The counter starts after the highest number already stored.
- **Problems met**: SQLite has no row locks, so the concurrency test uses a retry on "database is locked"; on Postgres the row lock does the job.
- **How to say this to the teacher**: "The VAT, reference and invoice-number rules live in small tested modules. The invoice number comes
  from a locked counter inside a transaction, so duplicates cannot happen even with simultaneous requests. All money is Decimal and
  rounded half up."
- **Likely teacher questions**: (1) Why mod 97? It is the Belgian check number, it catches typing mistakes. (2) What is reverse charge? The EU
  business customer reports the VAT in their own country. (3) How do you prove no duplicates? A test starts two threads at once.
- **Demo**: `pytest apps/billing -v`; in `python manage.py shell` run `from apps.billing.vat import calculate_vat; from decimal import Decimal; calculate_vat(Decimal("149.00"), "BE")`.
## Data cleaning findings

(Counts only. Filled in from Step 3.)

## AI use

An AI coding assistant (Claude Code) helps write code and documentation in this project. I give the requirements, review the code,
run the tests and decide what to keep. The assistant is told never to read the passwords file and never to print personal data.

**What I understood and changed myself** (to fill in by me):
- 

## Known limits and next steps

- The first commit contains raw data in git history (see Step 0).
- Next: Step 3a, import orders.


