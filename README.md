# Lisa Apartments & Airbnb Tenwek

## Brand styling
The supplied guest-feedback poster is the visual reference. The website uses warm ivory (#F8F0DF), champagne gold (#B88A32), dark chocolate (#382416), and soft beige (#EBD9B8), with elegant hospitality styling.

A Flask accommodation website using TiDB Cloud's MySQL-compatible interface, with:
- Responsive hospitality website with apartment listings, booking guidance and guest FAQs
- Date-aware booking enquiry form with optional check-in/check-out times and stay-length feedback
- Admin-managed Standard Rooms and Economy Rooms categories, individual room inventory, rates, discounts, amenities and Cloudinary photo galleries
- Admin-managed website logo and favicon uploads to Cloudinary
- Admin-managed homepage copy, business contact details and FAQs
- Booking request form (requests are pending until management confirms)
- WhatsApp enquiry link
- Contact enquiry form
- Admin dashboard for bookings, enquiries, apartment visibility and admin accounts
- Database tables created and checked automatically from `schema.sql`
- Apartment search and sorting
- Guest capacity limits and date-aware availability checks
- Unique booking references for guest and admin tracking
- Security headers and sitemap/robots metadata

Admins can upload JPG, JPEG, PNG, WebP, GIF or AVIF photos (up to 8 MB each, 8 per upload). Homepage and apartment slideshows automatically use the number of photos in each gallery. Logo images support the same formats; favicons accept ICO or PNG. Uploads go directly to Cloudinary under `lisa-apartments/rooms`, `gallery`, `logo` or `general`; TiDB stores each secure URL and Cloudinary public ID. Administrators can replace or delete images from the dashboard.

Set the following environment variables locally or in the Render service. Never commit credentials:
- `CLOUDINARY_CLOUD_NAME`
- `CLOUDINARY_API_KEY`
- `CLOUDINARY_API_SECRET`

`CLOUDINARY_URL` is still accepted for backward compatibility, but the three separate variables above are recommended. Existing database rows are preserved. On startup, the app adds the nullable `public_id` columns to older image tables if needed. Run `python migrate_images_to_cloudinary.py` once while the old local upload files are available to migrate recoverable images; the script leaves local files and database records intact and reports any missing files. New uploads never use Render's local filesystem.

## 1. Requirements
- Python 3.10+
- TiDB Cloud (Serverless or Dedicated) or compatible MySQL
- VS Code (recommended)

## 2. Setup (Windows PowerShell)
```powershell
cd C:\path\to\lisa_apartments_website
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
```
Edit `.env` and enter the TiDB Cloud endpoint, port (`4000`), username, password and database name, a strong `SECRET_KEY`, the three Cloudinary variables, and public phone/email and WhatsApp number (international format without `+`, e.g. 2547XXXXXXXX). Configure `DB_SSL_CA` to the path of the CA certificate downloaded from TiDB Cloud. For local MySQL, use port `3306`. `DB_PASSWORD` is the database password, not the admin password entered when running `create_admin.py`.

## 3. Create admin account
```powershell
python create_admin.py
```
Choose a strong unique password. Do not share the admin credentials.
The helper creates the database and tables from `schema.sql` automatically. The database user must have permission to create databases and tables. The app also checks the schema on its first request, including adding `public_id` columns to legacy image tables.

If the database reports `Access denied ... (using password: NO)`, `DB_PASSWORD` is empty or `.env` was not loaded. Set it to the database user's password in `.env`, then run `python create_admin.py` again. The MySQL Connector dependency is installed with `python -m pip install -r requirements.txt`.

## 4. Run
```powershell
python app.py
```
Open http://127.0.0.1:5000

Admin: http://127.0.0.1:5000/admin/login

## 5. Before going live
- Upload real, owner-approved property photographs in the admin dashboard.
- Confirm apartment names, nightly rates, amenities, guest capacity and policies.
- Confirm business phone, WhatsApp number, email and public location. The Contact page map is pinned to the supplied Google Maps listing for Lisa Apartments & Airbnb Tenwek.
- Set a strong SECRET_KEY; set FLASK_DEBUG=0.
- Deploy behind HTTPS using a production WSGI server (e.g. Waitress on Windows or Gunicorn on Linux).
- Configure database backups, server firewall and strong admin password.
- Keep Cloudinary credentials private and retain backups of original photos.
- Add a privacy notice and booking/cancellation policy.
- Online booking requests remain pending until management confirms them. A suitable individual room is assigned when a request is submitted and overlapping pending or confirmed reservations are blocked; no online payment is collected.

## 6. Existing image migration
Before the next Render redeploy, copy any recoverable files from the old instance or backup into `static/uploads` (the repository currently includes eight local JPEG files), configure Cloudinary and TiDB credentials, then run:
```powershell
python migrate_images_to_cloudinary.py
```
The script updates only rows whose local files exist, stores the returned secure URL and public ID, and retains every original file and database record. It prints a `SKIP` line for local paths whose files cannot be found. Files that existed only on Render's ephemeral filesystem and are absent from this checkout, a backup, or Cloudinary cannot be recovered; re-upload those images through the admin dashboard.

## 7. Render deployment
Set the Render build command to `pip install -r requirements.txt` and the start command to `gunicorn wsgi:app --bind 0.0.0.0:$PORT`. The WSGI entry point starts the in-process background scheduler. An optional Render Cron Job can run `python scheduled_reports.py` for scheduled processing while the web service is asleep; configure it as described in the email/reporting section. Configure these service environment variables:

| Variable | Value |
| --- | --- |
| `CLOUDINARY_CLOUD_NAME` | Cloudinary cloud name |
| `CLOUDINARY_API_KEY` | Cloudinary API key |
| `CLOUDINARY_API_SECRET` | Cloudinary API secret |
| `DB_HOST` | TiDB Cloud host/endpoint |
| `DB_PORT` | `4000` |
| `DB_USER` | TiDB database user |
| `DB_PASSWORD` | TiDB database password |
| `DB_NAME` | `lisa_apartments` (or your existing database name) |
| `DB_SSL_CA` | Absolute path to the TiDB CA certificate mounted as a Render Secret File, e.g. `/etc/secrets/isrgrootx1.pem` |
| `SECRET_KEY` | A long, random Flask secret |
| `FLASK_DEBUG` | `0` |
| `SESSION_COOKIE_SECURE` | `1` |
| `PUBLIC_SITE_URL` | Canonical public HTTPS origin, e.g. `https://your-domain.example` |
| `GOOGLE_SITE_VERIFICATION` | Optional HTML verification token for Search Console URL-prefix property |
| `EMAIL_PROVIDER` | Optional initial provider, `brevo`, `smtp`, `resend` or `gmail`; defaults to `brevo` and can be changed in Admin → Email settings |
| `EMAIL_ENCRYPTION_KEY` | Fernet key that encrypts Brevo API keys and other email provider credentials saved in Admin → Email settings |
| `SMTP_HOST` | Optional default SMTP server; can also be set in Admin → Email settings |
| `SMTP_PORT` | Optional SMTP port; defaults to `587` |
| `SMTP_ENCRYPTION` | Optional `starttls` or `ssl`; defaults to `starttls` |
| `SMTP_USERNAME` | Optional SMTP login username |
| `SMTP_SENDER_EMAIL` | Optional sender email |
| `SMTP_SENDER_NAME` | Optional sender display name |
| `SMTP_PASSWORD` | Optional legacy SMTP password fallback; prefer entering it in Admin |
| `SMTP_TIMEOUT` | Optional SMTP timeout in seconds; defaults to `20` |
| `RESEND_API_KEY` | Optional Resend API key fallback; the encrypted dashboard key takes priority |
| `RESEND_FROM_EMAIL` | Optional default Resend sender address; Admin → Email settings can override it |
| `BREVO_SENDER_EMAIL` | Optional initial Brevo sender email; Admin → Email settings can override it |
| `BREVO_WEBHOOK_TOKEN` | Optional high-entropy secret used to authenticate Brevo delivery webhooks |
| `GMAIL_SENDER_EMAIL` | Optional Gmail API sender fallback; Admin → Email settings can override it |
| `EMAIL_TIMEOUT` | Optional HTTPS email provider read timeout in seconds; defaults to `SMTP_TIMEOUT` or `20` (connect timeout is 5 seconds) |

`BUSINESS_NAME`, `PUBLIC_PHONE`, `PUBLIC_EMAIL`, `WHATSAPP_NUMBER` and `LOCATION_TEXT` are optional environment settings. To test and prepare a deployment from PowerShell:
```powershell
python -m pip install -r requirements.txt
python -m unittest discover -s tests -v
python -m compileall -q .
python migrate_images_to_cloudinary.py
git push origin (git branch --show-current)
```
The last command triggers Render's connected-branch deployment when automatic deploys are enabled. Run the migration command only after configuring the live TiDB and Cloudinary credentials.

## 8. Booking notifications, inquiries and reports
The **Admin → Email settings** panel lets a super administrator select Brevo, SMTP, Resend, or Gmail API, set sender, reply-to, and notification recipients, and enter provider credentials. Credentials are encrypted with Fernet before storage in TiDB and are never returned to the browser. Before saving dashboard credentials, generate a Fernet key with `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"` and set `EMAIL_ENCRYPTION_KEY` in the Render web service. Keep this key stable and backed up; losing or changing it makes saved credentials undecryptable. `EMAIL_CREDENTIAL_ENCRYPTION_KEY` is accepted as a backwards-compatible alias. The selected provider is used explicitly—delivery failures do not silently switch providers. New installations default to Brevo, which sends through HTTPS on port 443. Resend requires a verified sending domain. Gmail API sends over HTTPS and does not require the user to own a domain.

To configure Brevo:
1. In Brevo, create an API key with transactional-email access and add/verify an active sender address.
2. Set `EMAIL_ENCRYPTION_KEY` on the Render web service, deploy, and open **Admin → Email settings** as a super administrator.
3. Select **Brevo API**, enter the API key, verified sender email and display name, optional reply-to, and all administrator notification addresses. Save. The API key is encrypted before storage in TiDB; the form never returns the saved key.
4. Enter a test recipient and click **Test email configuration**. The app checks that the key can list senders and that the configured sender is active before sending the test message. Tests are limited to three per administrator every 15 minutes.

The Brevo delivery webhook is optional but recommended for actual inbox delivery state. Set a high-entropy `BREVO_WEBHOOK_TOKEN` on the Render web service. In Brevo, create a transactional email webhook targeting `https://lisa-apartments.onrender.com/webhooks/brevo`, subscribe to `delivered` and the bounce/block/error events you want to track, and add the custom header `X-Brevo-Webhook-Token` with the same token value. The endpoint rejects requests without that header. Until a webhook reports `delivered`, the Email Logs show the request as `Sent` with delivery state `accepted`; API acceptance is not reported as inbox delivery. Delivery events are matched by Brevo message ID and repeated webhook posts are idempotent.

To configure Gmail API without a custom domain:
1. In Google Cloud Console, create/select a project and enable **Gmail API**.
2. Configure the OAuth consent screen and add the Google account that will send email as a test user if the app remains in Testing.
3. Create an OAuth client. For use with Google's OAuth Playground, add `https://developers.google.com/oauthplayground` as an authorized redirect URI.
4. In [Google OAuth Playground](https://developers.google.com/oauthplayground), open settings, enable **Use your own OAuth credentials**, enter the OAuth client ID and secret, authorize `https://www.googleapis.com/auth/gmail.send`, and exchange the authorization code for tokens.
5. In **Admin → Email settings**, select **Gmail API**, set the sender email to the connected Gmail account (or a send-as alias configured in Gmail), then enter the OAuth client ID, client secret, and refresh token. Save and send a test email.

Google OAuth apps left in Testing can have refresh tokens expire after seven days for Gmail scopes, so this is suitable for initial testing but may need the OAuth app published/verified for ongoing production use. Keep the encryption key stable. Gmail API credentials are stored in TiDB encrypted; blank credential fields retain existing saved values, and the clear checkbox removes all saved Gmail OAuth credentials.

The panel supports enabling/disabling notifications, a test email to a specified recipient, provider configuration status, last test status, last provider acceptance, and the most recent safe error. Booking, inquiry, status-change, and report messages share the same email engine. Delivery logs store provider, provider message ID, HTTP response code, request status, webhook delivery state, failure reason, and retry count. Brevo errors distinguish invalid keys, sender verification, account restrictions and transient API failures. Application-level unique event references prevent concurrent duplicate sends; a Brevo custom header carries the same reference for event correlation. A network timeout with an ambiguous Brevo outcome is not automatically retried; verify Brevo activity before manually retrying to avoid duplicate messages.

Deployment/configuration sequence: (1) set a stable `EMAIL_ENCRYPTION_KEY` on the Render web service; (2) set `EMAIL_PROVIDER=brevo` if this is a fresh deployment and start the web service with `gunicorn wsgi:app --bind 0.0.0.0:$PORT`; (3) deploy so additive schema changes run; (4) sign in as a super administrator and configure Brevo in **Admin → Email settings**; (5) save and send a test email; (6) confirm the provider request status, HTTP response code, and message ID in Email Logs. For a Render Cron Job that sends the previous month's reports at 08:00 Africa/Nairobi on day one, use the command `python scheduled_reports.py` with schedule `0 5 1 * *` (Render cron schedules use UTC). Copy the TiDB settings, `EMAIL_ENCRYPTION_KEY`, and `EMAIL_TIMEOUT` to that Cron Job; the encrypted Brevo key is loaded from TiDB. The web service's in-process scheduler also uses the same database lock and monthly-run deduplication, preventing concurrent duplicate reports. Render Free may suspend the web service while idle; a Cron Job can run independently. To switch providers, select the new provider, configure its credentials, and test—there is no automatic provider fallback.

Booking requests remain pending until an administrator acts. A guest with an email address receives an acknowledgement. Configured administrators receive a request notification with expiring, single-use approve/reject links; opening a link does not change a booking, and the confirmation form requires a CSRF-protected POST. The raw action tokens are not stored in email logs. Changing booking status records an audit-history row and sends status notifications where configured. Rejection requires a reason. The existing `Confirmed` status remains supported for older rows.

Contact and accommodation inquiries now retain optional email, subject, category and status. Administrators can mark an inquiry New, In Progress, Responded or Closed. Reports can be filtered by today, this week, this month, last month or a custom period, viewed in the dashboard, printed, exported to XLSX/PDF, or emailed to the configured administrator recipients. Accommodation reports include room counts and statuses, booking totals, discounted requests, saved booking value and booked room-night occupancy for the selected period. Report periods and the monthly trigger use `Africa/Nairobi`. Booking value is a snapshot of the saved nightly rate at request time; historical requests without a saved value remain unknown. There is no payment ledger, so reports do not represent money actually received. Check-in/out and booked-night totals describe reservations and are not proof of physical occupancy. Delivery logs use deduplication and retry backoff; SMTP cannot guarantee exactly-once delivery if the mail server accepts a message just as the connection fails, so check the log before manually retrying an ambiguous delivery.

### Standard and Economy room inventory
The public site displays only the two active room categories, initially **Standard Rooms (1–20, KSh 4,000 per room/night, maximum 2 guests per room)** and **Economy Rooms (21–30, KSh 2,000 per room/night, maximum 1 guest per room)**. Super administrators and content managers can edit the category names, ranges, rates, guest capacity, amenities, descriptions, visibility, discount settings and Cloudinary photo galleries in **Admin → Apartments**. Economy capacity cannot exceed 1 guest per room and Standard capacity cannot exceed 2. Room totals update from the range; each numbered room can be marked Available, Occupied, Reserved, Under maintenance or Inactive. Categories support percentage or fixed KSh discounts with inclusive start and expiry dates.

The booking form lets guests choose a category, room count, dates and guest count, and shows a live price/capacity breakdown. Capacity is the configured maximum guests per room multiplied by the number of rooms. The total is the current per-room nightly price multiplied by room count and nights; the guest count does not multiply the rate. The server validates all values, reads prices and capacity from TiDB and recalculates the total before saving. It locks and assigns each selected room in the booking transaction, and overlapping Pending, Confirmed or Approved requests cannot take any assigned room. Requests remain Pending for management review and do not imply a booking confirmation. The admin Reports section includes accommodation totals and an **Export accommodation Excel** action with category and monthly revenue sheets.

The database changes are additive: existing apartments and bookings remain, category/discount and booking price/count snapshots are added, and `apartment_rooms` and `booking_rooms` records are seeded/backfilled idempotently. Existing records are not deleted. Historical booking rows whose old apartment name clearly identifies a room (for example, `Room 7`) are linked to that room; other old bookings keep their original apartment relationship and remain untouched. HTTPS Cloudinary photos attached to recognized legacy room listings are copied into an empty matching category gallery; original image records and URLs remain intact, and non-Cloudinary/local paths are not copied. Email and audit logs are retained. Before deploying, take a TiDB backup and grant the app user the required schema migration and data-write privileges. The web service applies the migration on its first database connection after deployment. No new environment variables or Python dependencies are required for room categories and reporting; the existing TiDB, Cloudinary and Render settings continue to apply.

### Backward-compatible database update
No separate manual migration command is required. The existing `ensure_schema()` routine applies additions in `schema.sql` and `database.py` the first time the web service connects after deployment. It adds booking value, inquiry fields and status support, plus tables for action tokens, status history, email delivery logs, monthly report runs, test-email rate limits and the background-task lock; it also adds provider, provider message ID, HTTP status, delivery status, delivered timestamp, and a message-ID lookup index to existing email logs. These changes preserve existing bookings, inquiries and settings. Historical booking values remain unknown, and past status changes cannot be reconstructed; the audit history starts with new requests and future status changes. Take a TiDB backup before deploying schema changes and ensure the database user has the required `ALTER`, `CREATE`, `INDEX` and data-write privileges. The repository schema and migration logic were reviewed, but this development environment did not connect to live TiDB or send live email.

### In-process background scheduler
The WSGI entry point `wsgi.py` starts a daemon scheduler inside the Render web service. Every five minutes it retries due email deliveries, sends the previous month's report after 08:00 Africa/Nairobi on the first day (or the next time the service wakes), and archives expired system/audit logs. A TiDB lock prevents multiple runners from processing the same scheduled batch concurrently. On Render Free, the web service may sleep while idle; a Render Cron Job can independently run `python scheduled_reports.py` on the first of each month at 05:00 UTC (08:00 Africa/Nairobi) using the same TiDB and `EMAIL_ENCRYPTION_KEY` settings. The Cron Job and in-process scheduler share the lock and monthly-run deduplication. Provider credentials remain in the shared TiDB `site_settings` table. Expired records are moved transactionally to `system_logs_archive` and `audit_logs_archive` before removal from active tables. Retention defaults to 90 days; a super administrator can change the values in Admin → System Health, or set 0 to retain active records indefinitely.

### AI assistant configuration
To use the Gemini Developer API, set `AI_PROVIDER=Gemini`, `GEMINI_API_KEY`, and `AI_MODEL=gemini-3.5-flash-lite` in Render. Create the key in Google AI Studio for the intended Google Cloud project; the SDK uses API-key authentication, not Vertex AI credentials. The selected model is also editable in Admin → AI Settings. Existing saved admin settings take precedence over environment defaults, so select **Google Gemini** and set the model there when switching an existing database from OpenAI.

The official `google-genai` SDK uses Gemini's Interactions API and server-side function calls for live availability, booking preparation, and consent-based management escalation. `gemini-3.5-flash-lite` is currently stable, supports function calling, and lists free-tier input/output pricing in Google's Gemini Developer API documentation. Free-tier prompts may be used by Google to improve products; use a paid tier if that data handling is not acceptable. The Google Cloud project number identifies the project associated with the API key; it does not require Vertex AI configuration.

OpenAI remains supported by setting `AI_PROVIDER=OpenAI` with `AI_API_KEY`; the default OpenAI model remains `gpt-4o-mini`. OpenAI-compatible providers use `AI_PROVIDER=OpenAI-compatible`, `AI_API_KEY`, an HTTPS `AI_BASE_URL`, and a model that supports chat-completions tool calling. Never commit or enter any API key in the admin form or database. In Admin → AI Settings, configure the provider/model, assistant personality, welcome message, escalation email and conversation limit. The page shows key configuration, the most recent request status and recent usage; Admin → AI Conversations shows per-conversation token usage and escalation/error status.

The assistant uses recent chat history and persisted booking details from `ai_conversations.booking_state` with current apartment/FAQ/photo data. Natural stay dates are interpreted against the server's Africa/Nairobi date (including DD/MM/YYYY numeric dates), and the booking form, availability endpoint, and AI all use the same date validator. Once dates and guest count are known, the server checks live listing capacity and overlapping pending/confirmed/approved bookings before Lisa presents prices and facilities. Lisa reuses previously supplied details, asks only for missing booking information, and requires a valid guest email address before preparing a booking request; email values are taken from the visitor's messages, not inferred by the model. Lisa also updates saved dates when a visitor changes them. It creates a **Pending** booking request only after the guest reviews the summary and replies `CONFIRM`. Management must still confirm availability; the assistant does not collect payment or confirm stays. If the guest explicitly asks for management or consents after Lisa offers, the configured email escalation sends the recent conversation using the existing email delivery/logging system. Ordinary greetings are never escalated. Provider usage and errors are recorded without API keys; temporary rate limits are retried with bounded exponential backoff, and visitors see a friendly fallback if the provider remains unavailable.

### Admin roles
Existing administrator accounts are migrated as `super_admin` to preserve current access. A super administrator can assign roles when creating or editing accounts:
- `super_admin`: all administration, settings and account management.
- `booking_manager`: booking and inquiry handling and reports.
- `content_manager`: apartment listings, galleries, website content and FAQs.
- `auditor`: read-only system/audit logs, system health and AI conversation metadata, with log exports.
Route-level authorization is enforced server-side; hiding dashboard sections is not the security boundary. Only super administrators can change roles or log-retention settings.

To run tests locally without sending real email:
```powershell
python -m pip install -r requirements.txt
python -m unittest discover -s tests -v
python -m compileall -q app.py database.py email_service.py reporting.py scheduled_reports.py wsgi.py tests
```

## 9. SEO and Google indexing
The public pages have page-specific titles/descriptions, canonical URLs, Open Graph/Twitter sharing metadata, JSON-LD for Organization, WebSite, LodgingBusiness, breadcrumbs and apartment listings, and a generated sitemap at `/sitemap.xml`. The robots file at `/robots.txt` links to that sitemap and excludes admin/API paths. Admin pages also return `noindex` directives. Apartment/gallery images use descriptive alt text, layout dimensions and Cloudinary automatic format/quality/size transformations. The website does not claim BedAndBreakfast status, hotel classification, prices, reviews or amenities beyond saved listing details. It has no separate apartment-detail URLs; apartments appear on the public listing/home pages.

For Google Search Console:
1. Deploy the site on its final HTTPS domain. In Render, set `PUBLIC_SITE_URL` to that exact origin (for example `https://your-domain.example`, without a path). This is the canonical host used in page metadata, robots.txt and sitemap.xml.
2. In [Google Search Console](https://search.google.com/search-console), add a **Domain** property for your domain and verify ownership by adding Google's DNS TXT record at your DNS provider. This covers all protocols and subdomains and does not require the application verification token.
3. If you choose a **URL-prefix** property instead, choose the HTML tag method, set `GOOGLE_SITE_VERIFICATION` in Render to the token value Google supplies (the content value only), redeploy, then click Verify. Keep that token configured.
4. Open `https://your-domain.example/robots.txt` and `https://your-domain.example/sitemap.xml` in a browser and confirm the canonical domain and public URLs are correct.
5. In Search Console, select the verified property, open **Sitemaps**, enter `sitemap.xml`, and submit it. Use **URL Inspection** on the homepage and `/apartments`; run **Test live URL**, then request indexing for those important public pages.
6. Review **Page indexing** for exclusions/errors and fix any reported page or canonical issues. Check **Core Web Vitals** and **Mobile Usability** reports as Google gathers data. Under **Performance → Search results**, monitor queries, clicks, impressions and average position; improve page copy based on relevant searches without adding unsupported claims or repeating keywords unnaturally.
7. Keep Google Business Profile information consistent with the real business name, customer-facing address/service area, phone, opening details and website. Select only the category that accurately describes the actual accommodation business. Verify the profile through Google; this site does not create or manage a profile automatically.

Google decides whether and when to index pages and how they rank; submission and these optimizations do not guarantee a position or timeline.
