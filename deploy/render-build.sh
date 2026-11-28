#!/usr/bin/env bash
# Render build step: install packages and collect static files. Runs without the database.
set -o errexit
pip install --upgrade pip
pip install -r requirements.txt
python manage.py compile_swahili
python manage.py collectstatic --noinput
