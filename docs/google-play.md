# Kelhonic on Google Play (Android app)

The website is already an installable app (PWA). Google Play accepts it as a **Trusted Web Activity**: a small
Android wrapper that opens the live site full-screen. Every website update reaches the app instantly; there is
no separate app code to maintain.

## What's already done in the site
- Web app manifest with name, icons (including a 512 px maskable icon), colours and shortcuts
  (Request now, Book for later, Find an electrician/plumber, My jobs, Technician field page).
- `/.well-known/assetlinks.json` — switches on automatically once `ANDROID_PACKAGE_NAME` and
  `ANDROID_SHA256_FINGERPRINTS` are set in Render. It proves to Android that the app and the site belong together,
  so the app shows no browser address bar.
- Offline pages, push notifications, HTTPS, privacy policy at `/privacy/` (all required by Play).

## Steps (all from a phone browser)
1. **Make the Android package:** open https://www.pwabuilder.com, enter the live site address, tap **Package for
   stores → Android → Generate**. Package ID suggestion: `com.getkelhonic.powerplumbing`.
   Download the zip. It contains the `.aab` file to upload, a **signing key** and a `assetlinks.json` file.
   **Keep the signing key and its passwords safe** (e.g. Google Drive, private) — every future update needs them.
2. **Connect the app to the site:** in Render → Environment add
   - `ANDROID_PACKAGE_NAME` = the package ID from step 1
   - `ANDROID_SHA256_FINGERPRINTS` = the `sha256_cert_fingerprints` value from the zip's `assetlinks.json`
     (after Play App Signing is on, also add Google's fingerprint from Play Console → Setup → App signing,
     separated by a comma).
   Check `https://<your-site>/.well-known/assetlinks.json` shows them.
3. **Google Play developer account:** https://play.google.com/console — one-time US$25.
   Use an **organisation** account for Kelhonic Power & Plumbing Solutions Ltd (needs a free D-U-N-S number).
   New *personal* accounts must first run a closed test with at least 12 testers for 14 days before going public.
4. **Create the app** in Play Console, upload the `.aab` under a release, fill in the store listing below,
   the content rating questionnaire, the data safety form (see below) and the privacy policy URL.

## Store listing text
**App name:** Kelhonic Power & Plumbing

**Short description (80 characters max):**
Verified electricians & plumbers in Kenya and Nigeria. Request now or book later.

**Full description:**
Need an electrician or a plumber? Kelhonic sends a verified, uniformed technician from our own team.

• Request a technician now — the nearest available technician accepts and you follow them on the map
• Book for later — pick a day and time; we confirm your technician the evening before
• See typical prices before you ask, and any night or Sunday rate before you confirm
• Chat with your technician on the job card
• Approve the price and pay Kelhonic securely online (M-Pesa, card) — never cash to the technician
• Official receipts, workmanship warranty and your job history in one place
• Refer a friend and you both save on your next job

Electrical: wiring, faults, sockets and lighting, water heaters, solar and backup power.
Plumbing: leaks, blocked drains, toilets, water tanks and pumps, bathroom fittings.

Offices in Nairobi and Maralal. Serving Kenya and Nigeria.

**Category:** House & Home (or Business). **Contact email:** the company email. **Privacy policy:** `/privacy/`.

## Data safety form (answers that match how the site works)
- Collects: name, phone number, email (optional), approximate and precise location (only when the customer shares
  it for a request), messages in the job chat, purchase history (invoices). Technicians: precise location while
  Available or on the way to a job.
- Purpose: app functionality, customer support, fraud prevention. Not sold, not used for advertising.
- Encrypted in transit: yes (HTTPS). Customers can ask for deletion through the privacy page.

## Screenshots
Take them on the phone from the live site: home page, Request a technician, the live map on a job card,
the Prices page, and My jobs.
