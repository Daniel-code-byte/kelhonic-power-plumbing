"""
Kelhonic chat assistant: answers questions about the company and platform,
gives safety advice, and carries out simple tasks.

It runs entirely on this server with no outside AI service, so it costs
nothing per message and never invents prices or promises. Everything it says
comes from this file, safety.py, or the live website data (services, offices,
FAQs, tips, technicians).

Tasks it can do:
- find an available electrician or plumber near a town or the visitor's GPS
- take a full quote request (creates an Enquiry and alerts the team)
- check a receipt number (logged and reported to finance, like the Verify page)
- send a message to the team (creates a Contact message)
- point to paying an invoice, reporting a payment problem, careers, the portal

Replies are dicts:
  {"messages": [{"text": str, "links": [{"label", "url", "kind"}]}],
   "chips": [{"label", "send"}], "input": {"type", "placeholder"} | None,
   "lang": "en"|"sw"}
Chips send a command such as "/quote" or "/svc:plumbing"; the label is what
the visitor sees in their bubble.
"""
import difflib
import re
import unicodedata
from urllib.parse import quote as urlquote, urlencode

from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import transaction
from django.urls import NoReverseMatch, reverse
from django.utils import timezone, translation

from . import safety

STATE_KEY = "kp_assistant"
MAX_TEXT = 1000

# --------------------------------------------------------------------------- text helpers

SW_MARKERS = {
    "habari", "jambo", "hujambo", "mambo", "niaje", "sasa", "shikamoo", "asante", "tafadhali", "nataka", "naomba",
    "nisaidie", "fundi", "umeme", "bomba", "mabomba", "maji", "bei", "gharama", "lipa", "malipo", "ankara", "risiti",
    "wapi", "ofisi", "kazi", "ajira", "huduma", "nini", "gani", "vipi", "je", "na", "ya", "wa", "kwa", "ni", "kuna",
    "mnafanya", "mnapatikana", "nawezaje", "ninawezaje", "karibu", "kwaheri", "ndiyo", "hapana", "sola", "jenereta",
    "choo", "mfereji", "usalama", "hatari", "moto", "msaada", "saidia", "tafuta", "nipigie", "piga", "simu",
}
# words that are Swahili markers but also common English words; never decide language from these alone
SW_WEAK = {"na", "ya", "wa", "ni", "je", "sasa"}

STOPWORDS = {
    "a", "an", "the", "i", "me", "my", "we", "you", "your", "our", "is", "are", "am", "be", "to", "of", "and", "or",
    "in", "on", "for", "with", "do", "does", "can", "could", "would", "please", "it", "this", "that", "what", "how",
    "when", "where", "which", "who", "there", "have", "has", "need", "want", "get", "any", "some", "about", "at", "from",
    "na", "ya", "wa", "kwa", "ni", "je", "la", "za", "cha", "vya", "hii", "hiyo", "nini", "gani", "vipi", "nataka",
}


def norm(text):
    text = unicodedata.normalize("NFKD", str(text or "")).encode("ascii", "ignore").decode().lower()
    text = text.replace("m-pesa", "mpesa").replace("e-mail", "email")
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9+@.\s]", " ", text)).strip()


def toks(n):
    return set(n.replace("@", " ").replace(".", " ").split())


def _close(word, tokens):
    if len(word) < 5:
        return False
    return any(len(t) >= 4 and difflib.SequenceMatcher(None, word, t).ratio() >= 0.84 for t in tokens)


def hit(n, tokens, kw, fuzzy=True):
    """Does the normalised message contain keyword/phrase kw (allowing small typos in long words)?"""
    if " " in kw:
        return f" {kw} " in f" {n} "
    return kw in tokens or (fuzzy and _close(kw, tokens))


def score(n, tokens, keywords, fuzzy=True):
    s = 0.0
    for kw in keywords:
        word, weight = (kw if isinstance(kw, tuple) else (kw, 1))
        if hit(n, tokens, word, fuzzy):
            s += weight
    return s


def detect_lang(n, page_lang):
    tokens = toks(n)
    strong = (tokens & SW_MARKERS) - SW_WEAK
    weak = tokens & SW_WEAK
    if strong and (len(strong) + len(weak) >= 2 or len(tokens) <= 3):
        return "sw"
    english = tokens & {"the", "please", "what", "how", "where", "need", "want", "hello", "hi", "my", "you", "can",
                        "thanks", "thank", "yes", "no", "ok", "okay", "is", "are", "do", "does", "there", "price",
                        "cost", "office", "job", "jobs", "pay", "invoice", "receipt", "safety", "services", "service",
                        "talk", "person", "help", "about", "when", "who", "why", "i", "a", "an", "to", "for", "in"}
    if english:
        return "en"
    return page_lang


def mask(text):
    """Hide emails and phone numbers before a question is logged."""
    text = re.sub(r"[\w.+-]+@[\w-]+\.[\w.]+", "[email]", text)
    text = re.sub(r"\+?\d[\d\s-]{7,}\d", "[number]", text)
    return text


# --------------------------------------------------------------------------- reply builder

class Reply:
    def __init__(self, lang):
        self.lang = lang
        self.messages, self.chips = [], []
        self.input = None
        self.topic = "unknown"
        self.answered = True
        self.sensitive = False  # the visitor's message was a form answer: never log its text

    def t(self, en, sw):
        return sw if self.lang == "sw" else en

    def say(self, en, sw=None, links=None):
        self.messages.append({"text": self.t(en, sw if sw is not None else en), "links": links or []})
        return self

    def link(self, label_en, label_sw, url, kind="page"):
        if not self.messages:
            self.messages.append({"text": "", "links": []})
        self.messages[-1]["links"].append({"label": self.t(label_en, label_sw), "url": url, "kind": kind})
        return self

    def chip(self, en, sw, send):
        self.chips.append({"label": self.t(en, sw), "send": send})
        return self

    def ask(self, kind="text", en="", sw=""):
        self.input = {"type": kind, "placeholder": self.t(en, sw)}
        return self

    def data(self):
        return {"messages": self.messages, "chips": self.chips[:8], "input": self.input, "lang": self.lang}


def url(name, lang, *args, query=None):
    try:
        with translation.override("sw" if lang == "sw" else "en-gb"):
            u = reverse(name, args=args)
    except NoReverseMatch:
        return "/"
    return f"{u}?{urlencode(query)}" if query else u


def site():
    from apps.core.models import WebsiteSetting
    return WebsiteSetting.load()


def wa_url(text=""):
    num = re.sub(r"\D", "", site().whatsapp_number or "")
    if not num:
        return ""
    return f"https://wa.me/{num}" + (f"?text={urlquote(text)}" if text else "")


def tel(number):
    return "tel:" + re.sub(r"[^\d+]", "", number)


# --------------------------------------------------------------------------- intents

TRADE_WORDS = {
    "electrician": ["electrician", "electricians", "electrical", "electric", "electricity", "wiring", "wireman",
                    "fundi umeme", "fundi wa umeme", "umeme", "nyaya"],
    "plumber": ["plumber", "plumbers", "plumbing", "pipe", "pipes", "leak", "leaking", "tap", "toilet",
                "fundi bomba", "fundi wa bomba", "fundi wa maji", "bomba", "mabomba", "choo"],
}

SERVICE_WORDS = {
    "electrical": ["electrical", "wiring", "rewiring", "sockets", "socket", "lighting", "lights", "distribution board",
                   "db board", "earthing", "security lights", "street lights", "installation", "umeme", "nyaya", "taa"],
    "power": ["solar", "solar panels", "generator", "generators", "inverter", "inverters", "backup", "backup power", "ups",
              "energy", "changeover", "battery", "batteries", "power", "sola", "jenereta", "nishati", "betri"],
    "plumbing": ["plumbing", "pipes", "pipe", "tap", "taps", "water tank", "tank", "water heater", "geyser", "shower",
                 "toilet", "sink", "borehole", "pump", "water pump", "booster pump", "mabomba", "bomba", "tanki", "choo"],
    "drainage": ["drainage", "drain", "drains", "sewer", "sewage", "septic", "septic tank", "manhole", "soakaway",
                 "gutter", "gutters", "sanitary", "mfereji", "mifereji", "maji taka"],
}


def service_line(n, tokens):
    scores = {line: score(n, tokens, words) for line, words in SERVICE_WORDS.items()}
    best = max(scores, key=scores.get)
    return best if scores[best] > 0 else ""


