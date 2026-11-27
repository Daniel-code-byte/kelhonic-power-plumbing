"""Fill the Kiswahili versions of the company's standard wording.

Only fills a Kiswahili field when it is blank AND the English text is still the
standard wording below, so anything the owner has rewritten is left alone.
Translations should be reviewed by a native speaker before launch."""
from django.db import migrations

SETTING = {
    "about_overview": (
        "Kelhonic Power & Plumbing Solutions Limited is a professional electrical and plumbing solutions provider. We serve residential, commercial, industrial and institutional clients with four focused service lines: electrical installation and maintenance, power and energy solutions, plumbing installation and repairs, and drainage and sanitary installations.",
        "Kelhonic Power & Plumbing Solutions Limited ni mtoaji wa kitaalamu wa suluhisho za umeme na mabomba. Tunahudumia wateja wa makazi, biashara, viwanda na taasisi kupitia nyanja nne za huduma: ufungaji na matengenezo ya umeme, suluhisho za umeme na nishati, ufungaji na ukarabati wa mabomba, na mifereji na vifaa vya usafi.",
    ),
    "about_background": (
        "The company operates as a subsidiary of Kelhonic Technology Company. Being part of the Kelhonic group gives us a strong foundation in technology, project discipline and customer service, which we bring to every electrical and plumbing project we undertake.",
        "Kampuni hii ni kampuni tanzu ya Kelhonic Technology Company. Kuwa sehemu ya kundi la Kelhonic kunatupa msingi imara katika teknolojia, nidhamu ya usimamizi wa miradi na huduma kwa wateja, ambavyo tunavileta katika kila mradi wa umeme na mabomba tunaoufanya.",
    ),
    "business_approach": (
        "Every project follows a structured process: we listen to the client's needs, assess the site, define the technical scope and issue a clear, itemised quotation. Once approved, we schedule the work, execute it safely and test and inspect everything before handover.",
        "Kila mradi hufuata utaratibu maalum: tunasikiliza mahitaji ya mteja, tunatathmini eneo, tunaainisha wigo wa kiufundi na kutoa nukuu ya bei iliyo wazi na ya kina. Baada ya kuidhinishwa, tunapanga ratiba ya kazi, tunaitekeleza kwa usalama, kisha tunajaribu na kukagua kila kitu kabla ya makabidhiano.",
    ),
    "quality_assurance": (
        "We use quality materials appropriate to each application, follow the relevant installation standards and test our work before handover. Clients receive clear information about what was installed and how to look after it.",
        "Tunatumia vifaa bora vinavyofaa kila matumizi, tunafuata viwango husika vya ufungaji na tunajaribu kazi yetu kabla ya makabidhiano. Wateja hupokea maelezo ya wazi kuhusu kilichofungwa na jinsi ya kukitunza.",
    ),
    "health_safety": (
        "Safety comes first on every site. Our teams use appropriate protective equipment, isolate supplies before working on live systems, keep work areas tidy and secure, and respect the safety rules of each client's premises.",
        "Usalama huja kwanza katika kila eneo la kazi. Timu zetu hutumia vifaa vinavyofaa vya kujikinga, hukata umeme au maji kabla ya kufanya kazi kwenye mifumo hai, huweka maeneo ya kazi nadhifu na salama, na huheshimu kanuni za usalama za majengo ya kila mteja.",
    ),
    "cta_heading": ("Planning an Electrical or Plumbing Project?", "Unapanga Mradi wa Umeme au Mabomba?"),
    "cta_text": (
        "Tell us about your site and requirements. Our team will review your enquiry and get in touch to discuss the next steps.",
        "Tueleze kuhusu eneo lako na mahitaji yako. Timu yetu itapitia ombi lako na kuwasiliana nawe kujadili hatua zinazofuata.",
    ),
    "slogan": ("Reliable Power. Dependable Plumbing.", "Umeme wa Uhakika. Mabomba ya Kutegemewa."),
    "hero_heading": ("Reliable Power. Dependable Plumbing.", "Umeme wa Uhakika. Mabomba ya Kutegemewa."),
    "motto": ("Powering Progress. Building Reliability.", "Tunawezesha Maendeleo. Tunajenga Uaminifu."),
    "hero_subheading": (
        "Professional electrical installations, power solutions and plumbing services for residential, commercial, industrial and institutional projects across Kenya and Nigeria.",
        "Ufungaji wa umeme wa kitaalamu, suluhisho za nishati na huduma za mabomba kwa miradi ya makazi, biashara, viwanda na taasisi kote Kenya na Nigeria.",
    ),
    "intro_heading": (
        "Electrical and plumbing expertise, under one accountable team",
        "Utaalamu wa umeme na mabomba, chini ya timu moja inayowajibika",
    ),
    "intro_text": (
        "Kelhonic Power & Plumbing Solutions Limited is a subsidiary of Kelhonic Technology Company, providing electrical installation, power and energy solutions, plumbing and drainage services to residential, commercial, industrial and institutional clients. We combine skilled personnel, modern installation practices and quality materials to deliver work our clients can rely on.",
        "Kelhonic Power & Plumbing Solutions Limited ni kampuni tanzu ya Kelhonic Technology Company, inayotoa huduma za ufungaji wa umeme, suluhisho za nishati, mabomba na mifereji ya maji taka kwa wateja wa makazi, biashara, viwanda na taasisi. Tunachanganya wafanyakazi wenye ujuzi, mbinu za kisasa za ufungaji na vifaa bora ili kutoa kazi ambayo wateja wetu wanaweza kuitegemea.",
    ),
    "mission": (
        "To provide dependable, affordable and professional electrical and plumbing services through skilled personnel, modern installation practices, quality materials and customer-focused solutions.",
        "Kutoa huduma za umeme na mabomba zinazotegemewa, nafuu na za kitaalamu kupitia wafanyakazi wenye ujuzi, mbinu za kisasa za ufungaji, vifaa bora na suluhisho zinazomlenga mteja.",
    ),
    "vision": (
        "To become a leading and trusted electrical and plumbing solutions provider across Africa, recognized for technical excellence, reliability, safety and quality service delivery.",
        "Kuwa mtoaji mkuu na anayeaminika wa suluhisho za umeme na mabomba barani Afrika, anayetambulika kwa ubora wa kiufundi, uaminifu, usalama na utoaji bora wa huduma.",
    ),
    "expansion_vision": (
        "We are headquartered in Kenya and are building our presence in Nigeria. Our platform, quotations and invoicing are designed for both markets from the start, with country-specific currencies, contacts and tax configuration.",
        "Makao yetu makuu yako Kenya na tunapanua uwepo wetu nchini Nigeria. Mfumo wetu, nukuu za bei na ankara vimeundwa kwa masoko yote mawili tangu mwanzo, kwa sarafu, mawasiliano na mipangilio ya kodi ya kila nchi.",
    ),
}

