"""
Load the company's defined website content: service lines and offerings,
industries, core values, About text, FAQs and legal page drafts.

This is NOT sample data. It contains only content defined by the company
brief (no invented history, clients, certifications or statistics) and is
safe to run in production. It never overwrites content an administrator
has already edited unless --force is given.

    python manage.py load_initial_content
"""
from django.core.management.base import BaseCommand
from django.db import transaction

from apps.core.models import CoreValue, WebsiteSetting
from apps.services.models import Service, ServiceCategory
from apps.website.models import FAQ, Industry, LegalPage

SERVICE_LINES = [
    {
        "line": "electrical", "order": 1, "icon": "lightning-charge",
        "name": "Electrical Installation & Maintenance", "short_title": "Electrical",
        "slug": "electrical-installation-maintenance",
        "tagline": "Safe, compliant wiring and electrical systems for every type of building.",
        "short_description": "Wiring, distribution boards, lighting, earthing, fault diagnosis and preventive maintenance for residential, commercial and industrial premises.",
        "description": (
            "We design and install electrical systems that are safe, neatly executed and built to last. "
            "From new residential wiring to commercial fit-outs and industrial installations, our technicians "
            "work to the applicable wiring regulations and the specifications of your project.\n\n"
            "Beyond new installations, we diagnose faults, rewire ageing properties, upgrade capacity for growing "
            "loads and keep systems in good condition through planned preventive maintenance."
        ),
        "scope": "Assessment of existing installations and load requirements\nCable routing, containment and conduit installation\nDistribution board and circuit protection installation\nLighting and power point installation\nEarthing and bonding\nTesting, inspection and handover documentation",
        "benefits": "Safer premises for occupants and equipment\nReduced risk of electrical faults and downtime\nInstallations sized for current and future loads\nNeat, well-documented work that is easier to maintain",
        "applications": "New residential builds and renovations\nOffice, retail and commercial fit-outs\nFactories, workshops and warehouses\nSchools, clinics and institutional buildings",
        "services": ["Residential wiring", "Commercial wiring", "Industrial electrical installations", "Distribution boards",
                     "Circuit breakers", "Lighting installations", "Electrical repairs", "Fault diagnosis", "Earthing",
                     "Rewiring", "Electrical upgrades", "Preventive electrical maintenance"],
    },
    {
        "line": "power", "order": 2, "icon": "sun",
        "name": "Power & Energy Solutions", "short_title": "Power & Energy",
        "slug": "power-energy-solutions",
        "tagline": "Solar, backup power and distribution solutions that keep you running.",
        "short_description": "Solar installations, inverter and battery systems, backup power, generator electrical connections and energy-efficiency improvements.",
        "description": (
            "Reliable power is essential for homes, businesses and institutions. We install solar power systems, "
            "inverter and battery storage solutions and backup power arrangements that reduce dependence on "
            "unstable supply.\n\n"
            "We also handle generator electrical connections, changeover arrangements and power distribution, "
            "and we help clients cut energy waste through practical efficiency improvements."
        ),
        "scope": "Energy needs and load assessment\nSolar PV system design and installation\nInverter and battery storage installation\nGenerator electrical connection and changeover\nPower distribution within the premises\nCommissioning and user guidance",
        "benefits": "Greater continuity of power supply\nPotential reduction in grid and fuel costs\nSystems sized to your actual load profile\nProtection for sensitive equipment",
        "applications": "Homes needing backup during outages\nBusinesses with critical equipment\nSchools and healthcare facilities\nRemote or off-grid sites",
        "services": ["Solar power installations", "Solar inverter systems", "Backup power systems", "Battery storage",
                     "Generator electrical connections", "Power distribution", "Energy efficiency improvements"],
    },
    {
        "line": "plumbing", "order": 3, "icon": "droplet",
        "name": "Plumbing Installation & Repairs", "short_title": "Plumbing",
        "slug": "plumbing-installation-repairs",
        "tagline": "Durable pipework installed properly the first time.",
        "short_description": "Domestic, commercial and industrial pipework, hot and cold water pipe installations, leak detection, repairs, upgrades and maintenance.",
        "description": (
            "We install and maintain plumbing pipework for homes, commercial buildings and industrial premises. "
            "Our work covers new hot and cold water pipe installations, replacement of old or damaged pipework, "
            "and upgrades to existing systems.\n\n"
            "When something goes wrong, we locate leaks, carry out repairs and recommend practical improvements "
            "so the problem does not recur."
        ),
        "scope": "Site survey and pipe route planning\nHot and cold water pipe installation\nPipe replacement and re-routing\nLeak detection and repair\nPressure testing\nMaintenance and upgrade works",
        "benefits": "Fewer leaks and less water damage\nCorrectly sized and well-supported pipework\nLonger service life of installations\nLower long-term repair costs",
        "applications": "New homes and apartment blocks\nOffices, hotels and restaurants\nIndustrial process pipework\nRenovation and refurbishment projects",
        "services": ["Domestic plumbing", "Commercial plumbing", "Industrial plumbing pipework",
                     "Hot and cold water pipe installations", "Pipe replacement", "Leak detection", "Plumbing repairs",
                     "Plumbing upgrades", "Plumbing maintenance"],
    },
    {
        "line": "drainage", "order": 4, "icon": "funnel",
        "name": "Drainage & Sanitary Installations", "short_title": "Drainage & Sanitary",
        "slug": "drainage-sanitary-installations",
        "tagline": "Hygienic, reliable drainage and sanitary systems.",
        "short_description": "Drainage and sewerage pipework, toilet and bathroom fittings, kitchen plumbing, washbasins, wastewater piping and drainage repairs.",
        "description": (
            "Well-designed drainage protects buildings and the health of the people using them. We install "
            "drainage and sewerage pipework, wastewater piping and the full range of sanitary fittings.\n\n"
            "From bathroom and kitchen installations to the repair of blocked or damaged drains, we deliver "
            "hygienic systems that flow correctly and are easy to maintain."
        ),
        "scope": "Drainage layout and fall planning\nSewerage and wastewater pipework\nToilet, washbasin and bathroom fitting installation\nKitchen plumbing and sink connections\nDrainage repairs and replacement\nTesting and handover",
        "benefits": "Hygienic and odour-free facilities\nCorrect falls that prevent blockages\nDurable, easy-to-clean fittings\nCompliance with building requirements",
        "applications": "Residential bathrooms and kitchens\nSchools and hospital sanitary blocks\nHotels and hospitality venues\nCommercial and public buildings",
        "services": ["Drainage installations", "Sewerage pipework", "Toilet installations", "Bathroom fittings",
                     "Kitchen plumbing", "Washbasins", "Sanitary fittings", "Wastewater piping", "Drainage repairs"],
    },
]