INTENTS = {
    "greeting": ["hi", "hello", "hey", "hallo", "good morning", "good afternoon", "good evening", "greetings",
                 "habari", "jambo", "hujambo", "mambo", "niaje", "sasa", "shikamoo", "salaam", "salam", "habari yako"],
    "thanks": ["thanks", "thank", "thank you", "thx", "asante", "asante sana", "shukran", "great", "ok thanks"],
    "bye": ["bye", "goodbye", "see you", "kwaheri", "tutaonana", "baadaye"],
    "identity": [("are you a bot", 3), ("are you human", 3), ("are you real", 3), ("who are you", 3), ("your name", 2),
                 ("wewe ni nani", 3), ("ni roboti", 3), "robot", "bot", "chatbot", "ai"],
    "about": [("about kelhonic", 3), ("about you", 2), ("about the company", 3), ("who is kelhonic", 3), "company",
              "kelhonic", "parent", "subsidiary", "owner", ("kuhusu", 2), "kampuni"],
    "services": [("what do you do", 3), ("what services", 3), ("your services", 3), "services", "service", "offer",
                 "huduma", ("mnafanya nini", 3), ("mnatoa huduma gani", 3)],
    "find": [("near me", 3), ("find a", 2), ("find an", 2), "find", "technician", "technicians", "fundi", "mafundi",
             "available", "nearby", "closest", ("send someone", 3), ("need an electrician", 4), ("need a plumber", 4),
             ("tafuta fundi", 4), "tafuta", ("karibu nami", 3), "electrician", "plumber"],
    "quote": [("request a quote", 4), ("get a quote", 4), ("quote", 3), ("quotation", 3), "estimate", "price", "prices", "pricing",
              "cost", "costs", ("how much", 3), "charge", "charges", "rates", "fee", "fees", "budget",
              "bei", "gharama", "nukuu", ("kiasi gani", 3), ("ni pesa ngapi", 3), ("ni ngapi", 3), "makadirio"],
    "pay": [("pay my invoice", 4), ("pay an invoice", 4), ("make payment", 3), "pay", "paying", "payment", "payments",
            "invoice", "mpesa", "card", "paystack", "bank", "transfer", "lipa", "kulipa", "malipo", "ankara",
            ("nilipe aje", 3), ("nitalipaje", 3)],
    "verify": [("check a receipt", 4), ("check my receipt", 4), ("verify receipt", 4), ("is this receipt", 4),
               "receipt", "receipts", "verify", "genuine", "fake receipt", "authentic", "risiti", "thibitisha",
               ("risiti halali", 4)],
    "report": [("pay the technician", 4), ("pay technician", 4), ("asked me to pay", 4), ("asking me to pay", 4),
               ("pay him directly", 4), ("pay cash", 3), "scam", "scammed", "fraud", "fraudster", "cheated", "conman",
               "bribe", ("report a payment", 4), ("report someone", 3), "tapeli", "ulaghai", "matapeli",
               ("ameniomba pesa", 4), ("nimtumie pesa", 4), ("lipa fundi", 4)],
    "contact": [("contact you", 3), ("contact details", 3), ("phone number", 3), "contact", "contacts", "phone",
                "call", "email", "number", "numbers", "reach", "mawasiliano", ("namba ya simu", 4), ("nambari ya simu", 4),
                ("piga simu", 3), "simu", "barua pepe"],
    "location": [("where are you", 4), ("where is your office", 4), ("your office", 3), "office", "offices", "located",
                 "location", "address", "branch", "directions", "maralal", "nairobi", "samburu", "stabex",
                 "ofisi", ("mko wapi", 4), ("mnapatikana wapi", 4), "mahali", "tawi"],
    "hours": [("opening hours", 4), ("working hours", 4), ("what time", 3), "hours", "open", "opening", "closed",
              "weekend", "sunday", "saturday", "holiday", ("saa ngapi", 3), ("mnafungua", 4), ("mnafunga", 4),
              "jumapili", "jumamosi"],
    "coverage": [("which areas", 4), ("do you cover", 4), ("do you serve", 4), ("do you work in", 4), "coverage",
                 "areas", "county", "counties", "state", "states", "nigeria", "kenya", "lagos", "abuja", "mombasa",
                 "kisumu", "nakuru", "eldoret", "maeneo", "kaunti", ("mnafika", 3)],
    "careers": [("job vacancy", 4), ("are you hiring", 4), ("work for you", 4), ("work with you", 3), "job", "jobs",
                "career", "careers", "vacancy", "vacancies", "hiring", "employment", "apply", "internship", "cv",
                "kazi", "ajira", ("nafasi za kazi", 4)],
    "join": [("become a technician", 5), ("join your team", 5), ("join kelhonic", 5), ("register as", 4),
             ("i am an electrician", 5), ("i am a plumber", 5), ("partner with you", 4), "jiunge",
             ("mimi ni fundi", 5)],
    "portal": [("client portal", 4), ("my account", 4), ("track my project", 5), ("project status", 4), "portal",
               "login", "log in", "sign in", "account", "track", "progress", "akaunti", "ingia", ("hali ya mradi", 4)],
    "human": [("talk to a person", 5), ("speak to someone", 5), ("real person", 5), ("customer care", 4),
              ("customer service", 4), "agent", "human", "representative", "staff", "manager", "whatsapp",
              ("ongea na mtu", 5), "mhudumu", ("mtu halisi", 5)],
    "message": [("leave a message", 5), ("send a message", 4), ("acha ujumbe", 5), "ujumbe", ("write to you", 4)],
    "callback": [("call me back", 6), ("call me", 5), ("call back", 5), "callback", ("ring me", 5), ("phone me", 5),
                 ("contact me", 4), ("give me a call", 6), ("nipigie", 6), ("nipigie simu", 6), ("mnipigie", 6),
                 ("nipigiwe", 6)],
    "safety": [("safety tips", 5), ("safety advice", 5), "safety", "safe", "dangerous", "danger", "hazard", "tips",
               "advice", "precaution", "precautions", "usalama", "hatari", "ushauri", "tahadhari"],
    "projects": [("your work", 3), ("past projects", 4), ("previous work", 4), "projects", "portfolio", "gallery",
                 "miradi", ("kazi zenu", 3)],
    "language": [("in swahili", 5), ("in kiswahili", 5), ("speak swahili", 5), ("in english", 5), "kiswahili",
                 "swahili", "english", "kiingereza", "lugha"],
    "warranty": [("warranty", 3), ("guarantee", 3), ("guaranteed", 3), ("workmanship", 3), ("dhamana", 3), ("hakikisho", 3)],
    "emergency_help": [("emergency", 3), "urgent", "urgently", "asap", "immediately", ("right now", 2), "dharura",
                       "haraka", ("sasa hivi", 2)],
}

SAFETY_DIRECT = {
    "generator": ["carbon monoxide", "fumes", "backfeed", "back feed", "generator indoors", "generator inside",
                  "moshi wa jenereta"],
    "storm": ["lightning", "power surge", "surge", "radi"],
    "solar": ["swollen battery", "battery smell", "battery swollen"],
    "children": ["child safety", "socket covers", "baby proof", "childproof"],
}
SAFETY_ALWAYS = {"tripping", "overload", "sewage", "water_electric", "hiring"}

CANCEL = {"cancel", "stop", "quit", "exit", "restart", "start over", "never mind", "nevermind", "acha", "sitisha",
          "ghairi", "anza upya", "basi"}
SKIP = {"skip", "no", "none", "ruka", "hapana", "hakuna", "-"}
YES = {"yes", "y", "yeah", "yep", "ok", "okay", "sure", "i agree", "agree", "ndiyo", "ndio", "sawa", "nakubali"}
NO = {"no", "n", "nope", "hapana", "sikubali", "la"}


def main_chips(r):
    r.chip("Find a technician", "Tafuta fundi", "/find")
    r.chip("Request a quote", "Omba nukuu", "/quote")
    r.chip("Pay an invoice", "Lipa ankara", "/pay")
    r.chip("Check a receipt", "Thibitisha risiti", "/verify")
    r.chip("Safety tips", "Ushauri wa usalama", "/safety")
    r.chip("Contact us", "Wasiliana nasi", "/contact")
    r.chip("Talk to a person", "Ongea na mtu", "/human")
    r.chip("Call me back", "Nipigie", "/callback")
    return r


def trade_of(n, tokens):
    scores = {t: score(n, tokens, words) for t, words in TRADE_WORDS.items()}
    best = max(scores, key=scores.get)
    return best if scores[best] > 0 else ""


# --------------------------------------------------------------------------- simple answers

def do_greeting(r, req):
    name = site().company_name or "Kelhonic Power & Plumbing"
    r.say(f"Hello! I'm the {name} assistant. I can answer questions, help you find an electrician or plumber, "
          "take a quote request, check a receipt and share safety advice. What do you need?",
          f"Habari! Mimi ni msaidizi wa {name}. Ninaweza kujibu maswali, kukusaidia kupata fundi umeme au fundi bomba, "
          "kupokea ombi la nukuu, kuthibitisha risiti na kukupa ushauri wa usalama. Unahitaji nini?")
    main_chips(r)


def do_thanks(r, req):
    r.say("You're welcome! Anything else I can help with?", "Karibu! Kuna kingine ninachoweza kukusaidia?")
    main_chips(r)


def do_bye(r, req):
    r.say("Goodbye, and stay safe. I'm here whenever you need help.",
          "Kwaheri, na uwe salama. Niko hapa wakati wowote ukihitaji msaada.")


def do_identity(r, req):
    r.say("I'm Kelhonic's virtual assistant: an automated helper, not a person. I answer from our own website "
          "information. For anything I can't handle, our team is on WhatsApp and phone.",
          "Mimi ni msaidizi wa mtandaoni wa Kelhonic: programu ya kiotomatiki, si mtu. Ninajibu kutoka kwa taarifa za "
          "tovuti yetu. Kwa jambo nisiloweza, timu yetu inapatikana WhatsApp na kwa simu.")
    r.chip("Talk to a person", "Ongea na mtu", "/human")
    r.chip("What can you do?", "Unaweza kufanya nini?", "/menu")


def do_about(r, req):
    s = site()
    name, parent = s.company_name or "Kelhonic Power & Plumbing Solutions", s.parent_company or "Kelhonic Technology Company"
    r.say(f"**{name}** is a subsidiary of {parent}. We do electrical installation and maintenance, power and energy "
          "solutions (solar, backup power), plumbing, and drainage and sanitary work for homes, businesses, "
          "institutions and government in Kenya and Nigeria. Our head office is in Nairobi and we have a branch in Maralal.",
          f"**{name}** ni kampuni tanzu ya {parent}. Tunafanya ufungaji na matengenezo ya umeme, suluhisho za nishati "
          "(sola, umeme wa akiba), mabomba, na mifereji na usafi kwa nyumba, biashara, taasisi na serikali nchini Kenya "
          "na Nigeria. Ofisi kuu iko Nairobi na tuna tawi Maralal.")
    r.link("About us", "Kuhusu sisi", url("website:about", r.lang))
    r.link("Our team", "Timu yetu", url("website:team", r.lang))
    r.chip("Our services", "Huduma zetu", "/services")
    r.chip("Request a quote", "Omba nukuu", "/quote")


def _services():
    from apps.services.models import ServiceCategory
    return list(ServiceCategory.objects.active().order_by("order"))


def _svc_name(svc, lang):
    return (svc.name_sw or svc.name) if lang == "sw" else svc.name


def do_services(r, req):
    svcs = _services()
    if not svcs:
        r.say("We provide electrical, power and energy, plumbing and drainage services.",
              "Tunatoa huduma za umeme, nishati, mabomba na mifereji.")
    else:
        lines = "\n".join(f"- **{_svc_name(s, r.lang)}**" for s in svcs)
        r.say("Here is what we do:\n" + lines + "\nTap a service for details.",
              "Hizi ndizo huduma zetu:\n" + lines + "\nGusa huduma kwa maelezo zaidi.")
        for s in svcs[:5]:
            short = (s.short_title_sw or s.short_title) if r.lang == "sw" else s.short_title
            r.chip(short, short, f"/svc:{s.slug}")
    r.link("All services", "Huduma zote", url("services:list", r.lang))
    r.chip("Request a quote", "Omba nukuu", "/quote")


def do_service_detail(r, req, slug):
    svc = next((s for s in _services() if s.slug == slug), None)
    if not svc:
        return do_services(r, req)
    r.topic = f"service:{slug}"
    desc = (svc.short_description_sw or svc.short_description) if r.lang == "sw" else svc.short_description
    scope = [line.strip() for line in (svc.scope_of_work or "").splitlines() if line.strip()][:6]
    text = f"**{_svc_name(svc, r.lang)}**\n{desc}"
    if scope and r.lang != "sw":
        text += "\nTypical work:\n" + "\n".join(f"- {x}" for x in scope)
    r.say(text)
    r.link("Read more", "Soma zaidi", url("services:detail", r.lang, svc.slug))
    r.chip("Request a quote for this", "Omba nukuu ya huduma hii", f"/quote:{svc.slug}")
    trade = "plumber" if svc.line in ("plumbing", "drainage") else "electrician"
    r.chip("Find a technician", "Tafuta fundi", f"/find:{trade}")