CATEGORIES = {
    "Electrical Installation & Maintenance": {
        "name": "Ufungaji na Matengenezo ya Umeme", "short_title": "Umeme",
        "tagline": "Nyaya na mifumo ya umeme salama na inayokidhi viwango kwa kila aina ya jengo.",
        "short_description": "Nyaya, mbao za usambazaji, taa, kutuliza umeme (earthing), kutambua hitilafu na matengenezo ya kinga kwa majengo ya makazi, biashara na viwanda.",
    },
    "Power & Energy Solutions": {
        "name": "Suluhisho za Umeme na Nishati", "short_title": "Nishati",
        "tagline": "Sola, umeme wa akiba na usambazaji unaokuweka ukiendelea.",
        "short_description": "Ufungaji wa sola, mifumo ya inverter na betri, umeme wa akiba, uunganishaji wa jenereta na uboreshaji wa matumizi bora ya nishati.",
    },
    "Plumbing Installation & Repairs": {
        "name": "Ufungaji na Ukarabati wa Mabomba", "short_title": "Mabomba",
        "tagline": "Mabomba imara yaliyofungwa ipasavyo tangu mara ya kwanza.",
        "short_description": "Mabomba ya nyumbani, biashara na viwanda, ufungaji wa mabomba ya maji moto na baridi, kugundua uvujaji, ukarabati, uboreshaji na matengenezo.",
    },
    "Drainage & Sanitary Installations": {
        "name": "Mifereji na Vifaa vya Usafi", "short_title": "Mifereji na Usafi",
        "tagline": "Mifumo ya mifereji na usafi iliyo safi na ya kutegemewa.",
        "short_description": "Mabomba ya mifereji na maji taka, vifaa vya choo na bafu, mabomba ya jikoni, sinki za kunawia, mabomba ya maji machafu na ukarabati wa mifereji.",
    },
}

