# Kelhonic Power & Plumbing Solutions Limited — Corporate Platform

Corporate website, installable web app, client portal with online payments, and enterprise dashboard for
**Kelhonic Power & Plumbing Solutions Limited**, a subsidiary of Kelhonic Technology Company.

Stack: Python 3 · Django 5.1 · PostgreSQL · Bootstrap 5.3 · vanilla JavaScript · Chart.js · ReportLab · Paystack · Gunicorn · Nginx.
All front-end libraries and fonts are bundled in `static/vendor/`, so pages load nothing from third-party CDNs.

Official contacts are preloaded and editable in the dashboard: Kenya **+254 768 294 026** and **+254 704 639 942**, WhatsApp **+254 768 294 036**, Nigeria **+234 805 793 4964**, **info@getkelhonic.com** (enquiries), **support@getkelhonic.com** (client support).

## Build status

| Phase | Scope | Status |
|---|---|---|
| 1. Foundation | Settings, custom user + 8 roles, KE/NG config, upload validation, private storage, design system | ✅ |
| 2. Public website | All public pages, quote/contact/careers forms, emails, sitemap, 404/500 | ✅ |
| 3. Auth & dashboard | Lockout, password reset, RBAC, overview analytics, users, notifications, audit logs | ✅ |
| 4. Business management | Enquiries, clients, quotations, projects, employees, invoices, payments, expenses | ✅ |
| 5. Content & portal | Dashboard CMS, careers management, client portal, Paystack, notifications, web push, installable app | ✅ |
| 6. Reports & documents | PDF quotations/invoices/receipts/project reports/financial summary; 12 reports with CSV, Excel and PDF export | ✅ |
| 7. Testing & deployment | 124 automated tests, `check --deploy` clean, deployment files | ✅ ready to deploy |

## Where everything lives

| Area | URL | Who |
|---|---|---|
| Public website | `/` | Everyone |
| Client portal | `/portal/` | Clients (self-register or are invited) |
| Staff dashboard | `/dashboard/` | Staff with a role. Not linked from public pages. |
| Back office (Django admin) | `/<ADMIN_URL>` | Superusers only |
| Pay an invoice | `/pay/` | Anyone with an invoice number + the email it was sent to |
| Paystack webhook | `/portal/payments/paystack/webhook/` | Paystack servers |

## Local installation

```bash
python -m venv .venv && source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python manage.py migrate                 # tables + countries, currencies, roles, departments, contact details
python manage.py load_initial_content    # services, industries, FAQs, About text, legal pages
python manage.py createsuperuser
python manage.py runserver
```

Tests: `python manage.py test tests`

## Paystack setup (online payments)

The included `.env` already contains the Paystack keys supplied by the company, a generated `SECRET_KEY` and web-push
keys. **Keep `.env` private** (it is git-ignored). `PAYSTACK_CURRENCIES=KES` by default; add `NGN` only if your Paystack
account is enabled for Naira.

Clients can pay three ways: the **Pay an invoice** page (`/pay/`, linked in the site header and footer), the secure
link in every invoice email, or the client portal.

1. **Rotate your keys first.** Any key that has been pasted into a chat, email or document should be regenerated in
   Paystack → Settings → API Keys & Webhooks.
2. Put the new keys in the server's `.env` (never in code or git):
   ```
   PAYSTACK_PUBLIC_KEY=pk_live_...
   PAYSTACK_SECRET_KEY=sk_live_...
   PAYSTACK_API_URL=https://api.paystack.co
   SITE_URL=https://your-domain
   ```
3. In Paystack → Settings → API Keys & Webhooks, set:
   - **Callback URL:** `https://your-domain/portal/payments/paystack/callback/`
   - **Webhook URL:** `https://your-domain/portal/payments/paystack/webhook/`
4. Make sure KES and/or NGN are enabled on your Paystack account.
5. Test with your **test** keys (`pk_test_`/`sk_test_`) before switching to live keys.