def do_contact(r, req):
    s = site()
    from apps.core.models import CountryConfiguration
    lines = []
    for c in CountryConfiguration.objects.filter(code__in=["KE", "NG"]).order_by("name"):
        phones = [p for p in (getattr(c, "phone", ""), getattr(c, "phone_secondary", "")) if p]
        if phones:
            lines.append(f"- {c.name}: " + " / ".join(phones))
    if not lines:
        lines = [f"- {p}" for p in (s.primary_phone, s.secondary_phone) if p]
    emails = [e for e in (s.primary_email, s.support_email) if e]
    text_en = "You can reach us here:\n" + "\n".join(lines)
    text_sw = "Unaweza kutufikia hapa:\n" + "\n".join(lines)
    if emails:
        text_en += "\n- Email: " + " · ".join(emails)
        text_sw += "\n- Barua pepe: " + " · ".join(emails)
    r.say(text_en, text_sw)
    if s.primary_phone:
        r.link(f"Call {s.primary_phone}", f"Piga {s.primary_phone}", tel(s.primary_phone), "tel")
    if wa_url():
        r.link("WhatsApp us", "Tuandikie WhatsApp", wa_url("Hello Kelhonic"), "wa")
    if s.primary_email:
        r.link("Email us", "Tutumie barua pepe", f"mailto:{s.primary_email}", "mail")
    r.link("Contact page", "Ukurasa wa mawasiliano", url("website:contact", r.lang))
    r.chip("Request a call back", "Omba tukupigie", "/callback")
    r.chip("Leave a message", "Acha ujumbe", "/message")
    r.chip("Office locations", "Ofisi zetu", "/location")


def _offices():
    from apps.core.models import Office
    return list(Office.objects.filter(is_published=True).select_related("country").order_by("display_order", "name"))


def do_location(r, req):
    offices = _offices()
    if not offices:
        r.say("Our head office is in Nairobi, Kenya, and our Maralal branch is in Samburu County, near Stabex petrol "
              "station, opposite Tower Sacco.",
              "Ofisi kuu iko Nairobi, Kenya, na tawi letu la Maralal liko Kaunti ya Samburu, karibu na kituo cha mafuta "
              "cha Stabex, mkabala na Tower Sacco.")
    else:
        parts = []
        for o in offices:
            addr = ", ".join(x.strip() for x in (o.address or "").splitlines() if x.strip())
            line = f"**{o.name}**: {o.town}, {o.country.name}"
            if addr and addr.lower() not in line.lower():
                line += f"\n{addr}"
            if o.phone:
                line += f"\n{o.phone}"
            parts.append(line)
        r.say("Our offices:\n\n" + "\n\n".join(parts), "Ofisi zetu:\n\n" + "\n\n".join(parts))
        for o in offices[:2]:
            q = o.directions_query or (f"{o.latitude},{o.longitude}" if o.latitude and o.longitude else f"{o.name} {o.town}")
            r.link(f"Directions: {o.town}", f"Njia: {o.town}",
                   f"https://www.google.com/maps/dir/?api=1&destination={urlquote(q)}", "map")
    r.link("Contact page", "Ukurasa wa mawasiliano", url("website:contact", r.lang))
    r.chip("Opening hours", "Saa za kazi", "/hours")
    r.chip("Contact us", "Wasiliana nasi", "/contact")


def do_hours(r, req):
    rows = []
    for o in _offices():
        hours = o.operating_hours_list() if callable(getattr(o, "operating_hours_list", None)) else []
        if hours:
            rows.append(f"**{o.name}**\n" + "\n".join(f"- {h}" for h in hours))
    if rows:
        r.say("Opening hours:\n\n" + "\n\n".join(rows), "Saa za kazi:\n\n" + "\n\n".join(rows))
    else:
        r.say("Our office hours aren't listed here yet. Please call or WhatsApp us and we'll confirm.",
              "Saa zetu za kazi bado hazijaorodheshwa hapa. Tafadhali tupigie au tuandikie WhatsApp tukuthibitishie.")
    r.say("For an emergency at any time, make the area safe first. Ask me for safety advice if you need it.",
          "Kwa dharura wakati wowote, hakikisha eneo ni salama kwanza. Niulize ushauri wa usalama ukihitaji.")
    r.chip("Contact us", "Wasiliana nasi", "/contact")
    r.chip("Safety tips", "Ushauri wa usalama", "/safety")


def do_coverage(r, req):
    r.say("We work in **Kenya and Nigeria**. You can search for our technicians in every county in Kenya and every "
          "state in Nigeria, including the FCT. Who is available depends on where our technicians are based. If no one "
          "is near you, send a quote request and we'll arrange the work.",
          "Tunafanya kazi **Kenya na Nigeria**. Unaweza kutafuta mafundi wetu katika kila kaunti ya Kenya na kila jimbo "
          "la Nigeria, pamoja na FCT. Upatikanaji unategemea mahali mafundi wetu walipo. Kama hakuna aliye karibu nawe, "
          "tuma ombi la nukuu nasi tutapanga kazi.")
    r.chip("Find a technician", "Tafuta fundi", "/find")
    r.chip("Request a quote", "Omba nukuu", "/quote")


def do_pricing(r, req):
    r.say("We don't publish fixed prices, because every job is different. Tell us about the work and we'll send you a "
          "free, written quotation from Kelhonic. Bigger jobs may need a site visit first.\n"
          "Technicians never set or collect prices. You always receive a Kelhonic quotation and invoice, and you pay "
          "Kelhonic only.",
          "Hatuchapishi bei maalum, kwa sababu kila kazi ni tofauti. Tueleze kuhusu kazi nasi tutakutumia nukuu ya "
          "maandishi bila malipo kutoka Kelhonic. Kazi kubwa zinaweza kuhitaji ziara ya eneo kwanza.\n"
          "Mafundi hawapangi wala kupokea bei. Utapokea nukuu na ankara ya Kelhonic kila wakati, na utalipa Kelhonic pekee.")
    r.chip("Request a quote now", "Omba nukuu sasa", "/quote")
    r.chip("Use the quote form", "Tumia fomu ya nukuu", "/quoteform")


def do_pay(r, req):
    r.say("To pay an invoice online, open **Pay an invoice** and enter your invoice number and the email it was sent "
          "to. You'll go to a secure Paystack page. The payment options shown there depend on your country.\n"
          "**Always pay Kelhonic only**: through the invoice link or the account details printed on your invoice. "
          "Never send money to a technician's personal number or account.",
          "Kulipa ankara mtandaoni, fungua **Lipa ankara** na uweke nambari ya ankara na barua pepe iliyotumiwa. "
          "Utaenda kwenye ukurasa salama wa Paystack. Njia za malipo zinategemea nchi yako.\n"
          "**Lipa Kelhonic pekee**: kupitia kiungo cha ankara au maelezo ya akaunti kwenye ankara yako. Usitume pesa "
          "kwa nambari au akaunti binafsi ya fundi.")
    r.link("Pay an invoice", "Lipa ankara", url("pay_invoice", r.lang))
    r.chip("Check a receipt", "Thibitisha risiti", "/verify")
    r.chip("Report a payment problem", "Ripoti tatizo la malipo", "/report")


def do_report(r, req):
    r.say("Thank you for checking. **Kelhonic technicians must never ask you to pay them directly.** All payments go "
          "to Kelhonic, and you get an official receipt.\n"
          "If someone asked you to pay them personally, or you think you were cheated, please report it. Our "
          "management will follow up, and you won't be charged twice for genuine work.",
          "Asante kwa kuuliza. **Mafundi wa Kelhonic hawaruhusiwi kukuomba uwalipe moja kwa moja.** Malipo yote huenda "
          "kwa Kelhonic, nawe hupata risiti rasmi.\n"
          "Kama mtu alikuomba umlipe binafsi, au unadhani umetapeliwa, tafadhali ripoti. Uongozi wetu utafuatilia, na "
          "hutatozwa mara mbili kwa kazi halali.")
    r.link("Report a payment", "Ripoti malipo", url("network:report_payment", r.lang))
    if wa_url():
        r.link("WhatsApp us", "Tuandikie WhatsApp", wa_url("I want to report a payment problem"), "wa")
    r.chip("Check a receipt", "Thibitisha risiti", "/verify")


def do_careers(r, req):
    r.say("Open vacancies are on our Careers page, where you can apply online. If nothing fits right now, check back "
          "soon.",
          "Nafasi za kazi zilizo wazi ziko kwenye ukurasa wa Ajira, ambapo unaweza kutuma maombi mtandaoni. Kama hakuna "
          "inayokufaa sasa, angalia tena hivi karibuni.")
    r.link("Careers", "Ajira", url("careers:list", r.lang))


def do_join(r, req):
    r.say("Our Find a Technician network lists **Kelhonic employees only**, so customers always deal with the company. "
          "To join, apply for an open role on our Careers page or send us your details and trade.",
          "Mtandao wetu wa Tafuta Fundi unaorodhesha **wafanyakazi wa Kelhonic pekee**, ili wateja washughulike na "
          "kampuni kila wakati. Kujiunga, omba nafasi iliyo wazi kwenye ukurasa wa Ajira au tutumie maelezo yako na "
          "ujuzi wako.")
    r.link("Careers", "Ajira", url("careers:list", r.lang))
    r.chip("Send us a message", "Tutumie ujumbe", "/message")


def do_portal(r, req):
    r.say("Clients can sign in to the **Client portal** to see project progress, quotations, invoices and receipts, "
          "pay online and open support requests. New here? Register with the email you gave us.",
          "Wateja wanaweza kuingia kwenye **Lango la wateja** kuona maendeleo ya mradi, nukuu, ankara na risiti, kulipa "
          "mtandaoni na kufungua maombi ya msaada. Mgeni? Jisajili kwa barua pepe uliyotupa.")
    r.link("Sign in", "Ingia", url("portal:login", r.lang))
    r.link("Register", "Jisajili", url("portal:register", r.lang))