INDUSTRIES = {
    "Residential": ("Makazi", "Nyumba, magorofa na mitaa ya makazi."),
    "Commercial": ("Biashara", "Ofisi, maduka na majengo ya matumizi mchanganyiko."),
    "Industrial": ("Viwanda", "Viwanda, karakana na maghala."),
    "Education": ("Elimu", "Shule, vyuo na vyuo vikuu."),
    "Healthcare": ("Afya", "Hospitali, zahanati na vituo vya matibabu."),
    "Hospitality": ("Ukarimu", "Hoteli, nyumba za kulala wageni, migahawa na kumbi za matukio."),
    "Construction": ("Ujenzi", "Wakandarasi na waendelezaji kwenye maeneo ya ujenzi."),
    "Government": ("Serikali", "Taasisi za umma na vituo vya serikali."),
    "Real Estate": ("Mali Isiyohamishika", "Waendelezaji na wasimamizi wa majengo."),
}

VALUES = {
    "Professionalism": ("Weledi", "Tunafanya kila kazi kwa umahiri, adabu na mawasiliano ya wazi."),
    "Integrity": ("Uadilifu", "Tuko wakweli katika ushauri, nukuu za bei na ripoti zetu."),
    "Safety First": ("Usalama Kwanza", "Hakuna kazi ya haraka kiasi kwamba haiwezi kufanywa kwa usalama."),
    "Quality Workmanship": ("Ubora wa Kazi", "Tunajivunia ufungaji nadhifu, imara na uliojaribiwa vizuri."),
    "Reliability": ("Kutegemewa", "Tunafanya tulichoahidi, wakati tulioahidi."),
    "Innovation": ("Ubunifu", "Tunatumia mbinu za kisasa za ufungaji na teknolojia bora."),
    "Customer Satisfaction": ("Kuridhika kwa Mteja", "Tunapima mafanikio kwa imani waliyonayo wateja katika kazi yetu."),
    "Accountability": ("Uwajibikaji", "Tunawajibika kwa kazi yetu, kuanzia tathmini hadi makabidhiano."),
}


def fill(apps, schema_editor):
    W = apps.get_model("core", "WebsiteSetting")
    for w in W.objects.all():
        changed = False
        for field, (en, sw) in SETTING.items():
            if not hasattr(w, f"{field}_sw"):
                continue
            if not getattr(w, f"{field}_sw") and (getattr(w, field) or "").strip() == en:
                setattr(w, f"{field}_sw", sw); changed = True
        if changed:
            w.save()
    C = apps.get_model("services", "ServiceCategory")
    for c in C.objects.all():
        data = CATEGORIES.get(c.name)
        if data:
            for field, sw in data.items():
                if not getattr(c, f"{field}_sw"):
                    setattr(c, f"{field}_sw", sw)
            c.save()
    I = apps.get_model("website", "Industry")
    for i in I.objects.all():
        if i.name in INDUSTRIES:
            name, summary = INDUSTRIES[i.name]
            i.name_sw = i.name_sw or name
            i.summary_sw = i.summary_sw or summary
            i.save()
    V = apps.get_model("core", "CoreValue")
    for v in V.objects.all():
        if v.title in VALUES:
            t, d = VALUES[v.title]
            v.title_sw = v.title_sw or t
            if (v.description or "").strip() == VALUES_EN.get(v.title, ""):
                v.description_sw = v.description_sw or d
            v.save()


VALUES_EN = {
    "Professionalism": "We conduct every engagement with competence, courtesy and clear communication.",
    "Integrity": "We are honest in our advice, quotations and reporting.",
    "Safety First": "No task is so urgent that it cannot be done safely.",
    "Quality Workmanship": "We take pride in neat, durable and well-tested installations.",
    "Reliability": "We do what we commit to, when we commit to it.",
    "Innovation": "We adopt modern installation practices and efficient technologies.",
    "Customer Satisfaction": "We measure success by the confidence our clients have in our work.",
    "Accountability": "We take ownership of our work, from assessment to handover.",
}


class Migration(migrations.Migration):
    dependencies = [
        ("website", "0009_faq_answer_sw_faq_question_sw_and_more"),
        ("core", "0011_corevalue_description_sw_corevalue_title_sw_and_more"),
        ("services", "0002_servicecategory_description_sw_and_more"),
    ]
    operations = [migrations.RunPython(fill, migrations.RunPython.noop)]
