"""
Sidebar definition. Each item names the URL and the capabilities it needs —
the same capabilities its view enforces.
"""
from django.urls import reverse

from apps.accounts.permissions import Perm, has_perm

NAV = [
    {"group": None, "items": [
        {"label": "Overview", "url": "dashboard:overview", "icon": "speedometer2", "perm": (Perm.VIEW_OVERVIEW,)},
        {"label": "Business analytics", "url": "dashboard:analytics", "icon": "graph-up-arrow", "perm": (Perm.VIEW_ANALYTICS,)},
        {"label": "Website visitors", "url": "visitors:dashboard", "icon": "people", "perm": (Perm.VIEW_ANALYTICS,)},
        {"label": "Notifications", "url": "dashboard:notifications", "icon": "bell", "perm": None, "badge": "unread"},
    ]},
    {"group": "Field", "items": [
        {"label": "My field work", "url": "netdash:field", "icon": "phone", "perm": (Perm.FIELD_WORK,)},
    ]},
    {"group": "Sales", "items": [
        {"label": "Call desk", "url": "calls:queue", "icon": "telephone", "perm": (Perm.CALL_CENTER,), "badge": "calls_waiting"},
        {"label": "Enquiries", "url": "dashboard:enquiries", "icon": "inbox", "perm": (Perm.VIEW_ENQUIRIES,), "badge": "new_enquiries"},
        {"label": "Clients", "url": "dashboard:clients", "icon": "people", "perm": (Perm.VIEW_CLIENTS,)},
        {"label": "Quotations", "url": "dashboard:quotations", "icon": "file-earmark-text", "perm": (Perm.VIEW_QUOTATIONS,)},
        {"label": "Support requests", "url": "dashboard:support", "icon": "life-preserver", "perm": (Perm.MANAGE_SUPPORT,)},
    ]},
    {"group": "Operations", "items": [
        {"label": "Projects", "url": "dashboard:projects", "icon": "kanban", "perm": (Perm.VIEW_PROJECTS, Perm.VIEW_ASSIGNED_PROJECTS)},
        {"label": "Employees", "url": "dashboard:employees", "icon": "person-badge", "perm": (Perm.MANAGE_EMPLOYEES, Perm.MANAGE_PROJECTS)},
    ]},
    {"group": "Technician network", "items": [
        {"label": "Customer requests", "url": "netdash:requests", "icon": "broadcast", "perm": (Perm.VIEW_NETWORK, Perm.MANAGE_NETWORK), "badge": "requests_waiting"},
        {"label": "Field jobs", "url": "netdash:jobs", "icon": "tools", "perm": (Perm.VIEW_NETWORK, Perm.MANAGE_NETWORK), "badge": "jobs_waiting"},
        {"label": "Schedule", "url": "netdash:schedule", "icon": "calendar-week", "perm": (Perm.VIEW_NETWORK, Perm.MANAGE_NETWORK)},
        {"label": "Technicians", "url": "netdash:pros", "icon": "person-badge", "perm": (Perm.VIEW_NETWORK, Perm.MANAGE_NETWORK)},
        {"label": "Payouts", "url": "netdash:payouts", "icon": "cash-stack", "perm": (Perm.MANAGE_PAYOUTS, Perm.VIEW_NETWORK)},
        {"label": "Text messages", "url": "netdash:sms", "icon": "chat-square-text", "perm": (Perm.VIEW_FINANCIALS, Perm.MANAGE_NETWORK)},
        {"label": "Performance", "url": "netdash:performance", "icon": "speedometer2", "perm": (Perm.VIEW_ANALYTICS, Perm.MANAGE_NETWORK)},
        {"label": "Coverage", "url": "netdash:coverage", "icon": "geo-alt", "perm": (Perm.VIEW_NETWORK, Perm.MANAGE_NETWORK)},
        {"label": "Integrity", "url": "netdash:integrity", "icon": "shield-exclamation", "perm": (Perm.VIEW_NETWORK, Perm.MANAGE_NETWORK)},
    ]},
    {"group": "Stock", "items": [
        {"label": "Stock", "url": "stock:list", "icon": "box-seam", "perm": (Perm.VIEW_STOCK, Perm.MANAGE_STOCK), "badge": "low_stock"},
        {"label": "Purchase orders", "url": "stock:orders", "icon": "cart", "perm": (Perm.VIEW_STOCK, Perm.MANAGE_STOCK)},
        {"label": "Suppliers", "url": "stock:suppliers", "icon": "truck", "perm": (Perm.VIEW_STOCK, Perm.MANAGE_STOCK)},
    ]},
    {"group": "Customer care", "items": [
        {"label": "Warranty claims", "url": "caredash:claims", "icon": "shield-check", "perm": (Perm.CUSTOMER_CARE,), "badge": "claims_open"},
        {"label": "Maintenance plans", "url": "caredash:plans_admin", "icon": "calendar2-check", "perm": (Perm.CUSTOMER_CARE,)},
        {"label": "Contracts", "url": "contracts:list", "icon": "building", "perm": (Perm.MANAGE_CONTRACTS, Perm.VIEW_REPORTS)},
    ]},
    {"group": "Security", "items": [
        {"label": "Security alerts", "url": "security:alerts", "icon": "shield-exclamation", "perm": (Perm.VIEW_SYSTEM,), "badge": "flags_open"},
        {"label": "Data requests", "url": "privacy_dash:list", "icon": "person-lock", "perm": (Perm.MANAGE_PRIVACY,), "badge": "data_requests"},
        {"label": "System status", "url": "security:status", "icon": "activity", "perm": (Perm.VIEW_SYSTEM,)},
    ]},
    {"group": "Finance", "items": [
        {"label": "Invoices", "url": "dashboard:invoices", "icon": "receipt", "perm": (Perm.MANAGE_INVOICES, Perm.VIEW_FINANCIALS)},
        {"label": "Payments", "url": "dashboard:payments", "icon": "cash-coin", "perm": (Perm.MANAGE_PAYMENTS, Perm.VIEW_FINANCIALS)},
        {"label": "Refunds", "url": "money:refunds", "icon": "arrow-return-left", "perm": (Perm.MANAGE_REFUNDS,), "badge": "refunds_waiting"},
        {"label": "KRA eTIMS", "url": "etims:submissions", "icon": "receipt-cutoff", "perm": (Perm.MANAGE_ETIMS,), "badge": "etims_failed"},
        {"label": "Reconciliation", "url": "money:reconciliation", "icon": "check2-square", "perm": (Perm.MANAGE_REFUNDS, Perm.MANAGE_PAYMENTS)},
        {"label": "Expenses", "url": "dashboard:expenses", "icon": "wallet2", "perm": (Perm.MANAGE_EXPENSES, Perm.APPROVE_EXPENSES, Perm.VIEW_FINANCIALS)},
        {"label": "Reports", "url": "dashboard:reports", "icon": "bar-chart-line", "perm": (Perm.VIEW_REPORTS, Perm.VIEW_ENQUIRIES, Perm.VIEW_CLIENTS, Perm.VIEW_PROJECTS, Perm.MANAGE_EMPLOYEES, Perm.VIEW_ANALYTICS, Perm.CUSTOMER_CARE, Perm.MANAGE_REFUNDS)},
    ]},
    {"group": "Website", "items": [
        {"label": "Website content", "url": "dashboard:content", "icon": "window-stack", "perm": (Perm.MANAGE_CONTENT,)},
        {"label": "Contact messages", "url": "dashboard:content_messages", "icon": "envelope", "perm": (Perm.MANAGE_CONTENT, Perm.MANAGE_ENQUIRIES)},
        {"label": "Careers", "url": "dashboard:careers", "icon": "briefcase", "perm": (Perm.MANAGE_CAREERS,)},
    ]},
    {"group": "Administration", "items": [
        {"label": "Users", "url": "dashboard:users", "icon": "person-gear", "perm": (Perm.MANAGE_USERS,)},
        {"label": "Roles & permissions", "url": "dashboard:roles", "icon": "shield-lock", "perm": (Perm.VIEW_ROLES,)},
        {"label": "Audit logs", "url": "dashboard:audit_logs", "icon": "journal-text", "perm": (Perm.VIEW_AUDIT_LOGS,)},
    ]},
]