def do_human(r, req):
    s = site()
    r.say("Of course. Our team will be happy to help:", "Bila shaka. Timu yetu itafurahi kukusaidia:")
    if wa_url():
        r.link("Chat on WhatsApp", "Ongea WhatsApp", wa_url("Hello Kelhonic, I need help"), "wa")
    if s.primary_phone:
        r.link(f"Call {s.primary_phone}", f"Piga {s.primary_phone}", tel(s.primary_phone), "tel")
    if s.secondary_phone:
        r.link(f"Call {s.secondary_phone}", f"Piga {s.secondary_phone}", tel(s.secondary_phone), "tel")
    r.chip("Ask us to call you", "Omba tukupigie", "/callback")
    r.chip("Leave a message instead", "Acha ujumbe badala yake", "/message")


def do_projects(r, req):
    r.say("You can see examples of our work in the Projects gallery, filtered by service and country.",
          "Unaweza kuona mifano ya kazi zetu kwenye ukurasa wa Miradi, kwa huduma na nchi.")
    r.link("Projects", "Miradi", url("projects:list", r.lang))


def do_language(r, req, n):
    if "english" in n or "kiingereza" in n:
        r.lang = "en"
        r.say("Sure, I'll continue in English.")
    else:
        r.lang = "sw"
        r.say("Sawa, nitaendelea kwa Kiswahili.")
    main_chips(r)


def do_warranty(r, req):
    r.say("The terms for each job, including any warranty on workmanship and equipment, are written on your Kelhonic "
          "quotation, so you know them before work starts. Ask us if you'd like them explained.",
          "Masharti ya kila kazi, pamoja na dhamana yoyote ya ufundi na vifaa, huandikwa kwenye nukuu yako ya Kelhonic, "
          "ili uyajue kabla kazi haijaanza. Tuulize ukitaka yaelezwe.")
    r.link("Terms and conditions", "Masharti", url("website:terms", r.lang))
    r.chip("Talk to a person", "Ongea na mtu", "/human")


def do_emergency_help(r, req):
    r.say("If anyone is hurt or in danger, call emergency services first. " + safety.EMERGENCY_NUMBERS["en"],
          "Kama mtu ameumia au yuko hatarini, piga simu ya dharura kwanza. " + safety.EMERGENCY_NUMBERS["sw"])
    r.say("What is happening? Tap one for immediate safety steps, or call us.",
          "Nini kinaendelea? Gusa moja kwa hatua za usalama mara moja, au utupigie.")
    for key in ("shock", "fire", "sparks", "flood", "power_line", "gas"):
        _, en, sw, *_ = safety.TOPICS[key]
        r.chip(en, sw, f"/safety:{key}")
    s = site()
    if s.primary_phone:
        r.link(f"Call {s.primary_phone}", f"Piga {s.primary_phone}", tel(s.primary_phone), "tel")
    if wa_url():
        r.link("WhatsApp us", "Tuandikie WhatsApp", wa_url("URGENT: I need help"), "wa")


def do_safety_menu(r, req):
    r.say("Choose a topic for practical safety advice. If anyone is in danger right now, call emergency services first. "
          + safety.EMERGENCY_NUMBERS["en"],
          "Chagua mada upate ushauri wa usalama. Kama mtu yuko hatarini sasa hivi, piga simu ya dharura kwanza. "
          + safety.EMERGENCY_NUMBERS["sw"])
    for key in safety.SAFETY_MENU[:8]:
        _, en, sw, *_ = safety.TOPICS[key]
        r.chip(en, sw, f"/safety:{key}")
    r.link("Safety articles", "Makala za usalama", url("blog:list", r.lang, query={"category": "safety"}))


def do_safety_topic(r, req, key):
    topic = safety.TOPICS.get(key)
    if not topic:
        return do_safety_menu(r, req)
    emergency, title_en, title_sw, _kw, text_en, text_sw = topic
    r.topic = f"safety:{key}"
    if emergency:
        r.say(safety.EMERGENCY_NUMBERS["en"], safety.EMERGENCY_NUMBERS["sw"])
    r.say(text_en, text_sw)
    s = site()
    if key in ("sparks", "tripping", "overload", "water_electric", "storm", "solar", "generator", "shock", "fire"):
        r.chip("Get an electrician", "Pata fundi umeme", "/find:electrician")
    if key in ("flood", "sewage"):
        r.chip("Get a plumber", "Pata fundi bomba", "/find:plumber")
        r.chip("Request a quote", "Omba nukuu", "/quote")
    if key == "hiring":
        r.chip("Check a receipt", "Thibitisha risiti", "/verify")
        r.chip("Report a payment", "Ripoti malipo", "/report")
    if emergency and s.primary_phone:
        r.link(f"Call Kelhonic {s.primary_phone}", f"Piga Kelhonic {s.primary_phone}", tel(s.primary_phone), "tel")
    r.chip("More safety tips", "Ushauri zaidi", "/safety")


# --------------------------------------------------------------------------- FAQ and article search

def _overlap(words, text):
    t = toks(norm(text)) - STOPWORDS
    if not words or not t:
        return 0.0
    common = sum(1 for w in words if w in t or _close(w, t))
    return common / (len(words) ** 0.5 * len(t) ** 0.35)


def search_faq(r, n):
    from apps.website.models import FAQ
    words = [w for w in toks(n) - STOPWORDS if len(w) > 2]
    if not words:
        return False
    best, best_score = None, 0.0
    for f in FAQ.objects.filter(is_published=True):
        q = (f.question_sw or f.question) if r.lang == "sw" else f.question
        sc = _overlap(words, q) * 2 + _overlap(words, f.answer) * 0.6
        if sc > best_score:
            best, best_score = f, sc
    if best and best_score >= 0.9:
        q = (best.question_sw or best.question) if r.lang == "sw" else best.question
        a = (best.answer_sw or best.answer) if r.lang == "sw" else best.answer
        r.say(f"**{q}**\n{a}")
        r.link("More FAQs", "Maswali zaidi", url("website:faq", r.lang))
        r.topic = "faq"
        return True
    return False


def search_articles(r, n):
    try:
        from apps.blog.models import Post
        qs = Post.objects.live()
    except Exception:  # pragma: no cover - blog app missing
        return False
    words = [w for w in toks(n) - STOPWORDS if len(w) > 3]
    if not words:
        return False
    scored = sorted(((_overlap(words, f"{p.title} {p.excerpt}"), p) for p in qs[:200]), key=lambda x: -x[0])
    hits = [p for s, p in scored[:3] if s >= 0.9]
    if not hits:
        return False
    r.say("These articles may help:", "Makala hizi zinaweza kusaidia:")
    for p in hits:
        r.link(p.title, p.title, url("blog:detail", r.lang, p.slug))
    r.topic = "article"
    return True


# --------------------------------------------------------------------------- flows (tasks)

def start(state, flow, step, **data):
    state.clear()
    state.update({"flow": flow, "step": step, "data": data})


def cancel_hint(r):
    r.chip("Cancel", "Ghairi", "/cancel")


# ---- find a technician

def flow_find_start(r, req, state, trade=""):
    r.topic = "task:find"
    if trade not in ("electrician", "plumber"):
        start(state, "find", "trade")
        r.say("Sure. Do you need an electrician or a plumber?", "Sawa. Unahitaji fundi umeme au fundi bomba?")
        r.chip("Electrician", "Fundi umeme", "/trade:electrician")
        r.chip("Plumber", "Fundi bomba", "/trade:plumber")
        cancel_hint(r)
        return
    start(state, "find", "place", trade=trade)
    _ask_place(r, trade)


def _ask_place(r, trade):
    who = {"electrician": ("an electrician", "fundi umeme"), "plumber": ("a plumber", "fundi bomba")}[trade]
    r.say(f"Where do you need {who[0]}? Type your town, estate or county (for example Kitengela, Maralal or Ikeja), "
          "or share your location.",
          f"Unamhitaji {who[1]} wapi? Andika mji, mtaa au kaunti yako (mfano Kitengela, Maralal au Ikeja), au shiriki "
          "mahali ulipo.")
    r.chip("Use my location", "Tumia mahali nilipo", "/gps")
    cancel_hint(r)
    r.ask("text", "Town or area", "Mji au eneo")


def _resolve_place(text):
    from apps.network.models import Region, Town
    q = text.strip()[:80]
    if not q:
        return None, None
    town = (Town.objects.select_related("region__country").filter(name__iexact=q).first()
            or Town.objects.select_related("region__country").filter(name__istartswith=q).order_by("is_neighbourhood", "name").first()
            or Town.objects.select_related("region__country").filter(name__icontains=q).order_by("is_neighbourhood", "name").first())
    if town:
        return town, None
    region = (Region.objects.select_related("country").filter(name__iexact=q).first()
              or Region.objects.select_related("country").filter(name__icontains=q).first())
    if region:
        return None, region
    # last chance: a known town name inside a longer sentence ("I'm in Nakuru town")
    words = [w for w in re.findall(r"[A-Za-z]{4,}", q)]
    for w in words:
        town = Town.objects.select_related("region__country").filter(name__iexact=w).first()
        if town:
            return town, None
        region = Region.objects.select_related("country").filter(name__iexact=w).first()
        if region:
            return None, region
    return None, None