INDUSTRIES = [
    ("Residential", "house-door", "residential", "Homes, apartments and residential estates.",
     "We help homeowners, landlords and residents with safe wiring, reliable backup power and properly installed plumbing and sanitary fittings.",
     "House wiring and rewiring\nSolar and inverter backup\nBathroom and kitchen plumbing\nLeak detection and repairs"),
    ("Commercial", "building", "commercial", "Offices, retail outlets and mixed-use buildings.",
     "Commercial premises depend on dependable power and plumbing. We deliver fit-outs, upgrades and maintenance with minimal disruption to business operations.",
     "Office and retail fit-out wiring\nDistribution boards and lighting\nCommercial plumbing\nPreventive maintenance"),
    ("Industrial", "gear-wide-connected", "industrial", "Factories, workshops and warehouses.",
     "Industrial facilities need robust electrical installations and pipework. We work safely around operations and to project specifications.",
     "Industrial electrical installations\nPower distribution\nIndustrial plumbing pipework\nFault diagnosis"),
    ("Education", "mortarboard", "institutional", "Schools, colleges and universities.",
     "We support learning institutions with safe electrical systems, backup power and hygienic sanitary facilities for students and staff.",
     "Classroom and hostel wiring\nSolar backup for labs and offices\nSanitary blocks and washrooms\nDrainage works"),
    ("Healthcare", "hospital", "institutional", "Hospitals, clinics and medical centres.",
     "Healthcare facilities require reliable power and clean, functional plumbing. We plan work around the sensitivity of clinical environments.",
     "Backup power systems\nElectrical upgrades\nSanitary installations\nHot and cold water pipework"),
    ("Hospitality", "cup-hot", "commercial", "Hotels, lodges, restaurants and event venues.",
     "Guest experience depends on lighting, power and plumbing that simply work. We install and maintain these systems to high standards of finish.",
     "Lighting installations\nKitchen plumbing\nBathroom fittings\nEnergy efficiency improvements"),
    ("Construction", "cone-striped", "commercial", "Contractors and developers on active building sites.",
     "We work alongside main contractors as the electrical and plumbing partner, coordinating with site programmes from first fix to handover.",
     "First and second fix electrical\nPlumbing and drainage rough-in\nSanitary fitting installation\nTesting and handover"),
    ("Government", "bank", "government", "Public institutions and government facilities.",
     "We support public sector clients with transparent quotations and well-documented installation and maintenance works.",
     "Electrical installations and upgrades\nBackup and solar power\nPlumbing and sanitary works\nMaintenance programmes"),
    ("Real Estate", "buildings", "residential", "Property developers and managers.",
     "Developers and property managers need consistent quality across units. We deliver repeatable installations and responsive maintenance.",
     "Multi-unit wiring\nMetering-ready distribution\nApartment plumbing and drainage\nPlanned maintenance"),
]

