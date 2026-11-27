"""
Call-center working hours and the call-back time promised to customers.

Hours are set in Website settings (Call center) and apply in Kenya time
(Africa/Nairobi). Nigerian customers are shown the same moment in Lagos time.
"""
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from django.utils import timezone

OFFICE_TZ = ZoneInfo("Africa/Nairobi")
COUNTRY_TZ = {"KE": ZoneInfo("Africa/Nairobi"), "NG": ZoneInfo("Africa/Lagos")}
DAYS = {"mon_fri": {0, 1, 2, 3, 4}, "mon_sat": {0, 1, 2, 3, 4, 5}, "every_day": {0, 1, 2, 3, 4, 5, 6}}
URGENT_MINUTES = 15
HIGH_MINUTES = 30
WINDOWS = {"morning": (time(8, 0), time(12, 0)), "afternoon": (time(12, 0), time(17, 0))}


def settings_tuple():
    from apps.core.models import WebsiteSetting
    s = WebsiteSetting.load()
    return (s.callback_open_time or time(8, 0), s.callback_close_time or time(17, 0),
            DAYS.get(s.callback_days, DAYS["mon_sat"]), max(5, s.callback_target_minutes or 60))


def is_open(at=None):
    opens, closes, days, _ = settings_tuple()
    local = (at or timezone.now()).astimezone(OFFICE_TZ)
    return local.weekday() in days and opens <= local.time() < closes


def next_opening(at=None):
    """The next moment the call center is open, at or after `at`."""
    opens, closes, days, _ = settings_tuple()
    local = (at or timezone.now()).astimezone(OFFICE_TZ)
    for i in range(8):
        day = (local + timedelta(days=i)).date()
        if day.weekday() not in days:
            continue
        start = datetime.combine(day, opens, OFFICE_TZ)
        end = datetime.combine(day, closes, OFFICE_TZ)
        if local < start:
            return start
        if start <= local < end:
            return local
    return local + timedelta(hours=12)


def add_working_minutes(start, minutes):
    """Move forward `minutes` of open time (so a request at 4.50pm is due the next morning)."""
    opens, closes, days, _ = settings_tuple()
    t = next_opening(start)
    remaining = timedelta(minutes=minutes)
    for _ in range(14):
        end = datetime.combine(t.date(), closes, OFFICE_TZ)
        if t + remaining <= end:
            return t + remaining
        remaining -= end - t
        t = next_opening(end + timedelta(seconds=1))
    return t


def due_time(priority="normal", preferred="asap", now=None, country="KE"):
    """When to call by. Morning/afternoon mean the customer's own local time."""
    now = now or timezone.now()
    target = settings_tuple()[3]
    if preferred in WINDOWS:
        tz = COUNTRY_TZ.get(country, OFFICE_TZ)
        local = now.astimezone(tz)
        for i in range(8):
            day = (local + timedelta(days=i)).date()
            start = datetime.combine(day, WINDOWS[preferred][0], tz)
            window_end = datetime.combine(day, WINDOWS[preferred][1], tz)
            if window_end <= local:
                continue
            begin = max(start, local)
            opened = next_opening(begin)
            if opened < window_end:
                return min(window_end, opened + timedelta(minutes=target))
        # fall through to ASAP if no window fits within a week
    minutes = {"urgent": URGENT_MINUTES, "high": HIGH_MINUTES}.get(priority, target)
    return add_working_minutes(now, minutes)


def promise(req, lang="en"):
    """Plain sentence telling the customer when to expect the call."""
    tz = COUNTRY_TZ.get(req.country, OFFICE_TZ)
    due = req.due_at.astimezone(tz)
    now = timezone.now().astimezone(tz)
    hm = due.strftime("%H:%M")
    if due.date() == now.date():
        day_en, day_sw = "today", "leo"
    elif due.date() == (now + timedelta(days=1)).date():
        day_en, day_sw = "tomorrow", "kesho"
    else:
        names_en = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
        names_sw = ["Jumatatu", "Jumanne", "Jumatano", "Alhamisi", "Ijumaa", "Jumamosi", "Jumapili"]
        day_en, day_sw = f"on {names_en[due.weekday()]}", names_sw[due.weekday()]
    zone = " (Lagos time)" if req.country == "NG" else ""
    zone_sw = " (saa za Lagos)" if req.country == "NG" else ""
    if lang == "sw":
        return f"Tutakupigia kabla ya {hm} {day_sw}{zone_sw}."
    return f"We'll call you by {hm} {day_en}{zone}."
