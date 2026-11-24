#!/usr/bin/env bash
# Build step on Render: install, collect static files, migrate, and (for the public demo) load FAKE data only.
set -o errexit

pip install -r requirements.txt
python manage.py collectstatic --noinput
python manage.py migrate --noinput

if [ "${DEMO_MODE:-false}" = "true" ]; then
  # Load fake data only into an empty database (the command refuses otherwise), then prove that everything is fake.
  python manage.py demo_data || echo "Demo data already present, not loading again."
  python manage.py demo_data --verify
fi