**How payment works:** the client clicks **Pay** on an invoice (in the portal, or through the signed link in the invoice
email). The server creates the Paystack transaction using the invoice's own outstanding balance and currency; the
browser never sets the amount. The client pays on Paystack's checkout page. A payment is recorded only after the server
verifies the transaction with Paystack (or receives a webhook with a valid HMAC-SHA512 signature) **and** the amount and
currency match. Processing is idempotent, so a callback and a webhook for the same payment record it once. Mismatches are
never recorded automatically; Finance is alerted instead. The client gets a PDF receipt by email.

Without keys, the site still works: Pay buttons are hidden and clients are told how to contact you.

## Installable web app and notifications

- The site is an installable app (PWA): a manifest, app icons and a service worker with an offline page.
  Android/desktop show **Install our app**; on iPhone use Share → Add to Home Screen. Account pages always load live data.
- **In-dashboard notifications** for new enquiries, assignments, approvals, accepted/rejected quotations, payments,
  applications, support requests, deadlines, overdue invoices and licence expiries.
- **Email notifications** for the same events, and to clients for: enquiry acknowledgement, quotation sent (PDF),
  invoice issued (PDF + pay link), payment receipt (PDF), project updates, support replies and overdue reminders.
- **Browser push notifications:** run `python manage.py generate_vapid_keys`, put both keys in `.env`, then staff and
  clients can turn notifications on from the Notifications page or the portal overview.

### Scheduled jobs (cron)

```
0 7 * * *  cd /var/www/kelhonic/app && venv/bin/python manage.py send_scheduled_notifications
15 2 * * * /var/www/kelhonic/app/deploy/backup.sh >> /var/log/kelhonic-backup.log 2>&1
30 5 * * * cd /var/www/kelhonic/app && venv/bin/python manage.py daily_tasks
*/10 * * * * cd /var/www/kelhonic/app && venv/bin/python manage.py callback_reminders
```
`daily_tasks` books maintenance-plan visits, reminds technicians about expiring qualifications (Mondays), runs the
fraud scan and reconciles payments with Paystack. Every run of `daily_tasks` and `backup_data` is shown on
Dashboard → System status, which warns if either stops running. Point an uptime monitor at `/healthz/`.

Optional security settings in `.env`: `STAFF_2FA_REQUIRED=True` makes two-step sign-in compulsory for staff;
`STAFF_IDLE_TIMEOUT_MINUTES` (default 30) signs idle staff out; `BACKUP_DIR` sets where backups are written.
`send_scheduled_notifications` marks overdue invoices, emails weekly payment reminders, and alerts staff about
deadlines within 3 days, enquiry follow-ups due, and licences expiring within 30 days.

## Administrator guide