def flow_find_step(r, req, state, text, cmd):
    data = state["data"]
    if state["step"] == "trade":
        trade = cmd.split(":", 1)[1] if cmd.startswith("/trade:") else trade_of(norm(text), toks(norm(text)))
        if trade not in ("electrician", "plumber"):
            r.say("Please choose electrician or plumber.", "Tafadhali chagua fundi umeme au fundi bomba.")
            r.chip("Electrician", "Fundi umeme", "/trade:electrician")
            r.chip("Plumber", "Fundi bomba", "/trade:plumber")
            cancel_hint(r)
            return
        data["trade"] = trade
        state["step"] = "place"
        _ask_place(r, trade)
        return

    # step: place
    from apps.network import services as net
    from apps.core.models import WebsiteSetting
    trade = data.get("trade", "electrician")
    point, label, query, country = None, "", {"trade": trade}, None
    if cmd.startswith("/gps:"):
        try:
            lat, lng = (float(x) for x in cmd[5:].split(",", 1))
            if -90 <= lat <= 90 and -180 <= lng <= 180:
                point, label = (lat, lng), r.t("your location", "mahali ulipo")
                query.update({"lat": f"{lat:.4f}", "lng": f"{lng:.4f}"})
        except ValueError:
            pass
        r.sensitive = True
    else:
        town, region = _resolve_place(text)
        if town:
            point, label, country = town.point, f"{town.name}, {town.region.name}", town.region.country
            query.update({"town": town.pk, "country": country.code})
        elif region:
            point, label, country = (float(region.latitude), float(region.longitude)), region.name, region.country
            query.update({"region": region.pk, "country": country.code})
    if not point:
        r.answered = False
        r.say("I couldn't find that place. Try a nearby bigger town or your county or state name.",
              "Sikupata mahali hapo. Jaribu mji mkubwa ulio karibu au jina la kaunti au jimbo lako.")
        r.chip("Use my location", "Tumia mahali nilipo", "/gps")
        cancel_hint(r)
        r.ask("text", "Town or area", "Mji au eneo")
        return

    radius = min(50, WebsiteSetting.load().max_search_radius_km or 50)
    query["radius"] = radius
    results = net.search(profession=trade, point=point, radius_km=radius, country=country)
    state.clear()
    map_link = url("network:find", r.lang, query=query)
    trade_en, trade_sw = ("electricians", "mafundi umeme") if trade == "electrician" else ("plumbers", "mafundi bomba")
    if not results:
        r.say(f"No Kelhonic {trade_en} are listed within {radius} km of {label} yet. We can still arrange the job: "
              "send a quote request or contact us.",
              f"Bado hakuna {trade_sw} wa Kelhonic walioorodheshwa ndani ya km {radius} kutoka {label}. Bado tunaweza "
              "kupanga kazi: tuma ombi la nukuu au wasiliana nasi.")
        r.chip("Request a quote", "Omba nukuu", "/quote")
        r.chip("Talk to a person", "Ongea na mtu", "/human")
        return
    status_txt = {"available": ("Available now", "Yupo sasa"), "busy": ("Busy", "Ana kazi"), "offline": ("Offline", "Hayupo mtandaoni")}
    avail = sum(1 for x in results if x["status"] == "available")
    lines = []
    for x in results[:3]:
        p = x["pro"]
        st = status_txt[x["status"]][1 if r.lang == "sw" else 0]
        dist = f" · {x['distance']} km" if x["distance"] is not None else ""
        lines.append(f"- **{p.display_name}**: {p.get_profession_display()} · {st}{dist}")
    r.say(f"I found {len(results)} {trade_en} near {label} ({avail} available now):\n" + "\n".join(lines),
          f"Nimepata {trade_sw} {len(results)} karibu na {label} ({avail} wapo sasa):\n" + "\n".join(lines))
    for x in results[:3]:
        r.link(x["pro"].display_name, x["pro"].display_name, url("network:profile", r.lang, x["pro"].slug))
    r.link("See all on the map", "Ona wote kwenye ramani", map_link)
    r.say("Call or WhatsApp them from their profile. Remember: you will get a Kelhonic invoice, and you pay Kelhonic "
          "only, never the technician.",
          "Wapigie au waandikie WhatsApp kutoka kwenye wasifu wao. Kumbuka: utapokea ankara ya Kelhonic, na utalipa "
          "Kelhonic pekee, si fundi.")


# ---- quote request

QUOTE_STEPS = ["service", "name", "phone", "email", "country", "county", "city", "ptype", "description", "consent"]


def flow_quote_start(r, req, state, slug=""):
    r.topic = "task:quote"
    svcs = _services()
    svc = next((s for s in svcs if s.slug == slug), None)
    if svc:
        start(state, "quote", "name", service=svc.pk, service_name=svc.name)
        r.say(f"Great, let's request a quote for **{_svc_name(svc, r.lang)}**. It takes about a minute and you can "
              "type cancel at any time.",
              f"Vizuri, tuombe nukuu ya **{_svc_name(svc, r.lang)}**. Inachukua dakika moja na unaweza kuandika ghairi "
              "wakati wowote.")
        return _quote_prompt(r, state)
    start(state, "quote", "service")
    r.say("Great, I'll take your quote request. It takes about a minute and you can type cancel at any time.",
          "Vizuri, nitapokea ombi lako la nukuu. Inachukua dakika moja na unaweza kuandika ghairi wakati wowote.")
    _quote_prompt(r, state)


def _quote_prompt(r, state):
    step = state["step"]
    data = state["data"]
    if step == "service":
        r.say("Which service do you need?", "Unahitaji huduma gani?")
        for s in _services()[:6]:
            short = (s.short_title_sw or s.short_title) if r.lang == "sw" else s.short_title
            r.chip(short, short, f"/svc:{s.slug}")
    elif step == "name":
        r.say("What is your full name?", "Jina lako kamili ni nani?")
        r.ask("text", "Full name", "Jina kamili")
    elif step == "phone":
        r.say("Your phone number (with country code if you have it)?", "Nambari yako ya simu (pamoja na msimbo wa nchi ukiwa nao)?")
        r.ask("tel", "e.g. +254 7XX XXX XXX", "mfano +254 7XX XXX XXX")
    elif step == "email":
        r.say("Your email address? We'll send your reference number there.",
              "Barua pepe yako? Tutakutumia nambari ya kumbukumbu huko.")
        r.ask("email", "you@example.com", "wewe@mfano.com")
    elif step == "country":
        r.say("Which country is the job in?", "Kazi iko nchi gani?")
        r.chip("Kenya", "Kenya", "/country:KE")
        r.chip("Nigeria", "Nigeria", "/country:NG")
    elif step == "county":
        if data.get("country") == "NG":
            r.say("Which state?", "Jimbo gani?")
            r.ask("text", "e.g. Lagos", "mfano Lagos")
        else:
            r.say("Which county?", "Kaunti gani?")
            r.ask("text", "e.g. Nairobi, Samburu", "mfano Nairobi, Samburu")
    elif step == "city":
        r.say("Which town or area exactly?", "Mji au eneo gani hasa?")
        from apps.network.models import Town
        if data.get("region_id"):
            for t in Town.objects.filter(region_id=data["region_id"], is_neighbourhood=False).order_by("name")[:6]:
                r.chip(t.name, t.name, t.name)
        r.ask("text", "Town, estate or road", "Mji, mtaa au barabara")
    elif step == "ptype":
        r.say("What type of property is it?", "Ni aina gani ya jengo?")
        for code, en, sw in (("residential", "Home", "Nyumba"), ("commercial", "Business", "Biashara"),
                             ("industrial", "Industrial", "Kiwanda"), ("institutional", "School / hospital / church", "Shule / hospitali / kanisa"),
                             ("government", "Government", "Serikali"), ("other", "Other", "Nyingine")):
            r.chip(en, sw, f"/type:{code}")
    elif step == "description":
        r.say("Briefly describe the work you need (what, where in the building, and anything urgent).",
              "Eleza kwa ufupi kazi unayohitaji (nini, wapi kwenye jengo, na kama kuna dharura).")
        r.ask("textarea", "Describe the job", "Eleza kazi")
    elif step == "consent":
        d = state["data"]
        summary = (f"- Service: {d.get('service_name')}\n- Name: {d.get('name')}\n- Phone: {d.get('phone')}\n"
                   f"- Email: {d.get('email')}\n- Location: {d.get('city')}, {d.get('county')}\n"
                   f"- Work: {d.get('description', '')[:160]}")
        r.say("Please check your request:\n" + summary + "\n\nMay Kelhonic use these details to contact you about this "
              "quote, as described in our privacy policy?",
              "Tafadhali hakiki ombi lako:\n" + summary.replace("Service", "Huduma").replace("Name", "Jina")
              .replace("Phone", "Simu").replace("Email", "Barua pepe").replace("Location", "Mahali").replace("Work", "Kazi")
              + "\n\nJe, Kelhonic itumie maelezo haya kuwasiliana nawe kuhusu nukuu hii, kama ilivyoelezwa kwenye sera "
              "yetu ya faragha?")
        r.link("Privacy policy", "Sera ya faragha", url("website:privacy", r.lang))
        r.chip("Yes, send it", "Ndiyo, tuma", "/yes")
        r.chip("No, cancel", "Hapana, ghairi", "/no")
        return
    cancel_hint(r)


def _next(state):
    i = QUOTE_STEPS.index(state["step"])
    state["step"] = QUOTE_STEPS[i + 1]


def flow_quote_step(r, req, state, text, cmd):
    data, step = state["data"], state["step"]
    raw = text.strip()
    r.sensitive = step in ("name", "phone", "email", "county", "city", "description")
    err = None
    if step == "service":
        svcs = _services()
        svc = None
        if cmd.startswith("/svc:"):
            svc = next((s for s in svcs if s.slug == cmd[5:]), None)
        else:
            n = norm(raw)
            line = service_line(n, toks(n))
            if not line:
                t = trade_of(n, toks(n))
                line = {"plumber": "plumbing", "electrician": "electrical"}.get(t, "")
            svc = next((s for s in svcs if s.line == line), None)
        if not svc:
            err = r.t("Please choose one of the services.", "Tafadhali chagua mojawapo ya huduma.")
        else:
            data.update(service=svc.pk, service_name=svc.name)
    elif step == "name":
        if not (2 <= len(raw) <= 150) or raw.startswith("/"):
            err = r.t("Please type your full name.", "Tafadhali andika jina lako kamili.")
        else:
            data["name"] = raw
    elif step == "phone":
        digits = re.sub(r"\D", "", raw)
        if not re.fullmatch(r"\+?[\d\s()-]{9,22}", raw) or not 9 <= len(digits) <= 15:
            err = r.t("That doesn't look like a phone number. Please try again, e.g. +254 712 345 678.",
                      "Hiyo haionekani kama nambari ya simu. Jaribu tena, mfano +254 712 345 678.")
        else:
            data["phone"] = raw[:30]
    elif step == "email":
        try:
            validate_email(raw)
            data["email"] = raw[:254]
        except ValidationError:
            err = r.t("Please enter a valid email address.", "Tafadhali weka barua pepe sahihi.")
    elif step == "country":
        code = cmd.split(":", 1)[1] if cmd.startswith("/country:") else ("NG" if "nigeria" in norm(raw) else "KE" if "kenya" in norm(raw) else "")
        if code not in ("KE", "NG"):
            err = r.t("Please choose Kenya or Nigeria.", "Tafadhali chagua Kenya au Nigeria.")
        else:
            data["country"] = code
    elif step == "county":
        from apps.network.models import Region
        if not 2 <= len(raw) <= 100:
            err = r.t("Please type the county or state.", "Tafadhali andika kaunti au jimbo.")
        else:
            reg = (Region.objects.filter(country__code=data.get("country"), name__iexact=raw).first()
                   or Region.objects.filter(country__code=data.get("country"), name__icontains=raw).first())
            data["county"] = reg.name if reg else raw
            data["region_id"] = reg.pk if reg else None
    elif step == "city":
        if not 2 <= len(raw) <= 100 or raw.startswith("/"):
            err = r.t("Please type the town or area.", "Tafadhali andika mji au eneo.")
        else:
            data["city"] = raw
    elif step == "ptype":
        code = cmd.split(":", 1)[1] if cmd.startswith("/type:") else ""
        if not code:
            n = norm(raw)
            for c, words in (("residential", ["home", "house", "residential", "apartment", "nyumba"]),
                             ("commercial", ["business", "shop", "office", "commercial", "hotel", "biashara", "duka"]),
                             ("industrial", ["factory", "industrial", "warehouse", "kiwanda"]),
                             ("institutional", ["school", "hospital", "church", "mosque", "institution", "shule", "hospitali", "kanisa"]),
                             ("government", ["government", "county", "serikali"])):
                if any(w in toks(n) for w in words):
                    code = c
                    break
        from apps.enquiries.models import Enquiry
        if code not in Enquiry.ProjectType.values:
            code = "other" if raw and not cmd else ""
        if not code:
            err = r.t("Please choose the property type.", "Tafadhali chagua aina ya jengo.")
        else:
            data["ptype"] = code
    elif step == "description":
        if len(raw) < 10:
            err = r.t("Please give a little more detail (at least a short sentence).",
                      "Tafadhali toa maelezo zaidi kidogo (angalau sentensi fupi).")
        else:
            data["description"] = raw[:2000]
    elif step == "consent":
        n = norm(raw)
        yes = cmd == "/yes" or n in YES
        no = cmd == "/no" or n in NO
        if no:
            state.clear()
            r.say("No problem. I haven't sent anything. You can start again any time.",
                  "Sawa. Sijatuma chochote. Unaweza kuanza tena wakati wowote.")
            main_chips(r)
            return
        if not yes:
            err = r.t("Please answer yes or no.", "Tafadhali jibu ndiyo au hapana.")
        else:
            return _quote_submit(r, req, state)
    if err:
        r.answered = False
        r.say(err)
        return _quote_prompt(r, state)
    _next(state)
    _quote_prompt(r, state)


