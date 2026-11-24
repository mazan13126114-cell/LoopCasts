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
- **Date / commit**: 2026-11-24 / (hash added after commit)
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

## Data cleaning findings

(Counts only. Filled in from Step 3.)

## AI use

An AI coding assistant (Claude Code) helps write code and documentation in this project. I give the requirements, review the code,
run the tests and decide what to keep. The assistant is told never to read the passwords file and never to print personal data.

**What I understood and changed myself** (to fill in by me):
- 

## Known limits and next steps

- The first commit contains raw data in git history (see Step 0).
- Next: Step 1, the data model.