CORE_VALUES = [
    ("Professionalism", "briefcase", "We conduct every engagement with competence, courtesy and clear communication."),
    ("Integrity", "patch-check", "We are honest in our advice, quotations and reporting."),
    ("Safety First", "shield-check", "No task is so urgent that it cannot be done safely."),
    ("Quality Workmanship", "award", "We take pride in neat, durable and well-tested installations."),
    ("Reliability", "clock-history", "We do what we commit to, when we commit to it."),
    ("Innovation", "lightbulb", "We adopt modern installation practices and efficient technologies."),
    ("Customer Satisfaction", "emoji-smile", "We measure success by the confidence our clients have in our work."),
    ("Accountability", "clipboard-check", "We take ownership of our work, from assessment to handover."),
]

FAQS = [
    ("Services", "What services does Kelhonic Power & Plumbing provide?",
     "We provide four service lines: electrical installation and maintenance, power and energy solutions (including solar and backup power), plumbing installation and repairs, and drainage and sanitary installations."),
    ("Services", "Do you sell or deliver water?",
     "No. We install and repair plumbing pipework, including pipes that carry water, but we do not sell, deliver or distribute water."),
    ("Services", "Do you offer HVAC, ventilation or firefighting installations?",
     "No. Our scope is limited to electrical, power and energy, plumbing, and drainage and sanitary works."),
    ("Quotations", "How do I get a quotation?",
     "Submit the Request a Quote form with as much detail as you can. You will receive an enquiry reference, and our team will contact you to discuss your requirements and, where needed, arrange a site assessment."),
    ("Quotations", "Is a site assessment required before a quotation?",
     "For most installation projects, yes. A site assessment lets us understand existing conditions and give you an accurate, itemised quotation."),
    ("Quotations", "In which currency are quotations issued?",
     "Projects in Kenya are quoted in Kenya Shillings (KES) and projects in Nigeria in Nigerian Naira (NGN)."),
    ("Coverage", "Where do you operate?",
     "We serve clients in Kenya, and we are building our presence in Nigeria. Contact us to confirm availability for your location."),
    ("Payments", "What payment methods do you accept?",
     "Payment methods are confirmed on your quotation and invoice. Options may include bank transfer and M-Pesa in Kenya, and bank transfer in Nigeria."),
]

