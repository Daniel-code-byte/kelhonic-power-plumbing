import io
import shutil
import tempfile

from django.conf import settings
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from PIL import Image

from apps.accounts.models import CustomUser, Role
from apps.website.models import TeamMember

TMP = tempfile.mkdtemp()


def portrait(name="p.png"):
    buf = io.BytesIO()
    Image.new("RGB", (80, 100), (16, 43, 80)).save(buf, "PNG")
    return SimpleUploadedFile(name, buf.getvalue(), content_type="image/png")


@override_settings(MEDIA_ROOT=TMP)
class TeamPageTests(TestCase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(TMP, ignore_errors=True)

    def setUp(self):
        cache.clear()

    def test_empty_state(self):
        r = self.client.get(reverse("website:team"))
        self.assertContains(r, "Team profiles are on their way")

    def test_shows_published_members_with_photo_bio_phone(self):
        TeamMember.objects.create(full_name="Amina Odhiambo", role="Co-founder", group="founder", photo=portrait(),
                                  bio="First paragraph.\n\nSecond paragraph.", phone="+254 700 000 001")
        TeamMember.objects.create(full_name="Hidden Person", role="X", is_published=False)
        TeamMember.objects.create(full_name="Private Phone", role="Engineer", group="team", phone="+254 700 000 002",
                                  show_phone=False)
        r = self.client.get(reverse("website:team"))
        for text in ["Amina Odhiambo", "Co-founder", "First paragraph.", "Second paragraph.", "Read full bio",
                     'href="tel:+254700000001"', "/media/team/", "Founders", "Our team"]:
            self.assertContains(r, text)
        self.assertNotContains(r, "Hidden Person")
        self.assertNotContains(r, "+254 700 000 002")

    def test_initials_when_no_photo(self):
        TeamMember.objects.create(full_name="Brian Kiprop", role="Co-founder", group="co_founder")
        self.assertContains(self.client.get(reverse("website:team")), ">BK<")

    def test_about_page_shows_founders_and_link(self):
        TeamMember.objects.create(full_name="Amina Odhiambo", role="Co-founder", group="co_founder")
        TeamMember.objects.create(full_name="Staff Only", role="Technician", group="team")
        r = self.client.get(reverse("website:about"))
        self.assertContains(r, "Amina Odhiambo")
        self.assertNotContains(r, "Staff Only")
        self.assertContains(r, reverse("website:team"))

    def test_nav_and_sitemap_link_team(self):
        self.assertContains(self.client.get("/"), reverse("website:team"))
        self.assertContains(self.client.get("/sitemap.xml"), "/about/team/")


@override_settings(MEDIA_ROOT=TMP)
class TeamSlotTests(TestCase):
    def make(self, group, n=1):
        for i in range(n):
            TeamMember.objects.create(full_name=f"{group} {i}", role="r", group=group)

    def check(self, group):
        from django.core.exceptions import ValidationError
        with self.assertRaises(ValidationError) as cm:
            TeamMember(full_name="Extra", role="r", group=group).full_clean()
        self.assertIn("group", cm.exception.message_dict)

    def test_slot_limits(self):
        self.make("founder"); self.check("founder")
        self.make("co_founder", 2); self.check("co_founder")
        self.make("company"); self.check("company")
        self.make("team", 15); self.check("team")
        self.assertEqual([u for _, u, _ in TeamMember.slot_usage()], [1, 2, 1, 15])

    def test_editing_existing_entry_in_full_slot_is_allowed(self):
        self.make("founder")
        m = TeamMember.objects.get()
        m.role = "Founder & MD"
        m.full_clean()

    def test_team_page_layout(self):
        TeamMember.objects.create(full_name="Main Founder", role="Founder", group="founder")
        TeamMember.objects.create(full_name="Co One", role="Co-founder", group="co_founder")
        TeamMember.objects.create(full_name="Partner Co", role="Co-founding company", group="company",
                                  website_url="https://example.com")
        TeamMember.objects.create(full_name="Tech One", role="Technician", group="team")
        r = self.client.get(reverse("website:team"))
        html = r.content.decode()
        self.assertLess(html.index("Main Founder"), html.index("Co One"))
        self.assertLess(html.index("Co One"), html.index("Partner Co"))
        self.assertLess(html.index("Partner Co"), html.index("Tech One"))
        self.assertContains(r, "kp-company")
        self.assertContains(r, 'href="https://example.com"')


@override_settings(MEDIA_ROOT=TMP)
class TeamEditingTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.su = CustomUser.objects.create_superuser("root", "root@example.com", "Str0ng-Test-Passw0rd!")
        cls.boss = CustomUser.objects.create_user("boss", "boss@example.com", "Str0ng-Test-Passw0rd!",
                                                  role=Role.objects.get(code=Role.SUPER_ADMIN))

    def test_django_admin_add_and_edit(self):
        self.client.force_login(self.su)
        base = "/" + settings.ADMIN_URL
        r = self.client.post(base + "website/teammember/add/", {
            "full_name": "Amina Odhiambo", "role": "Co-founder & MD", "group": "founder", "order": 0,
            "is_published": "on", "photo": portrait(), "bio": "Bio here", "phone": "+254 700 000 001",
            "show_phone": "on", "email": "", "linkedin_url": "",
        })
        self.assertEqual(r.status_code, 302, getattr(r, "context", None) and r.context["adminform"].form.errors)
        m = TeamMember.objects.get()
        self.assertTrue(m.photo.name.startswith("team/"))
        self.assertContains(self.client.get(base + "website/teammember/"), "Amina Odhiambo")
        r = self.client.get(base + f"website/teammember/{m.pk}/change/")
        self.assertContains(r, "Current photo")
        self.assertContains(self.client.get(base + "website/teammember/"), "Founder</strong> 1 / 1")

    def test_admin_blocks_second_founder(self):
        TeamMember.objects.create(full_name="Existing", role="Founder", group="founder")
        self.client.force_login(self.su)
        r = self.client.post("/" + settings.ADMIN_URL + "website/teammember/add/", {
            "full_name": "Second", "role": "Founder", "group": "founder", "order": 0, "show_phone": "on"})
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "slot is already filled")
        self.assertEqual(TeamMember.objects.count(), 1)

    def test_admin_rejects_non_image(self):
        self.client.force_login(self.su)
        r = self.client.post("/" + settings.ADMIN_URL + "website/teammember/add/", {
            "full_name": "X", "role": "Y", "group": "founder", "order": 0,
            "photo": SimpleUploadedFile("evil.png", b"not an image", content_type="image/png"),
        })
        self.assertEqual(r.status_code, 200)
        self.assertFalse(TeamMember.objects.exists())

    def test_dashboard_editor(self):
        self.client.force_login(self.boss)
        r = self.client.post(reverse("dashboard:content_collection_new", args=["team"]), {
            "full_name": "Brian Kiprop", "role": "Co-founder", "group": "founder", "order": 1, "is_published": "on",
            "photo": portrait(), "bio": "Hello", "phone": "+254 700 000 003", "show_phone": "on",
        })
        self.assertEqual(r.status_code, 302)
        self.assertTrue(TeamMember.objects.filter(full_name="Brian Kiprop").exists())
        self.assertContains(self.client.get(reverse("dashboard:content")), "Our team")
