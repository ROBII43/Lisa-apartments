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
Set the Render build command to `pip install -r requirements.txt` and the start command to `gunicorn app:app --bind 0.0.0.0:$PORT`. Configure these service environment variables:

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

`BUSINESS_NAME`, `PUBLIC_PHONE`, `PUBLIC_EMAIL`, `WHATSAPP_NUMBER` and `LOCATION_TEXT` are optional environment settings. To test and prepare a deployment from PowerShell:
```powershell
python -m pip install -r requirements.txt
python -m unittest discover -s tests -v
python -m compileall -q .
python migrate_images_to_cloudinary.py
git push origin (git branch --show-current)
```
The last command triggers Render's connected-branch deployment when automatic deploys are enabled. Run the migration command only after configuring the live TiDB and Cloudinary credentials.

## 8. SEO and Google indexing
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