| Task | Where |
|---|---|
| Add staff, assign roles, deactivate | Dashboard → Users |
| See what each role can do | Roles & permissions |
| Work enquiries: assign, notes, follow-ups, convert to client or project | Enquiries |
| Client records, history, CSV export, portal invitations | Clients |
| Quotations: line items, approval, email PDF, revisions, convert to project or invoice | Quotations |
| Projects: team, milestones, updates/work reports, photos, documents, status, PDF report | Projects |
| Employees, departments, licences, confidential documents | Employees |
| Invoices: issue and email, record payments, receipts | Invoices / Payments |
| Expenses with approval (you can't approve your own) | Expenses |
| Business reports with CSV/Excel/PDF export, financial summary | Reports |
| Homepage, About, services, photos, FAQs, testimonials, contacts, social links, tax rates, legal pages | Website content |
| Vacancies and applications | Careers |
| Client support requests | Support requests |
| Security trail | Audit logs |

**Quotation workflow:** Draft → Pending Approval → Approved → Sent → Accepted/Rejected/Expired. Only the Managing
Director and Super Admin can approve. Re-opening an approved or sent quotation saves a revision snapshot.

**What technicians see:** the Electrical and Plumbing roles only see projects they manage or are assigned to (other
projects return "not found"). They can post progress, work reports, technical notes, photos and documents. They cannot
change status, budgets or what clients see.

## Before launch — content only the company can provide

- Logo and real photographs (hero, one per service line, project photos)
- Kenya office address and operating hours, and Nigeria details once the office opens (Website content → Country)
- **Tax rates** for Kenya and Nigeria (Website content → Country). They default to 0%.
- Registration number and KRA PIN (Website content → Identity). They appear under "Company details" on the Contact page.
- Have a lawyer review the Privacy Policy, Terms, Cookie Policy and Refund Policy (staff-only notes in brackets mark the
  review points). Make sure your quotation terms on cancellation, special-order materials and warranty match the Refund
  Policy, and that the 14-day maintenance-plan cancellation it promises is what you want to offer.

## Production deployment

See `deploy/` for Nginx (`nginx.conf` + `kelhonic_proxy.conf`), Gunicorn (systemd) and backup files.

```bash
cp .env.example .env && nano .env && chmod 600 .env    # every value, including SITE_URL, ADMIN_URL and Paystack keys
python manage.py migrate                               # also creates the shared cache table
python manage.py load_initial_content && python manage.py collectstatic --noinput
python manage.py security_audit --deps                 # must end with "0 failed"
sudo chown -R kelhonic:www-data /var/www/kelhonic/media   # Nginx reads public images through the group
sudo cp deploy/kelhonic_proxy.conf /etc/nginx/ && sudo nginx -t
crontab -u kelhonic deploy/crontab.txt                    # daily tasks, nightly backup, 15-minute health watch
sudo systemctl enable --now kelhonic && sudo systemctl reload nginx
```
`manage.py` reads `DJANGO_SETTINGS_MODULE` from `.env`, so commands and cron jobs always use the production settings.
Production refuses to start without a strong `SECRET_KEY` (50+ characters), real `ALLOWED_HOSTS`, a PostgreSQL
`DATABASE_URL` and the Argon2 password hasher. Rate limits and sign-in lockouts use a cache shared by every Gunicorn
worker (a database table by default; set `CACHE_BACKEND` for Redis).

**Before every deploy** run `python manage.py security_audit --deps`. It checks every item below and exits with an
error if anything fails, so you can chain it: `python manage.py security_audit && sudo systemctl restart kelhonic`.

## Security checklist

`python manage.py security_audit` checks these automatically.

- [x] **Hide API keys / check env variables:** secrets only in `.env` (chmod 600, git-ignored); Paystack secret key and KRA key never reach a page; the code is scanned for hard-coded keys
- [x] **Protect admin routes:** owner-only admin at a secret address, behind staff sign-in with lockout, two-step sign-in required for the owner on the live site, optional IP allowlist
- [x] **Proper authentication:** Argon2 password hashing (production refuses to start without it), 10+ character passwords, lockout per account and per IP on dashboard and portal, single-use reset links with no account enumeration, 8-hour sessions, optional two-step sign-in for all staff (`STAFF_2FA_REQUIRED`)
- [x] **Users access own data:** RBAC on every dashboard view (server-side); links are shown only to roles that can open them; technicians see only their own jobs; every portal query scoped to the signed-in client (other clients' IDs return 404)
- [x] **Sanitize forms / block XSS:** Django form validation; templates escape all output; JSON in pages is escaped; Content-Security-Policy with per-request nonces and no inline or third-party scripts; uploads checked by extension, size and file signature; CSV/Excel exports neutralise formula injection
- [x] **Rate limiting:** per-form limits on every public form, sign-in lockouts, shared across workers; Nginx adds per-IP limits on sign-in pages; client IPs taken only from our own proxy, so the limits can't be bypassed with a fake header
- [x] **CORS:** no cross-origin access is granted; other websites can't read pages or call the API
- [x] **Security headers:** CSP, HSTS (1 year, preload), X-Frame-Options DENY, nosniff, Referrer-Policy, Permissions-Policy, Cross-Origin-Opener/Resource-Policy
- [x] **Debug mode:** forced off in production; the audit fails if it's on
- [x] **Update dependencies:** Django 5.2 LTS (security fixes until April 2028); `security_audit --deps` runs pip-audit
- [x] **Unused packages:** every package in `requirements.txt` is used (checked by the audit)
- [x] **Check exposed files:** Nginx refuses hidden files (`.env`, `.git`), database, backup, config and source files; `/media/` serves images only, sandboxed; private uploads and backups live outside the web root with owner-only permissions
- [x] **Secure database:** PostgreSQL with a strong password, a dedicated user, encrypted connection when remote (`DB_SSLMODE`), every request in a transaction, no raw SQL from user input, nightly backups (chmod 600)
- [x] **Hash passwords:** Argon2; recovery codes hashed; no plain-text passwords stored or logged
- [x] **Secrets in git history:** `.env`, databases, uploads and backups are git-ignored; in a git checkout the audit scans the full history for committed keys
- [x] **Safe redirects:** "return to" links accepted only for pages on this site
- [x] Payments: server-side amounts, verified transactions, signed webhooks (constant-time check), idempotent processing, mismatch review
- [x] Immutable audit log; soft deletion/archiving for business and financial records
- [x] Kenya Data Protection Act 2019 / Nigeria Data Protection Act 2023: consent capture, privacy and cookie policies, essential cookies only, retention guidance, data-subject rights contact

## Database backups

`deploy/backup.sh` (nightly, see `deploy/crontab.txt`) dumps PostgreSQL and archives both upload folders, keeping
30 sets on the server. A backup on the same server is lost with the server, so also turn on **off-site copies**:

1. Install rclone (`sudo apt install rclone` or https://rclone.org/install/) and run `rclone config` as the app
   user to add your cloud storage: Google Drive (15 GB free), Backblaze B2 (cheap), Amazon S3, Dropbox or OneDrive.
2. `python manage.py backup_key --generate` and put the key in `.env` as `BACKUP_ENCRYPTION_KEY`.
   **Save a copy in your password manager.** Without it, the off-site backups can't be opened.
3. Set `OFFSITE_REMOTE` in `.env`, e.g. `OFFSITE_REMOTE=b2:kelhonic-backups` or `gdrive:Kelhonic/backups`.

Each night the set is encrypted on the server (AES-256-GCM, so the cloud provider never sees customer data), uploaded
to `OFFSITE_REMOTE/<year-month>/`, checked against the local copy, and copies older than `OFFSITE_KEEP_DAYS` (90) are
removed. Dashboard → System status shows each backup and whether its off-site copy succeeded; failures are emailed.

**Restore** (test this once now, not on the day you need it):
```bash
rclone copy OFFSITE_REMOTE/2026-11/ ./restore/ --include "kelhonic-20261124-021500*"
python manage.py backup_key --decrypt restore/kelhonic-20261124-021500.dump.enc      # refuses a wrong key or damaged file
pg_restore --clean --no-owner -d "$DATABASE_URL" restore/kelhonic-20261124-021500.dump
python manage.py backup_key --decrypt restore/kelhonic-20261124-021500-files.tar.gz.enc && tar -xzf restore/kelhonic-20261124-021500-files.tar.gz
```

## Monitoring and alerts

- **Site down:** create a free [UptimeRobot](https://uptimerobot.com) monitor of type *Keyword* for
  `https://your-domain/healthz/`, keyword `"status": "ok"`, every 5 minutes, alerting your email (and the
  UptimeRobot phone app). The page answers 503 if the database or cache stops responding.
- **Errors:** the site emails `ALERT_EMAILS` (or every owner account) the first time a new kind of error appears, and when
  there are `ERROR_ALERT_THRESHOLD` (10) or more server errors within 10 minutes.
- **Everything else:** `manage.py monitor` (every 15 minutes, see `deploy/crontab.txt`) emails about disk space,
  backups that stopped or failed, an overdue off-site copy, daily tasks not running, and unapplied migrations.
  Each problem is emailed at most once every 6 hours.

## Automatic checks on GitHub

`.github/workflows/ci.yml` runs on every push and pull request, and every Monday:

- the full test suite on PostgreSQL 16 (the same database as the live site), plus checks that migrations and Swahili
  translations are complete;
- a fresh production-style install (migrate, collectstatic), Django's deploy check, and `security_audit --deps`,
  which scans the whole git history for committed keys and the packages for known vulnerabilities.

- the two website checklists on a fresh copy of the site: `site_audit` and `tools/browser_audit.py` (see below).

Deploy only from a commit with a green tick. In GitHub → Settings → Branches you can require both checks to pass before
merging into `main`.

## Google reviews

Add each office's Google review link under Website content → Offices (Google Business Profile → *Ask for reviews*).
Every customer with a paid, finished job then gets the link for the office nearest the job: in the review email, on
the thank-you page and on their job card. Dashboard → Technician performance shows how many opened it.
It goes to **every** customer, whatever rating they gave: Google's rules forbid "selectively soliciting positive
reviews", and breaking them can get all of a business's Google reviews removed.

## Online quote signing

Sent quotations are accepted by signing online: in the client portal, or from the "Review and sign online" link in
the quotation email (no account needed). The client types their full name, can draw a signature, and confirms the
terms. The record keeps the time, IP address, browser and a SHA-256 fingerprint of the exact quotation revision; if
the quotation changes later, the dashboard and PDF say so. The client is emailed a signed PDF. Have your lawyer
confirm this is enough for your largest contracts.

## Technician offline mode

Technicians' job list and job pages are saved on their phone each time they load, and open without signal.
"I've arrived" (with GPS), "Start work", progress updates with photos and "Mark completed" are saved on the phone when
there's no signal (or the request takes longer than 25 seconds) and sent automatically when the phone is back online,
with the time they really happened. The office sees these marked "No signal, sent later". Each saved action has a
unique ID, so it is never recorded twice. Saved page copies are deleted when the technician signs out, or when
someone else signs in on the same phone. "On my way" and pricing need signal.

## Website and legal checklist

Two commands check the public website against a 40-point list (20 website basics, 20 legal basics):

```bash
python manage.py site_audit                       # must end with "0 failed"
python tools/browser_audit.py http://127.0.0.1:8000          # needs `pip install playwright` and a running copy
python tools/browser_audit.py http://127.0.0.1:8000 --dark
```

`site_audit` crawls every public page in English and Kiswahili and checks: no broken links or buttons, a favicon,
unique page titles and meta descriptions, a mobile menu, a clickable logo, phone numbers and emails, the custom 404
page, image sizes, placeholder text, the current copyright year, the four policies (Privacy, Terms, Cookies, Refund)
linked from the footer, consent boxes with a privacy link on every form, no pre-ticked boxes or pressure wording, no
invented reviews or figures, prices that say whether VAT is included, image alt text, a skip link, company details,
the 18+ confirmation on sign-up and job applications, unsubscribe links, font and library licences
(`THIRD_PARTY_NOTICES.md`) and the data request page. `browser_audit.py` adds what needs a real browser: colour
contrast and other WCAG 2.1 AA rules (axe-core), a visible focus ring on every Tab stop, the mobile menu opening from
the keyboard, and no sideways scrolling at 375 px or 1280 px. Run them against a test copy, never the live database.

## Data requests and unsubscribes

People can ask to see, correct or delete their data, or object to its use, at `/privacy/request/` (linked as
"Your data" in the footer, from the Privacy Policy and from the client portal profile). They confirm their email
first; the deadline then starts: 7 days for a copy, 14 days for the rest (Kenya Data Protection (General) Regulations,
2021; change `DATA_REQUEST_DAYS` in settings if your lawyer advises otherwise). Super admins and the managing director
get a notification and work through **Dashboard → Security → Data requests**: download the person's data as JSON,
anonymise it (records tied to invoices, receipts and quotations are kept for tax law, and the reply says so), and
close the request with a message that is emailed to them. Overdue requests are highlighted.

Review-request emails carry an unsubscribe link and the `List-Unsubscribe` one-click headers that Gmail and Outlook
use. Once someone unsubscribes, or their data is deleted, they never get another review request. Invoices, receipts
and job updates are service messages and are still sent.

## Refunds

The Refund Policy at `/refund-policy/` matches how refunds work in the dashboard: a second person approves every refund,
Paystack payments go back through Paystack, other payments by transfer, and the customer is emailed when the refund is
complete.

## 3D home-page hero

The home page hero shows a 3D installation wall: copper water main with a gate valve, sight glass, water meter and
pressure gauge, and an armoured supply cable into a distribution board. When it appears, the valve wheel turns, water
starts moving in the sight glass, the meter spins, the gauge needle rises, the breakers switch on one by one and current
pulses run along the cables. Moving the mouse turns the view a few degrees. Everything is modelled in code with
three.js; there are no model files, and nothing is loaded from other servers.

It only runs where it will run smoothly. `static/js/kp-hero3d-loader.js` (1 KB) loads the 3D code (160 KB compressed)
after the page has finished loading, and skips it on phones and portrait tablets (under 992 px), with reduced motion
or Data Saver on, on 2G/3G connections, and on devices with under 4 GB of memory or fewer than 4 processor cores. The
scene itself gives up on software-only graphics, lowers its resolution, then its glow and shadows, if frames get slow,
freezes on a still frame as a last step, and pauses when the hero is off screen or the tab is hidden. Everyone else
sees the normal hero photo, which also stays underneath the 3D scene until its first frame is ready.

Testing switches (add to the home page address): `?hero3d=force` runs it on any machine, `?hero3d=debug` logs its
decisions to the browser console, `?hero3d=off` turns it off. A visitor's browser can be opted out permanently with
`localStorage.setItem("kp-3d", "off")`.

To change the scene, edit `frontend/hero3d/main.js` and rebuild (needs Node.js 18+ on your computer, not the server):

```bash
cd frontend && npm ci && npm run build      # writes static/js/kp-hero3d.js; commit it
```

## Hosting on Render

See `deploy/RENDER.md`: `render.yaml` sets up the database, website, disk and scheduled jobs in one step.

## Request a technician now (Uber-style)

Customers tap **Request a technician now** (home page, Find a Technician, or `/request/`), choose electrician or
plumber, say what's wrong and drop a pin ("Use my location" or tap the map).

- **Matching** (`apps/network/dispatch.py`): the 3 nearest *available*, verified technicians for that trade get an
  offer at the same time, with 75 seconds to answer. Distance uses the technician's phone position when they're
  Available with the field app open (internal only, latest point only, deleted when they go Offline), otherwise their
  service area. If nobody accepts, the next nearest are asked, searching 15, 30, 60 and 120 km. When the rounds run out,
  operations and the managing director are alerted to call the customer (**Dashboard → Customer requests**, red badge).
- **First to accept wins**: a normal field job is created (source "Customer booking"), the technician goes straight to
  "on the way", sees the customer's exact address and phone, and everything after that (pricing, office approval,
  payment to Kelhonic only, receipts) is the existing job flow. Others get "taken by another technician".
- **Live map**: the customer's page turns into the job card with the technician's photo, rating, Call/WhatsApp, a
  moving marker, "5 min · arrives about 14:32", and reloads by itself on arrival.
- **Alerts**: technicians get an urgent phone notification per offer (stays on screen, vibrates) plus a chime in the
  open field app; customers get "on the way", "almost there" and "has arrived" on their phone (if they tap "Alert me",
  no account needed) and by email if they gave one. Phone alerts need `VAPID_PUBLIC_KEY` and `VAPID_PRIVATE_KEY`.
- Settings: `REQUEST_NOW` in `config/settings/base.py` (offer time, technicians per round, search distances).
  There's no background worker: the customer's page, the field app and the 15-minute monitor move requests along.

## Prices, bookings, chat, SMS, phone sign-in, referrals, M-Pesa payouts, Android app

**Price guide and night/weekend rates** — Dashboard → Website content → *Price guide* and *Night & weekend rates*.
Typical prices show on `/prices/` and on the request form (customers tap the closest job to see the range).
The starting prices and the two rates (Night +30% 20:00–06:00, Sunday +20%) are examples, **hidden/off until you
review them** ("Show all prices" button; tick "Charge this rate"). An active rate is shown before the customer
confirms, saved on the request, and added automatically as its own line when the technician sends the price.

**Book for later** — on the request form customers choose *Now* or *Book for later* (day + 2-hour slot, up to 14 days
ahead, at least 2 hours from now). Bookings go to the nearest technicians covering that area at 6 pm the evening before
(they don't need to be online, and anyone with another job near that time is skipped); each has 30 minutes to accept.
Both sides get a reminder an hour before; the technician taps *On my way* and live tracking starts as usual.
Settings: `REQUEST_NOW` in `config/settings/base.py`.

**Book the same technician again** — "Book … again" on the job card and in *My jobs* asks that technician first, alone;
if they can't, the request goes to the nearest as usual.

**Chat** — on the customer's job card, the technician's job page and the office job page. Phone alerts for new
messages; read-only 7 days after the job is confirmed.

**SMS (Africa's Talking)** — set `AFRICASTALKING_USERNAME` and `AFRICASTALKING_API_KEY` in Render. Texts go out when a
technician accepts, a booking is received/confirmed, the visit reminder, the technician leaves for a booking, nobody
was free, referral rewards and sign-in codes. Max 8 per number per day. Dashboard → *Text messages* shows every SMS and
the cost. Without the key nothing is sent (alerts still go by phone notification and email).

**Customers sign in with their phone** — `/portal/login/phone/`: a 6-digit code by SMS (or by email to the address on
their past requests if SMS is off), 10 minutes, 5 tries. *My jobs* lists every job with the job card, invoice,
warranty and *Book again*.

**Refer a friend** — client portal → *Refer a friend*: a code and a WhatsApp/SMS share link (`/request/?ref=CODE`).
A first-time customer gets `REFERRAL_AMOUNTS` (KES 200 / NGN 2,000) off their first job; once it's paid the friend gets
the same as a credit that comes off their next job. Kelhonic pays both: technicians' payouts are worked out as if the
discount wasn't there (`FieldJob.promo_discount`).

**M-Pesa payouts** — set the `MPESA_*` values (Safaricom Daraja, B2C enabled on your shortcode;
`MPESA_CALLBACK_SECRET` is generated by Render). Dashboard → *Payouts* → *Pay by M-Pesa* sends the technician's share
to their M-Pesa number (technician profile → *M-Pesa number for payouts*, else their call number). The payout is marked
paid with the M-Pesa code when Safaricom confirms; failures show the reason. Kenyan shilling payouts only.

**Android app (Google Play)** — see `docs/google-play.md` (PWABuilder package, `ANDROID_PACKAGE_NAME`,
`ANDROID_SHA256_FINGERPRINTS`, store listing text and data-safety answers).

## Search engines (SEO)

Built in, nothing to install:

- **Structured data (JSON-LD)** on every public page: the company, each office as a local Electrician and Plumber business (address, map point, phone, opening hours), the website, breadcrumbs, plus Service (service pages), FAQPage (FAQ), JobPosting (open vacancies, for Google for Jobs), BlogPosting (tips) and project details. Town pages keep their own Service and FAQ data. Code: `apps/website/seo.py`.
- **Share previews** for WhatsApp, Facebook, LinkedIn and X: each page shares with its own title, description and image (`static/images/og-default.png`, or the service, project or article photo).
- **Canonical address, English/Kiswahili hreflang (with x-default)**, sitemap at `/sitemap.xml`, `robots.txt`, RSS feed of tips at `/tips/feed/`.
- **Private areas are never listed**: the dashboard, client portal, admin, payment, job cards and tracking pages send `X-Robots-Tag: noindex` (`apps/website/middleware.py`).
- **Opening hours** for offices are read from the office's "Operating hours" field when written like `Mon–Fri: 8:00–17:00`.

After the site is live:

1. Google Search Console → add the site → choose **HTML tag** → copy only the `content="…"` code into Render → Environment → `GOOGLE_SITE_VERIFICATION`. Verify, then submit `https://<your-domain>/sitemap.xml`.
2. Same for Bing Webmaster Tools → `BING_SITE_VERIFICATION` (or import from Google Search Console).
3. Create a Google Business Profile for Nairobi and for Maralal using exactly the same name, address and phone as the website.

## Forgot password and email

**Email on Render (free plan):** Render's free plan blocks normal mail servers (SMTP), so the site sends email
through **Brevo's web API** instead (free, 300 emails a day):
1. Sign up at brevo.com (free). Under **Senders, domains & dedicated IPs** add and verify the address emails come from
   (e.g. `info@getkelhonic.com`, or your Gmail).
2. **SMTP & API → API keys → Generate a new API key.**
3. In Render → Environment add `BREVO_API_KEY` = the key, and `DEFAULT_FROM_EMAIL` =
   `Kelhonic Power & Plumbing <the verified address>`. Save; Render redeploys.
On a paid Render plan or another host, a normal mail server (`EMAIL_HOST`, `EMAIL_HOST_USER`, …) works too.

**Forgot password, three ways:**
- **By email:** "Forgot password?" on the staff sign-in (`/dashboard/login/`) and client sign-in (`/portal/login/`).
  Each page only resets its own kind of account; the link works once and lasts 2 hours. Staff emails include the username.
  Until email is switched on, the pages say so instead of pretending a link was sent.
- **Staff, from a manager:** Dashboard → Users → the person → *Email a reset link* or *Set a temporary password*
  (shown once, easy to read over the phone; they must choose their own at the next sign-in and are signed out everywhere).
- **Clients, from the office:** Dashboard → Clients → the client → *Get a link to send by WhatsApp or SMS*.

**Recover the owner account** (forgot password and email not working): in Render → Environment set
`OWNER_PASSWORD` to a new strong password and add `OWNER_PASSWORD_RESET` = `yes`. Save and wait for the deploy,
sign in with the new password, then **delete `OWNER_PASSWORD_RESET`**. Two-step sign-in still applies: use a recovery
code if you lost your phone.

## Owner-only admin dashboard

The Django admin (back office) is restricted to the platform owner:

- Only **active superusers** can open it. Staff with the "Super Admin" dashboard role are refused (403).
- Its address is secret: set `ADMIN_URL` in `.env` (a random path is already generated there). Keep it private.
- The admin has no login page of its own; it sends you to the staff sign-in page, which has lockout after
  repeated failures and audit logging, then returns you to the admin.
- Optional: `ADMIN_ALLOWED_IPS=1.2.3.4,5.6.7.8` hides the admin (404) from every other IP address.
- Other staff cannot edit, deactivate or reset the owner's account from the staff dashboard.

Create your owner account (and remove superuser rights from anyone else):

```bash
python manage.py create_owner --username daniel --email you@example.com --first-name Daniel
python manage.py create_owner --list      # check who has owner rights
```

Once signed in as the owner you get an **Admin dashboard** button in the staff dashboard sidebar, and a small
owner bar (Admin dashboard · Staff dashboard) on the public website that only you can see.
