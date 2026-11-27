"""
Role-based access control.

Every dashboard view declares the capability it needs; the check happens on
the server for every request. Menus are filtered with the same function, so
what a user sees always matches what the backend allows — but hiding a
link is never the security boundary.
"""
from functools import wraps

from django.contrib.auth.views import redirect_to_login
from django.core.exceptions import PermissionDenied

from .models import Role


class Perm:
    VIEW_OVERVIEW = "view_overview"
    VIEW_FINANCIALS = "view_financials"
    MANAGE_USERS = "manage_users"
    VIEW_ROLES = "view_roles"
    MANAGE_SETTINGS = "manage_settings"
    MANAGE_CONTENT = "manage_content"
    VIEW_ENQUIRIES = "view_enquiries"
    MANAGE_ENQUIRIES = "manage_enquiries"
    VIEW_CLIENTS = "view_clients"
    MANAGE_CLIENTS = "manage_clients"
    VIEW_QUOTATIONS = "view_quotations"
    MANAGE_QUOTATIONS = "manage_quotations"
    APPROVE_QUOTATIONS = "approve_quotations"
    VIEW_PROJECTS = "view_projects"
    MANAGE_PROJECTS = "manage_projects"
    VIEW_ASSIGNED_PROJECTS = "view_assigned_projects"
    UPDATE_PROJECT_PROGRESS = "update_project_progress"
    MANAGE_EMPLOYEES = "manage_employees"
    MANAGE_INVOICES = "manage_invoices"
    MANAGE_PAYMENTS = "manage_payments"
    MANAGE_EXPENSES = "manage_expenses"
    APPROVE_EXPENSES = "approve_expenses"
    VIEW_REPORTS = "view_reports"
    MANAGE_CAREERS = "manage_careers"
    VIEW_AUDIT_LOGS = "view_audit_logs"
    MANAGE_SUPPORT = "manage_support"
    DELETE_RECORDS = "delete_records"
    FIELD_WORK = "field_work"
    VIEW_NETWORK = "view_network"
    MANAGE_NETWORK = "manage_network"
    MANAGE_PAYOUTS = "manage_payouts"
    CALL_CENTER = "call_center"
    MANAGE_CALL_CENTER = "manage_call_center"
    CUSTOMER_CARE = "customer_care"
    MANAGE_REFUNDS = "manage_refunds"
    VIEW_ANALYTICS = "view_analytics"
    VIEW_SYSTEM = "view_system"
    MANAGE_ETIMS = "manage_etims"
    VIEW_STOCK = "view_stock"
    MANAGE_STOCK = "manage_stock"
    MANAGE_CONTRACTS = "manage_contracts"
    MANAGE_PRIVACY = "manage_privacy"

    LABELS = {
        VIEW_OVERVIEW: "View company overview",
        VIEW_FINANCIALS: "View financial summaries",
        MANAGE_USERS: "Manage users",
        VIEW_ROLES: "View roles & permissions",
        MANAGE_SETTINGS: "Manage company settings",
        MANAGE_CONTENT: "Manage website content",
        VIEW_ENQUIRIES: "View enquiries",
        MANAGE_ENQUIRIES: "Manage enquiries & leads",
        VIEW_CLIENTS: "View clients",
        MANAGE_CLIENTS: "Manage clients",
        VIEW_QUOTATIONS: "View quotations",
        MANAGE_QUOTATIONS: "Prepare quotations",
        APPROVE_QUOTATIONS: "Approve quotations",
        VIEW_PROJECTS: "View all projects",
        MANAGE_PROJECTS: "Manage projects & assignments",
        VIEW_ASSIGNED_PROJECTS: "View assigned projects",
        UPDATE_PROJECT_PROGRESS: "Update progress, photos & work reports",
        MANAGE_EMPLOYEES: "Manage employee records",
        MANAGE_INVOICES: "Manage invoices",
        MANAGE_PAYMENTS: "Record payments",
        MANAGE_EXPENSES: "Record expenses",
        APPROVE_EXPENSES: "Approve expenses",
        VIEW_REPORTS: "View reports",
        MANAGE_CAREERS: "Manage recruitment",
        VIEW_AUDIT_LOGS: "View audit logs",
        MANAGE_SUPPORT: "Handle client support requests",
        DELETE_RECORDS: "Permanently delete records",
        FIELD_WORK: "Use the technician field page (status, log jobs)",
        VIEW_NETWORK: "View technician network, jobs and integrity report",
        MANAGE_NETWORK: "Approve technicians and field jobs, manage coverage",
        MANAGE_PAYOUTS: "Pay technicians",
        CALL_CENTER: "Handle call-back requests (call desk)",
        MANAGE_CALL_CENTER: "Assign call-backs and see call desk reports",
        CUSTOMER_CARE: "Handle warranty claims and maintenance plans",
        MANAGE_REFUNDS: "Request and approve refunds, reconcile payments",
        VIEW_ANALYTICS: "View business analytics and technician performance",
        VIEW_SYSTEM: "View system status, backups and security alerts",
        MANAGE_ETIMS: "Set up KRA eTIMS and resend tax invoices",
        VIEW_STOCK: "View stock levels, suppliers and purchase orders",
        MANAGE_STOCK: "Manage materials, purchase orders, stock counts and transfers",
        MANAGE_CONTRACTS: "Manage commercial maintenance contracts",
        MANAGE_PRIVACY: "Handle data protection requests (see, correct, delete data)",
    }


ALL_PERMS = frozenset(Perm.LABELS)

