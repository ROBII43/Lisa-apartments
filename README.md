# Lisa Apartments & Airbnb Tenwek

## Brand styling
The supplied guest-feedback poster is the visual reference. The website uses warm ivory (#F8F0DF), champagne gold (#B88A32), dark chocolate (#382416), and soft beige (#EBD9B8), with elegant hospitality styling.

A Flask accommodation website using TiDB Cloud's MySQL-compatible interface, with:
- Responsive hospitality website with apartment listings, booking guidance and guest FAQs
- Date-aware booking enquiry form with optional check-in/check-out times and stay-length feedback
- Admin-managed apartment listings, descriptions, rates, amenities and Cloudinary photo galleries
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
- Online requests are enquiries only: no payment processing or automatic availability blocking is implemented yet. Management must confirm each booking.

## 6. Existing image migration
Before the next Render redeploy, copy any recoverable files from the old instance or backup into `static/uploads` (the repository currently includes eight local JPEG files), configure Cloudinary and TiDB credentials, then run:
```powershell
python migrate_images_to_cloudinary.py
```
The script updates only rows whose local files exist, stores the returned secure URL and public ID, and retains every original file and database record. It prints a `SKIP` line for local paths whose files cannot be found. Files that existed only on Render's ephemeral filesystem and are absent from this checkout, a backup, or Cloudinary cannot be recovered; re-upload those images through the admin dashboard.

## 7. Render deployment
Set the Render build command to `pip install -r requirements.txt` and the start command to `gunicorn wsgi:app --bind 0.0.0.0:$PORT`. The WSGI entry point starts the in-process background scheduler; do not create a separate Cron Job. Configure these service environment variables:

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
| `EMAIL_PROVIDER` | Optional initial provider, `smtp` or `resend`; can be changed in Admin → Email settings |
| `EMAIL_ENCRYPTION_KEY` | Fernet key that encrypts SMTP passwords and Resend API keys saved in Admin → Email settings |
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
| `EMAIL_TIMEOUT` | Optional Resend API timeout in seconds; defaults to `SMTP_TIMEOUT` or `20` |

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
The **Admin → Email settings** panel lets a super administrator select SMTP or Resend, set sender and notification recipients, configure SMTP host/port/username/encryption, and enter SMTP passwords or Resend API keys. Passwords and keys are encrypted with Fernet before storage in TiDB and are never returned to the browser. Before saving dashboard credentials, generate a Fernet key with `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"` and set `EMAIL_ENCRYPTION_KEY` in the Render web service. Keep this key stable and backed up; losing or changing it makes saved credentials undecryptable. `EMAIL_CREDENTIAL_ENCRYPTION_KEY` is accepted as a backwards-compatible alias. A configured dashboard credential takes priority over its optional environment fallback. The selected provider is used explicitly—delivery failures do not silently switch providers. For Render Free, select Resend API over HTTPS; `onboarding@resend.dev` is suitable only for testing, while production senders need a Resend-verified domain.

The panel supports enabling/disabling notifications, a test email to a specified recipient, provider configuration status, last test status, last successful delivery, and the most recent safe error. Booking, inquiry, status-change, and report messages share the same email engine. Delivery logs store provider, provider message ID when available, status, failure reason, and retry count. SMTP errors on Render Free explain that outbound SMTP may be blocked; use Resend HTTPS instead.

Deployment/configuration sequence: (1) set a stable `EMAIL_ENCRYPTION_KEY` on the Render web service; (2) set the web service start command to `gunicorn wsgi:app --bind 0.0.0.0:$PORT` and deploy so the additive schema migration runs; (3) sign in as a super administrator and open **Admin → Email settings**; (4) select the provider, enter its server/credential values, sender address/name, notification recipients, and notification options; (5) save and send a test email; (6) confirm **Sent** and the provider message ID in Email Logs before relying on notifications. No external Cron Job is needed. The in-process scheduler retries due emails, sends monthly reports, and archives expired logs every five minutes while the web service is awake. Render Free may suspend the service while idle, so these tasks pause during sleep and run after the service wakes; use an always-on web service if exact scheduled timing is required. To switch providers, select the new provider, configure its credentials, and send another test—there is no automatic provider fallback.

Booking requests remain pending until an administrator acts. A guest with an email address receives an acknowledgement. Configured administrators receive a request notification with expiring, single-use approve/reject links; opening a link does not change a booking, and the confirmation form requires a CSRF-protected POST. The raw action tokens are not stored in email logs. Changing booking status records an audit-history row and sends status notifications where configured. Rejection requires a reason. The existing `Confirmed` status remains supported for older rows.

Contact and accommodation inquiries now retain optional email, subject, category and status. Administrators can mark an inquiry New, In Progress, Responded or Closed. Reports can be filtered by today, this week, this month, last month or a custom period, viewed in the dashboard, printed, exported to XLSX/PDF, or emailed to the configured administrator recipients. Report periods and the monthly trigger use `Africa/Nairobi`. Booking value is a snapshot of the listed nightly rate when a request is made; historical requests without a saved value remain unknown. This site has no payment ledger or total room inventory, so it does not report money actually received or an occupancy percentage. Check-in/out and booked-night totals describe approved/completed reservations and are not proof of actual occupancy. Delivery logs use deduplication and retry backoff; SMTP cannot guarantee exactly-once delivery if the mail server accepts a message just as the connection fails, so check the log before manually retrying an ambiguous delivery.

### Backward-compatible database update
No separate manual migration command is required. The existing `ensure_schema()` routine applies the additions in `schema.sql` and `database.py` the first time the web service connects after deployment. It adds booking value, inquiry fields and status support, plus tables for action tokens, status history, email delivery logs, monthly report runs and the background-task lock; it also adds `provider` and `provider_message_id` to existing email logs. These changes preserve existing bookings, inquiries and settings. Historical booking values remain unknown, and past status changes cannot be reconstructed; the audit history starts with new requests and future status changes. Take a TiDB backup before deploying schema changes and ensure the database user has the required `ALTER`, `CREATE`, `INDEX` and data-write privileges. The repository schema and migration logic were reviewed, but this development environment did not connect to live TiDB or send live email.

### In-process background scheduler
The WSGI entry point `wsgi.py` starts a daemon scheduler inside the Render web service. Every five minutes it retries due email deliveries, sends the previous month's report after 08:00 Africa/Nairobi on the first day (or the next time the service wakes), and archives expired system/audit logs. A TiDB lock prevents multiple Gunicorn workers from processing the same scheduled batch concurrently. No separate Cron Job is required. On Render Free, the service can sleep while idle; scheduled work pauses during sleep and catches up when the web service starts again. For strict timing while idle, use an always-on service or an external scheduler. Provider credentials remain in the shared TiDB `site_settings` table. Expired records are moved transactionally to `system_logs_archive` and `audit_logs_archive` before removal from active tables. Retention defaults to 90 days; a super administrator can change the values in Admin → System Health, or set 0 to retain active records indefinitely.

### AI assistant configuration
To use the OpenAI API, add `AI_PROVIDER=OpenAI`, `AI_API_KEY` (from the OpenAI API dashboard), and `AI_MODEL` as Render environment variables. Never commit or enter the API key in the admin form. Open Admin → AI Settings, set the provider to `OpenAI`, enter the provider-supported model ID (or rely on `AI_MODEL`), and enable the assistant. For an OpenAI-compatible provider, set `AI_PROVIDER=OpenAI-compatible`, `AI_BASE_URL` to the provider's HTTPS API base URL, plus its API key and model. The AI integration uses the chat-completions API shape. Visitor message text and approved apartment/FAQ content are sent to the configured provider only when the assistant is enabled. Provider failures are logged and surfaced in the widget; the normal booking and contact pages remain available.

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
