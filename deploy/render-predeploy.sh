#!/usr/bin/env bash
# Render pre-deploy step: runs before each new version goes live, with the database and the disk attached.
set -o errexit
mkdir -p "${MEDIA_ROOT:-media}" "${PRIVATE_MEDIA_ROOT:-private_media}" "${BACKUP_DIR:-backups}"
python manage.py migrate --noinput
python manage.py load_initial_content          # adds missing standard content only; never overwrites your edits
if [ -n "${OWNER_USERNAME:-}" ] && [ -n "${OWNER_EMAIL:-}" ]; then
  python manage.py create_owner --username "$OWNER_USERNAME" --email "$OWNER_EMAIL" \
    --password-env OWNER_PASSWORD --if-missing
fi
if [ -n "${DEMO_CLIENT_EMAIL:-}" ]; then
  python manage.py create_demo_client --email "$DEMO_CLIENT_EMAIL" --password-env DEMO_CLIENT_PASSWORD
fi
python manage.py check --deploy --fail-level ERROR