_TECHNICIAN = {Perm.VIEW_OVERVIEW, Perm.VIEW_ASSIGNED_PROJECTS, Perm.UPDATE_PROJECT_PROGRESS, Perm.FIELD_WORK}

ROLE_PERMISSIONS = {
    Role.SUPER_ADMIN: set(ALL_PERMS),
    Role.MANAGING_DIRECTOR: {
        Perm.VIEW_OVERVIEW, Perm.VIEW_FINANCIALS, Perm.VIEW_ENQUIRIES, Perm.VIEW_CLIENTS,
        Perm.VIEW_QUOTATIONS, Perm.APPROVE_QUOTATIONS, Perm.VIEW_PROJECTS, Perm.VIEW_REPORTS,
        Perm.APPROVE_EXPENSES, Perm.MANAGE_ENQUIRIES,  # "selected operational activities"
        Perm.MANAGE_SUPPORT, Perm.VIEW_NETWORK, Perm.MANAGE_NETWORK, Perm.CALL_CENTER, Perm.MANAGE_CALL_CENTER,
        Perm.CUSTOMER_CARE, Perm.MANAGE_REFUNDS, Perm.VIEW_ANALYTICS, Perm.VIEW_SYSTEM, Perm.MANAGE_ETIMS,
        Perm.VIEW_STOCK, Perm.MANAGE_STOCK, Perm.MANAGE_CONTRACTS, Perm.MANAGE_PRIVACY,
    },
    Role.OPERATIONS_MANAGER: {
        Perm.VIEW_OVERVIEW, Perm.VIEW_ENQUIRIES, Perm.MANAGE_ENQUIRIES, Perm.VIEW_CLIENTS,
        Perm.VIEW_QUOTATIONS, Perm.VIEW_PROJECTS, Perm.MANAGE_PROJECTS, Perm.VIEW_ASSIGNED_PROJECTS,
        Perm.UPDATE_PROJECT_PROGRESS, Perm.MANAGE_SUPPORT, Perm.APPROVE_EXPENSES,
        Perm.VIEW_NETWORK, Perm.MANAGE_NETWORK, Perm.CALL_CENTER, Perm.MANAGE_CALL_CENTER, Perm.CUSTOMER_CARE,
        Perm.VIEW_ANALYTICS, Perm.VIEW_STOCK, Perm.MANAGE_STOCK, Perm.MANAGE_CONTRACTS,
    },
    Role.ELECTRICAL: set(_TECHNICIAN),
    Role.PLUMBING: set(_TECHNICIAN),
    Role.SALES: {
        Perm.VIEW_OVERVIEW, Perm.VIEW_ENQUIRIES, Perm.MANAGE_ENQUIRIES, Perm.VIEW_CLIENTS,
        Perm.MANAGE_CLIENTS, Perm.VIEW_QUOTATIONS, Perm.MANAGE_QUOTATIONS, Perm.MANAGE_SUPPORT,
        Perm.VIEW_PROJECTS, Perm.CALL_CENTER, Perm.CUSTOMER_CARE,
    },
    Role.FINANCE: {
        Perm.VIEW_OVERVIEW, Perm.VIEW_FINANCIALS, Perm.VIEW_CLIENTS, Perm.VIEW_QUOTATIONS,
        Perm.MANAGE_INVOICES, Perm.MANAGE_PAYMENTS, Perm.MANAGE_EXPENSES, Perm.VIEW_REPORTS,
        Perm.APPROVE_EXPENSES, Perm.VIEW_PROJECTS, Perm.VIEW_NETWORK, Perm.MANAGE_PAYOUTS, Perm.MANAGE_REFUNDS,
        Perm.VIEW_ANALYTICS, Perm.MANAGE_ETIMS, Perm.VIEW_STOCK,
    },
    Role.HR: {Perm.VIEW_OVERVIEW, Perm.MANAGE_EMPLOYEES, Perm.MANAGE_CAREERS},
}


def get_permissions(user):
    """Return the set of capabilities for a user (cached on the instance per request)."""
    if not user or not user.is_authenticated or not user.is_active:
        return frozenset()
    cached = getattr(user, "_kp_perms", None)
    if cached is not None:
        return cached
    if user.is_superuser:
        perms = frozenset(ALL_PERMS)
    elif user.user_type != user.UserType.STAFF or not user.role_id:
        perms = frozenset()
    else:
        perms = frozenset(ROLE_PERMISSIONS.get(user.role.code, set()))
    user._kp_perms = perms
    return perms


def has_perm(user, *perms, require_all=False):
    granted = get_permissions(user)
    check = all if require_all else any
    return check(p in granted for p in perms)


def is_dashboard_user(user):
    return bool(get_permissions(user))


def dashboard_required(*perms, require_all=False):
    """
    View decorator: user must be an authenticated staff member with a role and,
    if perms are given, hold at least one (or all) of them. Anonymous users are
    sent to the dashboard login; authenticated users without access get 403.
    """

    def decorator(view):
        @wraps(view)
        def wrapper(request, *args, **kwargs):
            user = request.user
            if not user.is_authenticated:
                return redirect_to_login(request.get_full_path(), "dashboard:login")
            if not is_dashboard_user(user):
                raise PermissionDenied("You do not have access to the dashboard.")
            if perms and not has_perm(user, *perms, require_all=require_all):
                raise PermissionDenied("You do not have permission to perform this action.")
            return view(request, *args, **kwargs)

        wrapper.required_perms = perms
        return wrapper

    return decorator
