# Lisa Apartments & Airbnb Tenwek

## Brand styling
The supplied guest-feedback poster is the visual reference. The website uses warm ivory (#F8F0DF), champagne gold (#B88A32), dark chocolate (#382416), and soft beige (#EBD9B8), with elegant hospitality styling.

A Flask + MySQL accommodation website starter with:
- Responsive hospitality website with apartment listings, booking guidance and guest FAQs
- Date-aware booking enquiry form with optional check-in/check-out times and stay-length feedback
- Admin-managed apartment listings, descriptions, rates, amenities and server-stored photo galleries
- Admin-managed website logo and favicon uploads, stored on the server
- Admin-managed homepage copy, business contact details and FAQs
- Booking request form (requests are pending until management confirms)
- WhatsApp enquiry link
- Contact enquiry form
- Admin dashboard for bookings, enquiries, apartment visibility and admin accounts
- Database tables created and checked automatically from `schema.sql`

Admins can upload JPG, PNG or WebP photos (up to 8 MB each, 8 per upload). Homepage and apartment slideshows automatically use the number of photos in each gallery. The logo accepts JPG, PNG or WebP; the favicon accepts ICO or PNG.

Uploads are stored in `static/uploads/` by default. For Render, attach a persistent disk mounted at `/var/data` and set the service environment variable `UPLOAD_DIRECTORY` to `/var/data/uploads`; otherwise uploaded images can disappear when the service restarts or redeploys. If existing gallery previews are broken, their files need to be uploaded again after persistent storage is configured.

## 1. Requirements
- Python 3.10+
- MySQL 8+
- VS Code (recommended)

## 2. Setup (Windows PowerShell)
```powershell
cd lisa_apartments_website
py -m venv venv
.\venv\Scripts\Activate.ps1
pip install -r requirements.txt
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
```
Edit `.env` and enter your MySQL credentials, a strong `SECRET_KEY`, public phone/email and WhatsApp number (international format without `+`, e.g. 2547XXXXXXXX).
`DB_PASSWORD` is the MySQL account password, not the admin password entered when running `create_admin.py`.

## 3. Create admin account
```powershell
python create_admin.py
```
Choose a strong unique password. Do not share the admin credentials.
The helper creates the database and tables from `schema.sql` automatically. The configured MySQL user must have permission to create databases and tables. The app also checks the schema on its first request, so new dashboard tables are created when the site runs.

If MySQL reports `Access denied ... (using password: NO)`, `DB_PASSWORD` is empty or `.env` was not loaded. Set it to the password for the MySQL user in `.env`, then run `python create_admin.py` again. The MySQL Connector dependency is installed with `pip install -r requirements.txt`; installing the unrelated `mysql` package will not fix database credentials.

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
- Include the configured upload directory in server backups; these are the site's uploaded photos and branding assets.
- Add a privacy notice and booking/cancellation policy.
- Online requests are enquiries only: no payment processing or automatic availability blocking is implemented yet. Management must confirm each booking.