def _quote_submit(r, req, state):
    from apps.core.utils import get_client_ip, is_rate_limited
    from apps.enquiries.models import Enquiry
    from apps.enquiries.services import _after_submit
    from apps.services.models import ServiceCategory

    d = state["data"]
    state.clear()
    if is_rate_limited(req, "enquiry"):
        r.say("Too many requests have come from your network. Please try again later, or contact us directly.",
              "Maombi mengi yametoka kwenye mtandao wako. Tafadhali jaribu tena baadaye, au wasiliana nasi moja kwa moja.")
        r.chip("Talk to a person", "Ongea na mtu", "/human")
        return
    svc = ServiceCategory.objects.filter(pk=d.get("service")).first()
    if not svc:
        r.say("Sorry, something went wrong. Please use the quote form.", "Samahani, kuna tatizo. Tafadhali tumia fomu ya nukuu.")
        r.link("Quote form", "Fomu ya nukuu", url("enquiries:request", r.lang))
        return
    enquiry = Enquiry.objects.create(
        full_name=d["name"], email=d["email"], phone=d["phone"], country=d["country"], county_state=d["county"][:100],
        city=d["city"][:100], project_location=f"{d['city']}, {d['county']}"[:255], project_type=d["ptype"],
        service=svc, description=d["description"], preferred_contact_method=Enquiry.ContactMethod.PHONE,
        consent_given=True, consent_at=timezone.now(), source=Enquiry.Source.CHAT,
        ip_address=get_client_ip(req) or None, user_agent=req.META.get("HTTP_USER_AGENT", "")[:300],
    )
    transaction.on_commit(lambda: _after_submit(enquiry.pk))
    r.topic = "task:quote_sent"
    r.say(f"Thank you, {d['name'].split()[0]}! Your request has been sent. Your reference is **{enquiry.reference}**. "
          "Our team will contact you soon, and we've emailed you a confirmation.",
          f"Asante, {d['name'].split()[0]}! Ombi lako limetumwa. Nambari ya kumbukumbu ni **{enquiry.reference}**. "
          "Timu yetu itawasiliana nawe hivi karibuni, na tumekutumia uthibitisho kwa barua pepe.")
    r.chip("Safety tips", "Ushauri wa usalama", "/safety")
    r.chip("Anything else", "Kitu kingine", "/menu")


# ---- receipt check

def flow_verify_start(r, req, state):
    r.topic = "task:verify"
    start(state, "verify", "ref")
    r.say("I can check whether a Kelhonic receipt is genuine. What is the receipt number? It's printed on the receipt, "
          "for example PAY-2026-00012.",
          "Ninaweza kuthibitisha kama risiti ya Kelhonic ni halali. Nambari ya risiti ni ipi? Imechapishwa kwenye risiti, "
          "mfano PAY-2026-00012.")
    r.ask("text", "Receipt number", "Nambari ya risiti")
    cancel_hint(r)


def flow_verify_step(r, req, state, text, cmd):
    from apps.core.utils import get_client_ip, is_rate_limited
    from apps.finance.services import verify_receipt
    data = state["data"]
    if state["step"] == "ref":
        ref = re.sub(r"[^A-Za-z0-9-]", "", text.strip())[:60]
        if len(ref) < 4:
            r.say("Please type the receipt number exactly as printed.", "Tafadhali andika nambari ya risiti kama ilivyochapishwa.")
            r.ask("text", "Receipt number", "Nambari ya risiti")
            cancel_hint(r)
            return
        data["ref"] = ref
        state["step"] = "amount"
        r.say("And the amount shown on the receipt? (numbers only, or tap Skip)",
              "Na kiasi kilichoonyeshwa kwenye risiti? (nambari pekee, au gusa Ruka)")
        r.chip("Skip", "Ruka", "/skip")
        r.ask("text", "e.g. 15000", "mfano 15000")
        return
    amount = None
    if cmd != "/skip" and norm(text) not in SKIP:
        amount = re.sub(r"[^\d.]", "", text.replace(",", ""))[:20] or None
    ref = data["ref"]
    state.clear()
    if is_rate_limited(req, "receipt_check"):
        r.say("Too many checks from your network. Please try again later.", "Ukaguzi mwingi kutoka kwa mtandao wako. Jaribu tena baadaye.")
        return
    genuine, payment, reason = verify_receipt(ref, amount, ip=get_client_ip(req))
    r.topic = "task:verify_done"
    if genuine:
        cur = getattr(payment.currency, "code", "")
        r.say(f"✅ **Genuine.** Receipt {payment.reference} is a real Kelhonic receipt for {cur} {payment.amount:,.2f}, "
              f"dated {payment.payment_date:%d %b %Y}.",
              f"✅ **Halali.** Risiti {payment.reference} ni risiti halisi ya Kelhonic ya {cur} {payment.amount:,.2f}, "
              f"ya tarehe {payment.payment_date:%d %b %Y}.")
    elif reason == "amount_mismatch":
        r.say("⚠️ **The amount does not match our records** for that receipt number. The receipt may have been changed. "
              "Please don't rely on it, and contact us so we can confirm.",
              "⚠️ **Kiasi hakilingani na rekodi zetu** kwa nambari hiyo ya risiti. Huenda risiti imebadilishwa. Usiitegemee, "
              "na wasiliana nasi tuthibitishe.")
        r.chip("Report a payment problem", "Ripoti tatizo la malipo", "/report")
    else:
        r.say("❌ **We could not find that receipt number.** Check you typed it correctly. If it still fails, the receipt "
              "may not be from Kelhonic. Please contact us before paying anything more.",
              "❌ **Hatukupata nambari hiyo ya risiti.** Hakikisha umeiandika sahihi. Ikishindikana tena, huenda risiti si ya "
              "Kelhonic. Tafadhali wasiliana nasi kabla ya kulipa chochote zaidi.")
        r.chip("Try another number", "Jaribu nambari nyingine", "/verify")
        r.chip("Report a payment problem", "Ripoti tatizo la malipo", "/report")
    r.link("Open the Verify page", "Fungua ukurasa wa Thibitisha", url("network:verify", r.lang, query={"ref": ref}))


# ---- leave a message

MSG_STEPS = ["name", "email", "phone", "country", "message", "consent"]


def flow_message_start(r, req, state):
    r.topic = "task:message"
    start(state, "message", "name")
    r.say("I'll pass a message to our team. What is your name?", "Nitapeleka ujumbe kwa timu yetu. Jina lako ni nani?")
    r.ask("text", "Your name", "Jina lako")
    cancel_hint(r)


def _msg_prompt(r, state):
    step = state["step"]
    if step == "email":
        r.say("Your email address?", "Barua pepe yako?")
        r.ask("email", "you@example.com", "wewe@mfano.com")
    elif step == "phone":
        r.say("A phone number for a call back? (or tap Skip)", "Nambari ya simu ya kukupigia? (au gusa Ruka)")
        r.chip("Skip", "Ruka", "/skip")
        r.ask("tel", "Phone number", "Nambari ya simu")
    elif step == "country":
        r.say("Where are you?", "Uko wapi?")
        r.chip("Kenya", "Kenya", "/country:KE")
        r.chip("Nigeria", "Nigeria", "/country:NG")
        r.chip("Other", "Kwingine", "/country:OT")
    elif step == "message":
        r.say("What is your message?", "Ujumbe wako ni upi?")
        r.ask("textarea", "Your message", "Ujumbe wako")
    elif step == "consent":
        r.say("May Kelhonic use these details to reply to you, as described in our privacy policy?",
              "Je, Kelhonic itumie maelezo haya kukujibu, kama ilivyoelezwa kwenye sera yetu ya faragha?")
        r.link("Privacy policy", "Sera ya faragha", url("website:privacy", r.lang))
        r.chip("Yes, send it", "Ndiyo, tuma", "/yes")
        r.chip("No, cancel", "Hapana, ghairi", "/no")
        return
    cancel_hint(r)


