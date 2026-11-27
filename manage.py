#!/usr/bin/env python
"""Django's command-line utility for administrative tasks."""
import os
import sys
from pathlib import Path


def _settings_from_env_file():
    """Use DJANGO_SETTINGS_MODULE from .env when it is set there.

    On the live server .env says config.settings.production, so commands such as
    `manage.py migrate` or the daily_tasks cron job never fall back to the development
    settings (DEBUG on) just because the variable was not exported in the shell.
    """
    env_file = Path(__file__).resolve().parent / ".env"
    try:
        for line in env_file.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line.startswith("DJANGO_SETTINGS_MODULE="):
                value = line.split("=", 1)[1].strip().strip("'\"")
                return value or None
    except OSError:
        pass
    return None


def main():
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", _settings_from_env_file() or "config.settings.development")
    try:
        from django.core.management import execute_from_command_line
    except ImportError as exc:
        raise ImportError(
            "Couldn't import Django. Is it installed and is your virtualenv active?"
        ) from exc
    execute_from_command_line(sys.argv)


if __name__ == "__main__":
    main()
