#!/usr/bin/env bash
# Render start command for the FREE plan (which has no pre-deploy step): prepare the database, then start the site.
# Every step is safe to repeat on each start.
set -o errexit
./deploy/render-predeploy.sh
exec gunicorn config.wsgi:application --bind 0.0.0.0:"$PORT" --workers "${WEB_CONCURRENCY:-2}" --timeout 60 --access-logfile -