def flow_message_step(r, req, state, text, cmd):
    data, step, raw = state["data"], state["step"], text.strip()
    r.sensitive = step in ("name", "email", "phone", "message")
    err = None
    if step == "name":
        if not 2 <= len(raw) <= 150 or raw.startswith("/"):
            err = r.t("Please type your name.", "Tafadhali andika jina lako.")
        else:
            data["name"] = raw
    elif step == "email":
        try:
            validate_email(raw)
            data["email"] = raw[:254]
        except ValidationError:
            err = r.t("Please enter a valid email address.", "Tafadhali weka barua pepe sahihi.")
    elif step == "phone":
        if cmd == "/skip" or norm(raw) in SKIP:
            data["phone"] = ""
        else:
            digits = re.sub(r"\D", "", raw)
            if not 9 <= len(digits) <= 15:
                err = r.t("Please enter a valid phone number or tap Skip.", "Tafadhali weka nambari sahihi au gusa Ruka.")
            else:
                data["phone"] = raw[:30]
    elif step == "country":
        code = cmd.split(":", 1)[1] if cmd.startswith("/country:") else ("NG" if "nigeria" in norm(raw) else "KE" if "kenya" in norm(raw) else "OT")
        data["country"] = code if code in ("KE", "NG", "OT") else "OT"
    elif step == "message":
        if len(raw) < 5:
            err = r.t("Please type your message.", "Tafadhali andika ujumbe wako.")
        else:
            data["message"] = raw[:3000]
    elif step == "consent":
        n = norm(raw)
        if cmd == "/no" or n in NO:
            state.clear()
            r.say("No problem. I haven't sent anything.", "Sawa. Sijatuma chochote.")
            main_chips(r)
            return
        if not (cmd == "/yes" or n in YES):
            err = r.t("Please answer yes or no.", "Tafadhali jibu ndiyo au hapana.")
        else:
            return _message_submit(r, req, state)
    if err:
        r.answered = False
        r.say(err)
        return _msg_prompt(r, state)
    state["step"] = MSG_STEPS[MSG_STEPS.index(step) + 1]
    _msg_prompt(r, state)


def _message_submit(r, req, state):
    from apps.accounts.models import Role
    from apps.core.utils import get_client_ip, is_rate_limited, send_templated_email
    from apps.notifications.models import Notification
    from apps.notifications.services import notify_roles
    from apps.website.models import ContactMessage

    d = state["data"]
    state.clear()
    if is_rate_limited(req, "contact"):
        r.say("Too many messages from your network. Please try again later, or call us.",
              "Ujumbe mwingi kutoka kwa mtandao wako. Jaribu tena baadaye, au tupigie.")
        return
    msg = ContactMessage.objects.create(
        full_name=d["name"], email=d["email"], phone=d.get("phone", ""), country=d.get("country", "OT"),
        subject="Message from the website chat assistant", message=d["message"], consent_given=True,
        ip_address=get_client_ip(req) or None,
    )

    def _after():
        notify_roles([Role.SALES], category=Notification.Category.CONTACT,
                     title=f"Chat message from {msg.full_name}"[:200], message=f"From {msg.full_name} <{msg.email}>",
                     link="/dashboard/content/messages/")
        s = site()
        if s.notification_email_list:
            send_templated_email("[Chat] Message from the website", "emails/contact_staff_alert.html", {"msg": msg},
                                 s.notification_email_list, reply_to=[msg.email])

    transaction.on_commit(_after)
    r.topic = "task:message_sent"
    r.say("Thank you! Your message has reached our team and we'll reply as soon as we can.",
          "Asante! Ujumbe wako umefika kwa timu yetu na tutakujibu haraka iwezekanavyo.")
    r.chip("Anything else", "Kitu kingine", "/menu")


# ---- request a call back

CB_STEPS = ["name", "phone", "topic", "when", "consent"]


def flow_callback_start(r, req, state):
    r.topic = "task:callback"
    start(state, "callback", "name")
    r.say("Sure, one of our advisors will call you. What is your name?",
          "Sawa, mmoja wa washauri wetu atakupigia. Jina lako ni nani?")
    r.ask("text", "Your name", "Jina lako")
    cancel_hint(r)


def _cb_prompt(r, state):
    step = state["step"]
    if step == "name":
        r.say("What is your name?", "Jina lako ni nani?")
        r.ask("text", "Your name", "Jina lako")
    elif step == "phone":
        r.say("Which number should we call?", "Tukupigie kwa nambari gani?")
        r.ask("tel", "e.g. +254 7XX XXX XXX", "mfano +254 7XX XXX XXX")
    elif step == "topic":
        r.say("What is it about?", "Ni kuhusu nini?")
        for code, en, sw in (("quote", "A quote", "Nukuu"), ("repair", "A fault or repair", "Hitilafu au matengenezo"),
                             ("technician", "Booking a technician", "Kumpata fundi"), ("payment", "An invoice or payment", "Ankara au malipo"),
                             ("project", "An ongoing project", "Mradi unaoendelea"), ("complaint", "A complaint", "Malalamiko"),
                             ("other", "Something else", "Kitu kingine")):
            r.chip(en, sw, f"/topic:{code}")
    elif step == "when":
        r.say("When is best to call?", "Ni wakati gani mzuri kukupigia?")
        r.chip("As soon as possible", "Haraka iwezekanavyo", "/when:asap")
        r.chip("Morning", "Asubuhi", "/when:morning")
        r.chip("Afternoon", "Mchana", "/when:afternoon")
    elif step == "consent":
        d = state["data"]
        r.say(f"We'll call **{d.get('name')}** on **{d.get('phone')}**. May Kelhonic call you about this, as described in our "
              "privacy policy?",
              f"Tutampigia **{d.get('name')}** kwa **{d.get('phone')}**. Je, Kelhonic ikupigie kuhusu hili, kama ilivyoelezwa "
              "kwenye sera yetu ya faragha?")
        r.link("Privacy policy", "Sera ya faragha", url("website:privacy", r.lang))
        r.chip("Yes, call me", "Ndiyo, nipigie", "/yes")
        r.chip("No, cancel", "Hapana, ghairi", "/no")
        return
    cancel_hint(r)


def flow_callback_step(r, req, state, text, cmd):
    data, step, raw = state["data"], state["step"], text.strip()
    r.sensitive = step in ("name", "phone")
    err = None
    if step == "name":
        if not 2 <= len(raw) <= 150 or raw.startswith("/"):
            err = r.t("Please type your name.", "Tafadhali andika jina lako.")
        else:
            data["name"] = raw
    elif step == "phone":
        from apps.callcenter.services import valid_phone
        if not valid_phone(raw):
            err = r.t("That doesn't look like a phone number. Please try again, e.g. +254 712 345 678.",
                      "Hiyo haionekani kama nambari ya simu. Jaribu tena, mfano +254 712 345 678.")
        else:
            data["phone"] = raw[:30]
            data["country"] = "NG" if re.sub(r"\D", "", raw).startswith("234") else "KE"
    elif step == "topic":
        from apps.callcenter.models import CallbackRequest
        code = cmd.split(":", 1)[1] if cmd.startswith("/topic:") else ""
        if not code:
            n = norm(raw)
            t = trade_of(n, toks(n))
            code = ("quote" if score(n, toks(n), INTENTS["quote"]) else "payment" if score(n, toks(n), INTENTS["pay"])
                    else "complaint" if any(w in toks(n) for w in ("complaint", "complain", "malalamiko")) else
                    "repair" if t else "other")
        data["topic"] = code if code in CallbackRequest.Topic.values else "other"
        if not cmd and raw:
            data["note"] = raw[:500]
    elif step == "when":
        code = cmd.split(":", 1)[1] if cmd.startswith("/when:") else ""
        if not code:
            n = norm(raw)
            code = "morning" if ("morning" in n or "asubuhi" in n) else "afternoon" if ("afternoon" in n or "mchana" in n) else "asap"
        data["when"] = code if code in ("asap", "morning", "afternoon") else "asap"
    elif step == "consent":
        n = norm(raw)
        if cmd == "/no" or n in NO:
            state.clear()
            r.say("No problem. I haven't sent anything.", "Sawa. Sijatuma chochote.")
            main_chips(r)
            return
        if not (cmd == "/yes" or n in YES):
            err = r.t("Please answer yes or no.", "Tafadhali jibu ndiyo au hapana.")
        else:
            return _callback_submit(r, req, state)
    if err:
        r.answered = False
        r.say(err)
        return _cb_prompt(r, state)
    state["step"] = CB_STEPS[CB_STEPS.index(step) + 1]
    _cb_prompt(r, state)


def _callback_submit(r, req, state):
    from apps.callcenter import hours
    from apps.callcenter.services import create_request
    from apps.core.utils import get_client_ip, is_rate_limited

    d = state["data"]
    state.clear()
    if is_rate_limited(req, "callback"):
        r.say("Too many requests from your network. Please try again later, or call us.",
              "Maombi mengi kutoka kwa mtandao wako. Jaribu tena baadaye, au tupigie.")
        r.chip("Talk to a person", "Ongea na mtu", "/human")
        return
    cb, created = create_request(full_name=d["name"], phone=d["phone"], country=d.get("country", "KE"),
                                 topic=d.get("topic", "other"), preferred_time=d.get("when", "asap"),
                                 message=d.get("note", ""), language=r.lang, source="chat", ip=get_client_ip(req))
    r.topic = "task:callback_sent"
    when = hours.promise(cb, r.lang)
    if created:
        r.say(f"Done! {when} Your reference is **{cb.reference}**. Please keep your phone nearby.",
              f"Tayari! {when} Nambari ya kumbukumbu ni **{cb.reference}**. Tafadhali weka simu yako karibu.")
    else:
        r.say(f"You already have a call-back request with us ({cb.reference}), so we've added this to it. {when}",
              f"Tayari una ombi la kupigiwa ({cb.reference}), kwa hivyo tumeongeza hili. {when}")
    if not hours.is_open():
        r.say("We're outside working hours right now, so we'll call once we open. For an emergency, call emergency "
              "services first: Kenya 999 or 112, Nigeria 112.",
              "Sasa hivi tuko nje ya saa za kazi, kwa hivyo tutakupigia tukifungua. Kwa dharura, piga simu ya dharura kwanza: "
              "Kenya 999 au 112, Nigeria 112.")
    r.chip("Safety tips", "Ushauri wa usalama", "/safety")
    r.chip("Anything else", "Kitu kingine", "/menu")


FLOW_STEPS = {"find": flow_find_step, "quote": flow_quote_step, "verify": flow_verify_step, "message": flow_message_step,
              "callback": flow_callback_step}

SIMPLE = {
    "greeting": do_greeting, "thanks": do_thanks, "bye": do_bye, "identity": do_identity, "about": do_about,
    "services": do_services, "contact": do_contact, "location": do_location, "hours": do_hours,
    "coverage": do_coverage, "pay": do_pay, "report": do_report, "careers": do_careers, "join": do_join,
    "portal": do_portal, "human": do_human, "projects": do_projects, "warranty": do_warranty,
    "emergency_help": do_emergency_help, "safety": do_safety_menu,
}


# --------------------------------------------------------------------------- main entry

def emergency_topic(n, tokens):
    for key, (emergency, *_rest) in safety.TOPICS.items():
        if emergency and score(n, tokens, safety.TOPICS[key][3], fuzzy=False) > 0:
            return key
    return None


