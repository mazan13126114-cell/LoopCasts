# LoopCasts Admin

A small Django web app (plain HTML templates, one CSS file) that replaces the manual Excel / e-mail / bank-app admin of
LoopCasts, a Belgian company that sells video courses (monthly, yearly, team licence, single course). University project.

What it does: imports and cleans the old files into one database, applies the VAT / invoice-number / payment-reference rules,
takes orders on a public form, creates invoices (PDF), matches bank payments to invoices, activates and expires accounts, and shows
a staff dashboard of everything that needs attention. Read `PROJECT_LOG.md` for the story, the decisions and how to demo each step.

## 1. Setup on Windows (PowerShell)

```powershell
git clone https://github.com/<your-account>/LoopCasts.git
cd LoopCasts
python -m venv .venv
.\.venv\Scripts\Activate.ps1          # if scripts are blocked: Set-ExecutionPolicy -Scope Process RemoteSigned
pip install -r requirements.txt
copy .env.example .env                 # then open .env and set a long random SECRET_KEY
python manage.py migrate               # also creates the 4 products (15 / 149 / 599 / 39 EUR)
python manage.py createsuperuser
python manage.py runserver
```

Open http://127.0.0.1:8000/ (order form), http://127.0.0.1:8000/admin/ (admin), http://127.0.0.1:8000/dashboard/ (staff dashboard).
No system libraries are needed (PDFs use ReportLab, not WeasyPrint). `gunicorn` only runs on Linux (Render); locally use `runserver`.

Run the checks: `python manage.py check` and `pytest`.

## 2. Put the raw data in `data/raw/`

The company's files are private. Copy the Dropbox export into `data/raw/` with this layout (the folder is git-ignored, never commit or deploy it):

```
data/raw/
  ADMIN/orders 2025.xlsx
  ADMIN (new)/orders 2026.xlsx, Facturen 2026.xlsx, bank/KBC export 2026-01-01 to 2026-06-30.csv
  ADMIN (new)/orders 2026 (Lotte's conflicted copy 2026-03-12).xlsx      (compared, never imported)
  Courses/course catalogue.xlsx, vimeo export 2026-06-30.csv
  Website/users table export 2026-06-30.sql
  Marketing/newsletter list MASTER.xlsx
  Mail exports/yasmine-inbox (unsubscribe replies)/*.eml
```

`ADMIN/paswoorden.xlsx` (a passwords file) is never opened or imported by this project.

## 3. Import and clean

```powershell
python manage.py import_all --dry-run     # does everything, then rolls back: safe to try
python manage.py import_all               # idempotent: run it twice, nothing is duplicated
python manage.py cleaning_report          # writes data/reports/cleaning_report.md (counts only)
```

Single imports: `import_courses`, `import_orders`, `import_invoices`, `import_bank`, `import_users`, `import_newsletter` (all accept `--dry-run`).
Everything that cannot be cleaned automatically is stored in the `ImportIssue` table (admin: Imports > Import issues). Raw files are only read.

**New data problem? No code change needed in most cases:**

- Unknown spelling (country, product, level, invoice colour): menu **Fix import issues** (staff). Choose the meaning, "Save rule", then "Re-run affected imports".
  All rules are also in the admin under *Imports > Mapping rules* (seeded from `apps/imports/fixtures/mapping_rules_seed.json`).
- Discount codes (BLACKFRIDAY, SUMMER26, ...) live in the admin under *Orders > Discounts* (percentage, dates, products, spellings used in remarks). `BLACKFRIDAY` 30% is an assumption to confirm;
  `SUMMER26` is inactive with 0% until the real percentage is filled in.
- Renamed or moved columns: the importers find columns by header name. Accepted spellings are in `apps/imports/columns.py`; a missing required column stops the import and names the column.
- See "How to handle a new data problem" in `PROJECT_LOG.md`.
Old passwords are never imported: imported members get an unusable password and must use a set-password link.

## 4. Daily work

| What | Where |
|---|---|
| Orders: select, then action "Create invoice" / "Mark as paid" | `/admin/orders/order/` |
| Upload the KBC bank CSV, review matches, confirm | `/bank/upload/` |
| Dashboard (add `?as_of=2026-06-30` for the 2026 data) | `/dashboard/` |
| Fix import issues (turn unknown spellings into rules, re-run imports) | `/imports/fix/` |
| Switch off expired accounts | `python manage.py expire_accounts --dry-run`, then without `--dry-run` |
| List of renewals due in 30 days (`data/reports/renewal_list.csv`) | `python manage.py renewal_list` |
| Customer area (status, invoices) | `/accounts/` |