ABOUT = {
    "intro_text": (
        "Kelhonic Power & Plumbing Solutions Limited is a subsidiary of Kelhonic Technology Company, providing "
        "electrical installation, power and energy solutions, plumbing and drainage services to residential, "
        "commercial, industrial and institutional clients. We combine skilled personnel, modern installation "
        "practices and quality materials to deliver work our clients can rely on."
    ),
    "about_overview": (
        "Kelhonic Power & Plumbing Solutions Limited is a professional electrical and plumbing solutions provider. "
        "We serve residential, commercial, industrial and institutional clients with four focused service lines: "
        "electrical installation and maintenance, power and energy solutions, plumbing installation and repairs, "
        "and drainage and sanitary installations."
    ),
    "about_background": (
        "The company operates as a subsidiary of Kelhonic Technology Company. Being part of the Kelhonic group "
        "gives us a strong foundation in technology, project discipline and customer service, which we bring to "
        "every electrical and plumbing project we undertake."
    ),
    "mission": (
        "To provide dependable, affordable and professional electrical and plumbing services through skilled "
        "personnel, modern installation practices, quality materials and customer-focused solutions."
    ),
    "vision": (
        "To become a leading and trusted electrical and plumbing solutions provider across Africa, recognized for "
        "technical excellence, reliability, safety and quality service delivery."
    ),
    "business_approach": (
        "Every project follows a structured process: we listen to the client's needs, assess the site, define the "
        "technical scope and issue a clear, itemised quotation. Once approved, we schedule the work, execute it "
        "safely and test and inspect everything before handover."
    ),
    "quality_assurance": (
        "We use quality materials appropriate to each application, follow the relevant installation standards and "
        "test our work before handover. Clients receive clear information about what was installed and how to "
        "look after it."
    ),
    "health_safety": (
        "Safety comes first on every site. Our teams use appropriate protective equipment, isolate supplies before "
        "working on live systems, keep work areas tidy and secure, and respect the safety rules of each client's premises."
    ),
    "expansion_vision": (
        "We are headquartered in Kenya and are building our presence in Nigeria. Our platform, quotations and "
        "invoicing are designed for both markets from the start, with country-specific currencies, contacts and "
        "tax configuration."
    ),
}

from apps.website.legal_content import COOKIES, PRIVACY, REFUND, TERMS  # noqa: E402


class Command(BaseCommand):
    help = "Load the company's defined website content (safe for production)."

    def add_arguments(self, parser):
        parser.add_argument("--force", action="store_true", help="Overwrite existing content")

    @transaction.atomic
    def handle(self, *args, force=False, **opts):
        for data in SERVICE_LINES:
            defaults = {
                "name": data["name"], "short_title": data["short_title"], "slug": data["slug"],
                "tagline": data["tagline"], "short_description": data["short_description"],
                "description": data["description"], "scope_of_work": data["scope"],
                "benefits": data["benefits"], "applications": data["applications"],
                "icon": data["icon"], "order": data["order"], "meta_description": data["short_description"][:160],
            }
            cat = ServiceCategory.objects.filter(line=data["line"]).first()
            if cat is None:
                cat = ServiceCategory.objects.create(line=data["line"], **defaults)
            elif force:
                for k, v in defaults.items():
                    setattr(cat, k, v)
                cat.save()
            for i, name in enumerate(data["services"]):
                Service.objects.get_or_create(category=cat, name=name, defaults={"order": i})

        for i, (name, icon, ptype, summary, desc, work) in enumerate(INDUSTRIES):
            obj, created = Industry.objects.get_or_create(
                name=name,
                defaults={"icon": icon, "enquiry_project_type": ptype, "summary": summary,
                          "description": desc, "typical_work": work, "order": i},
            )
            if force and not created:
                obj.icon, obj.enquiry_project_type, obj.summary = icon, ptype, summary
                obj.description, obj.typical_work, obj.order = desc, work, i
                obj.save()

        for i, (title, icon, desc) in enumerate(CORE_VALUES):
            CoreValue.objects.get_or_create(title=title, defaults={"icon": icon, "description": desc, "order": i})

        for i, (cat, q, a) in enumerate(FAQS):
            FAQ.objects.get_or_create(question=q, defaults={"category": cat, "answer": a, "order": i})

        site = WebsiteSetting.load()
        changed = False
        for field, value in ABOUT.items():
            if force or not getattr(site, field):
                setattr(site, field, value)
                changed = True
        if changed:
            site.save()

        for kind, title, body in [("privacy", "Privacy Policy", PRIVACY), ("terms", "Terms and Conditions", TERMS),
                                  ("cookies", "Cookie Policy", COOKIES), ("refund", "Refund Policy", REFUND)]:
            page, created = LegalPage.objects.get_or_create(kind=kind, defaults={"title": title, "body": body})
            if force and not created:
                page.title, page.body = title, body
                page.save()

        # Kiswahili versions of the standard wording (blank fields only).
        import importlib
        from django.apps import apps as django_apps
        importlib.import_module("apps.website.migrations.0010_swahili_defaults").fill(django_apps, None)

        # Starting price guide and night/Sunday rates: saved unpublished/off for the owner to review.
        from apps.network.pricing import load_defaults
        load_defaults()

        self.stdout.write(self.style.SUCCESS("Company content loaded."))
