# Deploying to Render

Two blueprints:

- `render.yaml` (in use): **free** demo hosting, no card. The site sleeps after ~15 minutes without visitors (the
  next visit takes about a minute), Render deletes the free database after 30 days, uploads are lost when the site
  restarts, and there are no scheduled jobs. Fine for showing the platform; not for real customers or payments.
- `deploy/render.paid.yaml`: the **paid** setup described below. To switch, move it to the repository root as
  `render.yaml` (replacing the free one), push, and apply the Blueprint again in Render.


The paid blueprint describes everything Render needs: a PostgreSQL 16 database, the website (Gunicorn, with a 2 GB disk
for uploaded photos and documents) and two scheduled jobs (health check every 15 minutes, daily tasks at 05:30
Nairobi time). All in the Frankfurt region, the nearest to Kenya and Nigeria.

Approximate cost: website Starter $7/month + 2 GB disk $0.50 + database basic-256mb about $6 + two scheduled jobs
(billed per minute of running, usually under $1 each). Render's free plan can't be used for the real site: it has
no disk (uploads disappear) and the free database is deleted after 30 days.

## First deploy

1. Render dashboard → **New → Blueprint** → connect GitHub → pick this repository → **Apply**.
2. Render asks for the values marked `sync: false`. Fill in:

   | Name | Value |
   |---|---|
   | `SITE_URL` | `https://kelhonic-power-plumbing.onrender.com` (or your own domain later) |
   | `ADMIN_URL` | a secret path ending in `/`, e.g. `owner-k3x9p2m7q1z4/` — the Django back office lives there |
   | `PAYSTACK_PUBLIC_KEY`, `PAYSTACK_SECRET_KEY` | **test keys** (`pk_test_…`, `sk_test_…`) until you are ready to take real payments |
   | `EMAIL_HOST`, `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD`, `DEFAULT_FROM_EMAIL` | your SMTP details; leave empty to start (emails are then only written to the log) |
   | `ALERT_EMAILS` | where health alerts go, e.g. `you@example.com` |
   | `OWNER_USERNAME`, `OWNER_EMAIL`, `OWNER_PASSWORD` | the owner account, created on the first deploy |
   | `DEMO_CLIENT_EMAIL`, `DEMO_CLIENT_PASSWORD` | a demo client-portal account (optional) |

3. The first build takes about 5 minutes. Before the site goes live, Render runs `deploy/render-predeploy.sh`:
   database migrations, the standard company content, and the two accounts (only if they don't exist yet, so later
   deploys never reset a password).
4. Open the site. Sign in:
   - Owner and staff: `/dashboard/login/`. The owner is asked to set up two-step sign-in with an authenticator app
     (Google Authenticator, Microsoft Authenticator, Authy) on first sign-in.
   - Django back office: `/<ADMIN_URL>` (owner only).
   - Client portal: `/portal/login/` with the demo client's email and password.
5. After the first successful deploy, delete `OWNER_PASSWORD` and `DEMO_CLIENT_PASSWORD` from the service's
   Environment tab. They are only needed once.

## Later

- Every push to the main branch deploys automatically, after GitHub's checks.
- Your own domain: service → Settings → Custom Domains. Then add the domain to `ALLOWED_HOSTS` and
  `CSRF_TRUSTED_ORIGINS` (e.g. `.onrender.com,kelhonicpower.co.ke` and `https://*.onrender.com,https://kelhonicpower.co.ke`)
  and update `SITE_URL`.
- Paystack webhook URL (Paystack dashboard → Settings → API Keys & Webhooks): `https://<your site>/portal/payments/paystack/webhook/`.
- Backups: Render backs up the paid database daily (`BACKUPS_MANAGED_BY_HOST=True` stops the health check from
  expecting the server's own backup script). For an extra off-site copy, see "Off-site backups" in the README.