def build_nav(user, current_view_name):
    current = current_view_name or ""
    groups = []
    for group in NAV:
        items = []
        for item in group["items"]:
            if item["perm"] and not has_perm(user, *item["perm"]):
                continue
            prefix = item["url"]
            active = current == prefix or current.startswith(prefix + "_") or \
                (prefix.startswith("calls:") and current.startswith("calls:")) or \
                (prefix == "caredash:claims" and current == "caredash:claim") or \
                (prefix == "money:refunds" and current in ("money:refund", "money:refund_new")) or \
                (prefix == "etims:submissions" and current.startswith("etims:")) or \
                (prefix == "contracts:list" and current.startswith("contracts:")) or \
                (prefix == "privacy_dash:list" and current.startswith("privacy_dash:")) or \
                (prefix == "stock:list" and current in ("stock:material", "stock:material_new", "stock:material_edit")) or \
                (prefix == "stock:orders" and current in ("stock:order", "stock:order_new", "stock:order_edit")) or \
                (prefix == "stock:suppliers" and current in ("stock:supplier_new", "stock:supplier_edit")) or \
                (prefix == "caredash:plans_admin" and current in ("caredash:plan_new", "caredash:plan_edit", "caredash:subscription"))
            if prefix == "dashboard:content" and current.startswith("dashboard:content_messages"):
                active = False
            items.append({**item, "href": reverse(prefix), "active": active})
        if items:
            groups.append({"group": group["group"], "items": items})
    return groups
