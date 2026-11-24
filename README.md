# LoopCasts Admin

A small Django web app that replaces the manual Excel/e-mail admin of LoopCasts, a Belgian company that sells video courses
(monthly, yearly, team licence, single course). University project.

## Setup (Windows PowerShell)

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env        # then edit SECRET_KEY
python manage.py migrate
python manage.py createsuperuser
python manage.py runserver
```

## Private data

Put the company's raw files in `data/raw/` (same folder layout as the Dropbox copy: `ADMIN`, `ADMIN (new)`, `Courses`,
`Marketing`, `Mail exports`, `Website`). This folder is git-ignored and must never be committed or deployed.
Never open or import `ADMIN/paswoorden.xlsx`.

## Tests

```powershell
pytest
python manage.py check
```

More sections (imports, fake data, deployment on Render) are added as the project grows. See `PROJECT_LOG.md`.
