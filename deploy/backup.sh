#!/usr/bin/env bash
# Nightly backup of PostgreSQL + uploads. Schedule with cron:
#   15 2 * * * /var/www/kelhonic/app/deploy/backup.sh >> /var/log/kelhonic-backup.log 2>&1
# Runs `manage.py backup_data`, which uses pg_dump, archives media + private_media, writes a .sha256 file,
# keeps the newest 30 sets on this server, then (when OFFSITE_REMOTE is set in .env) encrypts the set with
# BACKUP_ENCRYPTION_KEY and copies it to cloud storage with rclone, checking the upload.
# Results show on Dashboard → System status; failures are emailed to ALERT_EMAILS / the owner.
set -euo pipefail
cd /var/www/kelhonic/app
export BACKUP_DIR=${BACKUP_DIR:-/var/backups/kelhonic}
venv/bin/python manage.py backup_data --keep 30