E-mails are printed in the console (console e-mail backend), including the one-time set-password link.

## 5. Fake data for demos

```powershell
python manage.py demo_data              # only into an empty database
python manage.py demo_data --reset      # DELETES the app data first, then loads fake data
python manage.py demo_data --verify     # exits with an error if anything in the database is not fake
```

It creates data with the same volumes and the same problems as the real data (1941 customers, 1007 orders, 1554 invoices, 1450 payments, 1961 accounts,
60 courses, 599 videos, 5964 newsletter contacts), all with `example.com/.org/.net` addresses, and writes `data/demo/kbc_demo_upload.csv` to try the bank upload.

## 6. Deploy the demo on Render (fake data only)

The public site must only contain fake data. The raw data is not in the repository (git-ignored) and `DEMO_MODE=true` blocks the import commands.

1. Push this repository to GitHub (done).
2. In Render choose **New > Blueprint** and select the repository. `render.yaml` creates a free web service and a free Postgres database and sets
   `DEBUG=false`, `DEMO_MODE=true`, a generated `SECRET_KEY` and `DATABASE_URL`.
3. `build.sh` installs, runs `collectstatic` and `migrate`, loads fake data (`demo_data`) and verifies it (`demo_data --verify`).
   The deploy fails if the database contains non-fake data or if `data/raw/` is present on the server.
4. Open the service URL. `/health/` answers `{"status": "ok"}` and `/about/` describes the project.
5. The `demo_data` command creates two demo logins and prints the credentials **once** to the build log.
   - Staff: `staff@example.com` — password from env var `DEMO_STAFF_PASSWORD` (required in production, min 12 characters). If not set locally a random password is generated and printed.
   - Customer: `customer@example.com` — password from `DEMO_CUSTOMER_PASSWORD` (optional; random if absent).
   Set both as Render environment variables before deploying. **Treat the build log as private**: it is visible to any collaborator with Render access.
   In production (`DEBUG=false`) the staff user is not created if `DEMO_STAFF_PASSWORD` is missing — the build fails instead of creating an account with an unknown password.

Environment variables: `SECRET_KEY`, `DEBUG`, `ALLOWED_HOSTS`, `DATABASE_URL`, `CSRF_TRUSTED_ORIGINS` (Render adds its own host automatically via `RENDER_EXTERNAL_HOSTNAME`),
optional `DEMO_MODE`, `DEMO_STAFF_PASSWORD`, `DEMO_CUSTOMER_PASSWORD`, `SITE_URL`, `COMPANY_NAME`, `COMPANY_ADDRESS`, `COMPANY_VAT`, `COMPANY_IBAN`, `EMAIL_BACKEND`.
With `DEBUG=false` cookies are secure and HTTPS is enforced. The app refuses to start in production (`DEBUG=false`) if `data/raw/` exists on the server.

Limits of the free demo: the disk is temporary (generated invoice PDFs disappear on redeploy) and e-mails are printed in the log, not sent.

## 7. MCP server (AI assistant access)

The MCP server exposes the database as read-only tools so an AI assistant (Claude) can answer
questions like "which invoices are overdue?" or "what is the VAT on a 599 EUR order from Germany?"
without you pasting any data.  See `docs/MCP_DEMO.md` for the full guide, demo questions and
connection instructions.

### Local (Claude Desktop, Windows)

```powershell
pip install "mcp[cli]"           # already in requirements.txt
```

Add to `%APPDATA%\Claude\claude_desktop_config.json`:

```json
{
  "mcpServers": {
    "loopcasts": {
      "command": "C:\\path\\to\\LoopCasts\\.venv\\Scripts\\python.exe",
      "args": ["C:\\path\\to\\LoopCasts\\mcp_server\\server.py"],
      "env": { "DJANGO_SETTINGS_MODULE": "config.settings" }
    }
  }
}
```

Restart Claude Desktop.  A hammer icon (🔨) appears when the server is connected.

### Remote (Render / HTTP)

```bash
uvicorn mcp_server.asgi:app --host 0.0.0.0 --port 8001
```

Set `MCP_API_KEY` and `MCP_PUBLIC_HOST` as environment variables.  The server refuses to start
in production (`DEBUG=false`) without `MCP_API_KEY`.

## 8. Security notes

- Never commit `.env`, `data/raw/`, `data/reports/`, databases or generated PDFs (all in `.gitignore`).
- The very first commit of this repository (made before this project's code) contains the raw company files, including a passwords file. History was not rewritten.
  Treat those passwords as exposed and change them. See `PROJECT_LOG.md`, Step 0.
- `MCP_API_KEY` protects the HTTP MCP endpoint.  Treat it as a password; never commit it.