def safety_topic(n, tokens):
    best, best_s = None, 0
    for key, (emergency, _te, _ts, kws, *_x) in safety.TOPICS.items():
        if emergency:
            continue
        direct = SAFETY_DIRECT.get(key)
        if key in SAFETY_ALWAYS:
            s = score(n, tokens, kws, fuzzy=False)
        elif direct:
            s = score(n, tokens, direct, fuzzy=False) * 2
            if s == 0 and score(n, tokens, INTENTS["safety"]) > 0:
                s = score(n, tokens, kws, fuzzy=False)
        else:
            s = 0
        if s > best_s:
            best, best_s = key, s
    return best


def _drop_flow(state):
    for k in ("flow", "step", "data"):
        state.pop(k, None)
    return state


def run_command(r, req, state, cmd):
    """Chip commands. Returns True when handled."""
    name, _, arg = cmd[1:].partition(":")
    simple = {"menu": lambda: (r.say("Here's what I can help with:", "Hivi ndivyo ninavyoweza kusaidia:"), main_chips(r)),
              "services": lambda: do_services(r, req), "contact": lambda: do_contact(r, req),
              "location": lambda: do_location(r, req), "hours": lambda: do_hours(r, req),
              "pay": lambda: do_pay(r, req), "report": lambda: do_report(r, req), "human": lambda: do_human(r, req),
              "safety": lambda: (do_safety_topic(r, req, arg) if arg else do_safety_menu(r, req)),
              "svc": lambda: do_service_detail(r, req, arg),
              "find": lambda: flow_find_start(r, req, state, arg), "quote": lambda: flow_quote_start(r, req, state, arg),
              "verify": lambda: flow_verify_start(r, req, state), "message": lambda: flow_message_start(r, req, state),
              "callback": lambda: flow_callback_start(r, req, state),
              "quoteform": lambda: (r.say("Here's the full quote form, where you can also attach photos or drawings.",
                                          "Hii ni fomu kamili ya nukuu, ambapo unaweza pia kuambatisha picha au michoro."),
                                    r.link("Open the quote form", "Fungua fomu ya nukuu", url("enquiries:request", r.lang))),
              "lang": lambda: do_language(r, req, "english" if arg == "en" else "kiswahili")}
    fn = simple.get(name)
    if not fn:
        return False
    r.topic = r.topic if r.topic != "unknown" else f"cmd:{name}"
    fn()
    return True


def respond(request, text="", page_lang="en", page=""):
    text = (text or "").strip()[:MAX_TEXT]
    n = norm(text)
    tokens = toks(n)
    session = request.session
    state = session.get(STATE_KEY) or {}
    if state.get("page_lang") != page_lang:  # the visitor switched the site language: follow it
        state["lang"] = page_lang
    state["page_lang"] = page_lang
    lang = state.get("lang") or page_lang
    if text and not text.startswith("/"):
        lang = detect_lang(n, lang)
    r = Reply(lang)
    cmd = text if text.startswith("/") else ""

    try:
        if not text or cmd == "/start":
            state.clear()
            r.topic = "open"
            do_greeting(r, request)
        elif cmd == "/cancel" or n in CANCEL:
            had_flow = bool(state.get("flow"))
            state.clear()
            r.topic = "cancel"
            r.say("Okay, I've stopped that." if had_flow else "Okay.", "Sawa, nimesitisha." if had_flow else "Sawa.")
            main_chips(r)
        else:
            emerg = emergency_topic(n, tokens) if not cmd else None
            if emerg:
                do_safety_topic(r, request, emerg)
                if state.get("flow"):
                    r.say("When you're safe, we can carry on.", "Ukishakuwa salama, tunaweza kuendelea.")
                    r.chips = [c for c in r.chips if c["send"] != "/safety"] + [{"label": r.t("Continue", "Endelea"), "send": "/resume"}]
            elif cmd == "/resume" and state.get("flow"):
                prompt = {"quote": _quote_prompt, "message": _msg_prompt, "callback": _cb_prompt}.get(state["flow"])
                if prompt:
                    prompt(r, state)
                elif state["flow"] == "find":
                    _ask_place(r, state["data"].get("trade", "electrician")) if state["step"] == "place" else flow_find_start(r, request, state)
                else:
                    flow_verify_start(r, request, state)
            elif state.get("flow") and (not cmd or cmd.split(":")[0] in ("/svc", "/trade", "/country", "/type", "/yes", "/no", "/skip", "/gps",
                                                                        "/topic", "/when")):
                r.topic = f"task:{state['flow']}"
                FLOW_STEPS[state["flow"]](r, request, state, text, cmd)
            elif cmd and run_command(r, request, _drop_flow(state), cmd):
                pass
            else:
                classify(r, request, state, n, tokens)
    except Exception:  # never show a server error inside the chat
        import logging
        logging.getLogger(__name__).exception("chat assistant failed")
        state.clear()
        r = Reply(lang)
        r.topic, r.answered = "error", False
        r.say("Sorry, something went wrong on my side. Please try again, or contact our team.",
              "Samahani, kuna hitilafu upande wangu. Tafadhali jaribu tena, au wasiliana na timu yetu.")
        r.chip("Talk to a person", "Ongea na mtu", "/human")

    if not r.chips and r.topic not in ("bye",) and not state.get("flow"):
        r.chip("Something else", "Kitu kingine", "/menu")
    state["lang"] = r.lang
    state["page_lang"] = page_lang
    session[STATE_KEY] = state
    session.modified = True
    return r


def trade_needed(n, tokens):
    """Visitor is asking for a person ('need a plumber'), not about a service."""
    return any(hit(n, tokens, w) for w in ("electrician", "electricians", "plumber", "plumbers", "technician", "fundi",
                                            "near me", "find", "tafuta"))


def classify(r, req, state, n, tokens):
    state.pop("flow", None)
    state.pop("step", None)
    state.pop("data", None)

    # a safety question about a specific problem
    topic = safety_topic(n, tokens)
    scores = {name: score(n, tokens, kws) for name, kws in INTENTS.items()}

    # trade words imply "find" unless the visitor is asking about prices or services
    trade = trade_of(n, tokens)
    if trade and scores["find"] > 0 and scores["quote"] < 3:
        scores["find"] += 2
    if scores["language"] >= 5:
        r.topic = "language"
        return do_language(r, req, n)

    best = max(scores, key=scores.get)
    best_score = scores[best]

    # the company's own FAQs beat general answers when no strong intent was found
    tasky = best in ("find", "quote", "verify", "message", "callback", "pay", "report", "human", "language")
    if (best_score == 0 or (best_score < 3 and not tasky)) and not topic and search_faq(r, n):
        r.chip("Ask something else", "Uliza kitu kingine", "/menu")
        return

    # a service named directly ("solar installation", "septic tank") with no stronger question
    line = service_line(n, tokens)
    if line and (best_score == 0 or best == "services") and not trade_needed(n, tokens):
        svc = next((s for s in _services() if s.line == line), None)
        if svc:
            r.topic = f"service:{svc.slug}"
            if topic:
                return do_safety_topic(r, req, topic)
            return do_service_detail(r, req, svc.slug)

    if topic and (best_score < 4 or best in ("safety", "emergency_help")):
        return do_safety_topic(r, req, topic)
    if best_score >= 1:
        r.topic = best
        if best == "find":
            return flow_find_start(r, req, state, trade)
        if best == "quote":
            if any(hit(n, tokens, w) for w in ("price", "prices", "pricing", "cost", "costs", "how much", "charge",
                                                "charges", "rates", "fee", "fees", "bei", "gharama", "kiasi gani", "ngapi")):
                return do_pricing(r, req)
            line = service_line(n, tokens) or {"plumber": "plumbing", "electrician": "electrical"}.get(trade, "")
            svc = next((s for s in _services() if s.line == line), None) if line else None
            slug = svc.slug if svc else ""
            return flow_quote_start(r, req, state, slug)
        if best == "verify":
            return flow_verify_start(r, req, state)
        if best == "message":
            return flow_message_start(r, req, state)
        if best == "callback":
            return flow_callback_start(r, req, state)
        if best == "services":
            line = service_line(n, tokens)
            svc = next((s for s in _services() if s.line == line), None) if line else None
            if svc:
                return do_service_detail(r, req, svc.slug)
        if best == "safety" and topic:
            return do_safety_topic(r, req, topic)
        handler = SIMPLE.get(best)
        if handler:
            return handler(r, req)

    if topic:
        return do_safety_topic(r, req, topic)
    if search_faq(r, n) or search_articles(r, n):
        r.chip("Ask something else", "Uliza kitu kingine", "/menu")
        return
    r.topic, r.answered = "unknown", False
    r.say("Sorry, I'm not sure I understood. I can help with these, or you can talk to our team:",
          "Samahani, sijaelewa vizuri. Ninaweza kusaidia na haya, au unaweza kuongea na timu yetu:")
    main_chips(r)


# --------------------------------------------------------------------------- preview export

def export_demo():
    """Static answers for the offline website preview, where there is no server to talk to."""
    from django.test import RequestFactory
    from django.contrib.sessions.backends.signed_cookies import SessionStore

    out = {"intents": {k: [kw if isinstance(kw, str) else kw[0] for kw in v] for k, v in INTENTS.items()},
           "weights": {k: [1 if isinstance(kw, str) else kw[1] for kw in v] for k, v in INTENTS.items()},
           "safety": {k: v[3] for k, v in safety.TOPICS.items()},
           "emergency": [k for k, v in safety.TOPICS.items() if v[0]],
           "answers": {}}
    factory = RequestFactory()
    commands = ["/start", "/menu", "/services", "/contact", "/location", "/hours", "/pay", "/report", "/human",
                "/safety", "/quoteform"] + [f"/safety:{k}" for k in safety.TOPICS] + [f"/svc:{s.slug}" for s in _services()]
    intents = ["greeting", "thanks", "bye", "identity", "about", "coverage", "careers", "join", "portal", "projects",
               "warranty", "emergency_help", "pricing"]
    for lang in ("en", "sw"):
        for c in commands + [f"#{i}" for i in intents]:
            req = factory.post("/assistant/message/")
            req.session = SessionStore()
            if c.startswith("#"):
                r = Reply(lang)
                (do_pricing if c == "#pricing" else SIMPLE[c[1:]])(r, req)
            elif c == "/start":
                r = respond(req, "", lang)
            else:
                req.session[STATE_KEY] = {"lang": lang, "page_lang": lang}
                r = respond(req, c, lang)
            out["answers"][f"{lang}{c}"] = r.data()
    return out
