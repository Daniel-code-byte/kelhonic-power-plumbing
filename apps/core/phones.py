"""Matching phone numbers however they were typed: '0712 345 678', '+254712345678' and '712-345-678' are the same."""


def tail(phone, n=9):
    return "".join(c for c in (phone or "") if c.isdigit())[-n:]


def same(a, b):
    ta, tb = tail(a), tail(b)
    return bool(ta) and len(ta) >= 7 and ta == tb


def filter_phone(qs, field, phone):
    """Rows of qs whose `field` is the same number as `phone`. Narrowed in the database by the last 3 digits,
    then compared digit by digit."""
    t = tail(phone)
    if len(t) < 7:
        return qs.none()
    ids = [pk for pk, value in qs.filter(**{f"{field}__contains": t[-3:]}).values_list("pk", field) if tail(value) == t]
    return qs.filter(pk__in=ids)
