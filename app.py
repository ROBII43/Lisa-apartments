import hmac
import math
import os
import re
import secrets
import uuid
from datetime import datetime
from functools import wraps
from pathlib import Path
from urllib.parse import quote

from dotenv import load_dotenv
from flask import (
    Flask,
    abort,
    flash,
    redirect,
    render_template,
    request,
    send_from_directory,
    session,
    url_for,
)
from mysql.connector.errors import Error as MySQLConnectorError
from werkzeug.security import check_password_hash, generate_password_hash

from database import ensure_schema, get_connection

load_dotenv()

app = Flask(__name__)
app.secret_key = os.getenv("SECRET_KEY", "change-this-secret-before-deployment")
app.config["MAX_CONTENT_LENGTH"] = 70 * 1024 * 1024

UPLOAD_DIRECTORY = Path(
    os.getenv("UPLOAD_DIRECTORY", str(Path(app.static_folder) / "uploads"))
).expanduser().resolve()
LEGACY_UPLOAD_DIRECTORY = Path(app.static_folder) / "uploads"
MAX_IMAGE_SIZE = 8 * 1024 * 1024
MAX_IMAGES_PER_UPLOAD = 8

DEFAULT_SITE_SETTINGS = {
    "business_name": os.getenv("BUSINESS_NAME", "Lisa Apartments & Airbnb Tenwek"),
    "public_phone": os.getenv("PUBLIC_PHONE", ""),
    "public_email": os.getenv("PUBLIC_EMAIL", ""),
    "whatsapp_number": os.getenv("WHATSAPP_NUMBER", ""),
    "location_text": os.getenv("LOCATION_TEXT", "Tenwek, Bomet County, Kenya"),
    "logo_image_path": "",
    "favicon_image_path": "",
    "hero_eyebrow": "A WARM WELCOME IN TENWEK",
    "hero_title_first": "Come for a stay.",
    "hero_title_second": "Feel at home.",
    "hero_subtitle": "A comfortable place to land, slow down and make the most of your time in Bomet County.",
    "welcome_title_first": "Good stays start",
    "welcome_title_second": "with feeling at ease.",
    "welcome_text": "Whether you are visiting for work, family or a change of pace, find a welcoming base for your time in Tenwek.",
    "welcome_detail": "Explore the available apartments, choose the one that suits your plans and send us a request. Our team will be in touch to confirm availability and help with the details.",
    "experience_title_first": "Room to settle in.",
    "experience_title_second": "Space to be you.",
    "experience_text": "Every visit is different. Tell us what brings you to Tenwek and we will help you explore the options available for your stay.",
    "closing_title_first": "Make room for",
    "closing_title_second": "a little more ease.",
    "closing_text": "Tell us when you are coming. We will help you explore the available options.",
}


def db():
    ensure_schema()
    return get_connection()


def whatsapp_url(message, phone):
    normalized_phone = phone.replace("+", "").replace(" ", "")
    if not normalized_phone:
        return url_for("contact")
    return f"https://wa.me/{normalized_phone}?text={quote(message)}"


def csrf_token():
    token = session.get("_csrf_token")
    if token is None:
        token = secrets.token_urlsafe(32)
        session["_csrf_token"] = token
    return token


@app.before_request
def protect_post_requests():
    if request.method == "POST":
        expected = session.get("_csrf_token", "")
        submitted = request.form.get("csrf_token", "")
        if not expected or not submitted or not hmac.compare_digest(expected, submitted):
            abort(400)


@app.errorhandler(413)
def request_too_large(_error):
    return (
        "Upload limit exceeded. Select no more than 8 photos per upload, "
        "with each photo 8 MB or smaller.",
        413,
    )


def admin_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        admin_id = session.get("admin_id")
        if not admin_id:
            return redirect(url_for("admin_login"))
        conn = db()
        cur = conn.cursor(dictionary=True)
        try:
            cur.execute("SELECT id, username FROM admins WHERE id=%s", (admin_id,))
            admin = cur.fetchone()
        finally:
            cur.close()
            conn.close()
        if admin is None:
            session.clear()
            return redirect(url_for("admin_login"))
        session["admin_username"] = admin["username"]
        return fn(*args, **kwargs)

    return wrapper


@app.context_processor
def inject_globals():
    conn = db()
    cur = conn.cursor(dictionary=True)
    try:
        cur.execute("SELECT setting_key, setting_value FROM site_settings")
        settings = DEFAULT_SITE_SETTINGS.copy()
        settings.update({row["setting_key"]: row["setting_value"] for row in cur.fetchall()})
        cur.execute(
            "SELECT id, question, answer FROM faqs "
            "WHERE is_active=1 ORDER BY sort_order, id"
        )
        faqs = cur.fetchall()
        cur.execute(
            "SELECT id, image_path, sort_order FROM site_images "
            "WHERE section='hero' ORDER BY sort_order, id"
        )
        hero_images = cur.fetchall()
        cur.execute(
            "SELECT id, image_path, sort_order FROM site_images "
            "WHERE section='experience' ORDER BY sort_order, id"
        )
        experience_images = cur.fetchall()
    finally:
        cur.close()
        conn.close()

    phone = settings["public_phone"]
    email = settings["public_email"]
    whatsapp_number = settings["whatsapp_number"]
    return {
        "business_name": settings["business_name"],
        "phone": phone,
        "email": email,
        "whatsapp_link": whatsapp_url(
            f"Hello {settings['business_name']}, I would like to make an enquiry.",
            whatsapp_number,
        ),
        "whatsapp_enabled": bool(whatsapp_number.replace("+", "").replace(" ", "")),
        "location_text": settings["location_text"],
        "settings": settings,
        "faqs": faqs,
        "hero_images": hero_images,
        "experience_images": experience_images,
        "csrf_token": csrf_token,
    }


def admin_section(section):
    return redirect(f"{url_for('admin_dashboard')}#{section}")


def add_apartment_images(apartments):
    for apartment in apartments:
        apartment["images"] = []
    if not apartments:
        return apartments

    conn = db()
    cur = conn.cursor(dictionary=True)
    try:
        cur.execute(
            """SELECT id, apartment_id, image_path, sort_order
            FROM apartment_images ORDER BY apartment_id, sort_order, id"""
        )
        images_by_apartment = {}
        for image in cur.fetchall():
            images_by_apartment.setdefault(image["apartment_id"], []).append(image)
        for apartment in apartments:
            apartment["images"] = images_by_apartment.get(apartment["id"], [])
    finally:
        cur.close()
        conn.close()
    return apartments


def store_uploaded_images(files):
    uploads = [image for image in files if image and image.filename]
    if not uploads:
        raise ValueError("Choose at least one photo to upload.")
    if len(uploads) > MAX_IMAGES_PER_UPLOAD:
        raise ValueError(f"Upload no more than {MAX_IMAGES_PER_UPLOAD} photos at a time.")

    prepared = []
    allowed_extensions = {".jpg", ".jpeg", ".png", ".webp"}
    for image in uploads:
        extension = Path(image.filename).suffix.lower()
        if extension not in allowed_extensions:
            raise ValueError("Use JPG, PNG or WebP photos only.")
        content = image.stream.read(MAX_IMAGE_SIZE + 1)
        if not content:
            raise ValueError("One of the selected photo files is empty.")
        if len(content) > MAX_IMAGE_SIZE:
            raise ValueError("Each photo must be 8 MB or smaller.")
        if extension in (".jpg", ".jpeg") and not content.startswith(b"\xff\xd8\xff"):
            raise ValueError("A selected JPG file is not a valid JPEG image.")
        if extension == ".png" and not content.startswith(b"\x89PNG\r\n\x1a\n"):
            raise ValueError("A selected PNG file is not a valid PNG image.")
        if extension == ".webp" and not (
            content.startswith(b"RIFF") and content[8:12] == b"WEBP"
        ):
            raise ValueError("A selected WebP file is not a valid WebP image.")
        prepared.append((extension, content))

    UPLOAD_DIRECTORY.mkdir(parents=True, exist_ok=True)
    stored_paths = []
    try:
        for extension, content in prepared:
            filename = f"{uuid.uuid4().hex}{extension}"
            stored_path = f"uploads/{filename}"
            stored_paths.append(stored_path)
            (UPLOAD_DIRECTORY / filename).write_bytes(content)
    except OSError:
        for stored_path in stored_paths:
            (UPLOAD_DIRECTORY / Path(stored_path).name).unlink(missing_ok=True)
        raise
    return stored_paths


def prepare_brand_asset(upload, asset_type):
    if not upload or not upload.filename:
        return None

    extension = Path(upload.filename).suffix.lower()
    allowed_extensions = {
        "logo": {".jpg", ".jpeg", ".png", ".webp"},
        "favicon": {".ico", ".png"},
    }
    if extension not in allowed_extensions[asset_type]:
        if asset_type == "logo":
            raise ValueError("Use JPG, PNG or WebP for the logo.")
        raise ValueError("Use ICO or PNG for the favicon.")

    content = upload.stream.read(MAX_IMAGE_SIZE + 1)
    if not content:
        raise ValueError("The selected brand image is empty.")
    if len(content) > MAX_IMAGE_SIZE:
        raise ValueError("Each brand image must be 8 MB or smaller.")
    if extension in (".jpg", ".jpeg") and not content.startswith(b"\xff\xd8\xff"):
        raise ValueError("The selected logo is not a valid JPEG image.")
    if extension == ".png" and not content.startswith(b"\x89PNG\r\n\x1a\n"):
        raise ValueError("The selected image is not a valid PNG image.")
    if extension == ".webp" and not (
        content.startswith(b"RIFF") and content[8:12] == b"WEBP"
    ):
        raise ValueError("The selected logo is not a valid WebP image.")
    if extension == ".ico" and not (
        content.startswith(b"\x00\x00\x01\x00")
        and len(content) >= 6
        and int.from_bytes(content[4:6], "little") > 0
    ):
        raise ValueError("The selected favicon is not a valid ICO image.")
    return extension, content


def remove_uploaded_image(image_path):
    if not re.fullmatch(r"uploads/[a-f0-9]{32}\.(?:jpg|jpeg|png|webp|ico)", image_path):
        raise ValueError("Invalid image path stored in the database.")
    filename = Path(image_path).name
    for directory in dict.fromkeys((UPLOAD_DIRECTORY, LEGACY_UPLOAD_DIRECTORY)):
        path = directory / filename
        if path.is_file():
            path.unlink()
            return


def uploaded_image_url(image_path):
    if not re.fullmatch(r"uploads/[a-f0-9]{32}\.(?:jpg|jpeg|png|webp|ico)", image_path):
        raise ValueError("Invalid image path stored in the database.")
    return url_for("uploaded_file", filename=Path(image_path).name)


app.add_template_global(uploaded_image_url)


@app.route("/uploads/<path:filename>")
def uploaded_file(filename):
    if not re.fullmatch(r"[a-f0-9]{32}\.(?:jpg|jpeg|png|webp|ico)", filename):
        abort(404)
    for directory in dict.fromkeys((UPLOAD_DIRECTORY, LEGACY_UPLOAD_DIRECTORY)):
        if (directory / filename).is_file():
            return send_from_directory(directory, filename)
    abort(404)


@app.route("/")
def home():
    conn = db()
    cur = conn.cursor(dictionary=True)
    try:
        cur.execute("SELECT * FROM apartments WHERE is_active=1 ORDER BY id DESC")
        apartments = cur.fetchall()
    finally:
        cur.close()
        conn.close()
    apartments = add_apartment_images(apartments)
    return render_template("index.html", apartments=apartments)


@app.route("/apartments")
def apartments_page():
    conn = db()
    cur = conn.cursor(dictionary=True)
    try:
        cur.execute("SELECT * FROM apartments WHERE is_active=1 ORDER BY id DESC")
        apartments = cur.fetchall()
    finally:
        cur.close()
        conn.close()
    apartments = add_apartment_images(apartments)
    return render_template("apartments.html", apartments=apartments)


@app.route("/book", methods=["GET", "POST"])
def book():
    conn = db()
    cur = conn.cursor(dictionary=True)
    try:
        cur.execute("SELECT id, name FROM apartments WHERE is_active=1 ORDER BY name")
        apartments = cur.fetchall()
    finally:
        cur.close()
        conn.close()

    if request.method == "POST":
        name = request.form.get("guest_name", "").strip()
        phone_number = request.form.get("guest_phone", "").strip()
        email_address = request.form.get("guest_email", "").strip()
        apartment_id = request.form.get("apartment_id") or None
        check_in = request.form.get("check_in", "")
        check_out = request.form.get("check_out", "")
        check_in_time = request.form.get("check_in_time", "").strip()
        check_out_time = request.form.get("check_out_time", "").strip()
        guests = request.form.get("guests", "1")
        notes = request.form.get("notes", "").strip()

        if not name or not phone_number or not check_in or not check_out:
            flash("Please complete your name, phone number and stay dates.", "error")
            return render_template("book.html", apartments=apartments)
        try:
            start = datetime.strptime(check_in, "%Y-%m-%d").date()
            end = datetime.strptime(check_out, "%Y-%m-%d").date()
            if end <= start or start < datetime.today().date():
                raise ValueError()
            check_in_time = (
                datetime.strptime(check_in_time, "%H:%M").time()
                if check_in_time
                else None
            )
            check_out_time = (
                datetime.strptime(check_out_time, "%H:%M").time()
                if check_out_time
                else None
            )
            guests = max(1, min(int(guests), 20))
            if apartment_id is not None:
                apartment_id = int(apartment_id)
        except ValueError:
            flash("Please enter valid dates, times, apartment and guest numbers.", "error")
            return render_template("book.html", apartments=apartments)

        conn = db()
        cur = conn.cursor()
        try:
            if apartment_id is not None:
                cur.execute(
                    "SELECT id FROM apartments WHERE id=%s AND is_active=1",
                    (apartment_id,),
                )
                if cur.fetchone() is None:
                    flash("Please choose an available apartment or select any option.", "error")
                    return render_template("book.html", apartments=apartments)
            cur.execute(
                """INSERT INTO bookings
                (guest_name, guest_phone, guest_email, apartment_id, check_in, check_in_time,
                check_out, check_out_time, guests, notes, status)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,'Pending')""",
                (
                    name,
                    phone_number,
                    email_address or None,
                    apartment_id,
                    check_in,
                    check_in_time,
                    check_out,
                    check_out_time,
                    guests,
                    notes or None,
                ),
            )
            conn.commit()
        finally:
            cur.close()
            conn.close()
        flash(
            "Your booking request has been received. Our team will contact you to confirm availability.",
            "success",
        )
        return redirect(url_for("book"))

    return render_template("book.html", apartments=apartments)


@app.route("/contact", methods=["GET", "POST"])
def contact():
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        phone_number = request.form.get("phone", "").strip()
        message = request.form.get("message", "").strip()
        if not name or not phone_number or not message:
            flash("Please complete all contact fields.", "error")
        else:
            conn = db()
            cur = conn.cursor()
            try:
                cur.execute(
                    "INSERT INTO enquiries (name, phone, message) VALUES (%s,%s,%s)",
                    (name, phone_number, message),
                )
                conn.commit()
            finally:
                cur.close()
                conn.close()
            flash("Thank you. Your message has been sent to our team.", "success")
            return redirect(url_for("contact"))
    return render_template("contact.html")


@app.route("/admin/login", methods=["GET", "POST"])
def admin_login():
    if request.method == "POST":
        username = request.form.get("username", "")
        password = request.form.get("password", "")
        conn = db()
        cur = conn.cursor(dictionary=True)
        try:
            cur.execute(
                "SELECT id, username, password_hash FROM admins WHERE username=%s",
                (username,),
            )
            admin = cur.fetchone()
        finally:
            cur.close()
            conn.close()
        if admin and check_password_hash(admin["password_hash"], password):
            session.clear()
            session["admin_id"] = admin["id"]
            session["admin_username"] = admin["username"]
            return redirect(url_for("admin_dashboard"))
        flash("Invalid username or password.", "error")
    return render_template("admin_login.html")


@app.route("/admin/logout", methods=["POST"])
@admin_required
def admin_logout():
    session.clear()
    return redirect(url_for("admin_login"))


@app.route("/admin")
@admin_required
def admin_dashboard():
    conn = db()
    cur = conn.cursor(dictionary=True)
    try:
        cur.execute("SELECT COUNT(*) AS total FROM bookings")
        total = cur.fetchone()["total"]
        cur.execute("SELECT COUNT(*) AS total FROM bookings WHERE status='Pending'")
        pending = cur.fetchone()["total"]
        cur.execute(
            """SELECT bookings.*, apartments.name AS apartment_name,
            TIME_FORMAT(bookings.check_in_time, '%H:%i') AS check_in_time_display,
            TIME_FORMAT(bookings.check_out_time, '%H:%i') AS check_out_time_display
            FROM bookings LEFT JOIN apartments ON bookings.apartment_id=apartments.id
            ORDER BY bookings.created_at DESC LIMIT 100"""
        )
        bookings = cur.fetchall()
        cur.execute("SELECT * FROM apartments ORDER BY id DESC")
        apartments = cur.fetchall()
        cur.execute(
            "SELECT id, section, image_path, sort_order FROM site_images "
            "ORDER BY section, sort_order, id"
        )
        all_site_images = cur.fetchall()
        cur.execute(
            """SELECT id, apartment_id, image_path, sort_order
            FROM apartment_images ORDER BY apartment_id, sort_order, id"""
        )
        apartment_images = cur.fetchall()
        cur.execute("SELECT * FROM enquiries ORDER BY created_at DESC LIMIT 100")
        enquiries = cur.fetchall()
        cur.execute("SELECT id, username, created_at FROM admins ORDER BY id")
        admins = cur.fetchall()
        cur.execute("SELECT id, question, answer, sort_order, is_active FROM faqs ORDER BY sort_order, id")
        all_faqs = cur.fetchall()
    finally:
        cur.close()
        conn.close()
    images_by_apartment = {}
    for image in apartment_images:
        images_by_apartment.setdefault(image["apartment_id"], []).append(image)
    for apartment in apartments:
        apartment["images"] = images_by_apartment.get(apartment["id"], [])
    site_images = {
        "hero": [image for image in all_site_images if image["section"] == "hero"],
        "experience": [
            image for image in all_site_images if image["section"] == "experience"
        ],
    }
    return render_template(
        "admin_dashboard.html",
        total=total,
        pending=pending,
        bookings=bookings,
        apartments=apartments,
        enquiries=enquiries,
        admins=admins,
        all_faqs=all_faqs,
        site_images=site_images,
    )


@app.route("/admin/booking/<int:booking_id>/status", methods=["POST"])
@admin_required
def booking_status(booking_id):
    status = request.form.get("status")
    if status not in ("Pending", "Confirmed", "Cancelled", "Completed"):
        abort(400)
    conn = db()
    cur = conn.cursor()
    try:
        cur.execute("UPDATE bookings SET status=%s WHERE id=%s", (status, booking_id))
        conn.commit()
    finally:
        cur.close()
        conn.close()
    flash("Booking status updated.", "success")
    return admin_section("bookings")


@app.route("/admin/apartment", methods=["POST"])
@admin_required
def add_apartment():
    name = request.form.get("name", "").strip()
    description = request.form.get("description", "").strip()
    raw_price = request.form.get("price_per_night", "0")
    amenities = request.form.get("amenities", "").strip()
    try:
        price = float(raw_price)
        if not name or len(name) > 150 or not math.isfinite(price) or price < 0:
            raise ValueError()
    except ValueError:
        flash("Enter an apartment name and a valid non-negative nightly rate.", "error")
        return admin_section("apartments")
    conn = db()
    cur = conn.cursor()
    try:
        cur.execute(
            """INSERT INTO apartments (name, description, price_per_night, amenities)
            VALUES (%s,%s,%s,%s)""",
            (name, description, price, amenities),
        )
        conn.commit()
    finally:
        cur.close()
        conn.close()
    flash("Apartment added.", "success")
    return admin_section("apartments")


@app.route("/admin/apartment/<int:apartment_id>/update", methods=["POST"])
@admin_required
def update_apartment(apartment_id):
    name = request.form.get("name", "").strip()
    description = request.form.get("description", "").strip()
    raw_price = request.form.get("price_per_night", "")
    amenities = request.form.get("amenities", "").strip()
    try:
        price = float(raw_price)
        if not name or len(name) > 150 or not math.isfinite(price) or price < 0:
            raise ValueError()
    except ValueError:
        flash("Enter an apartment name and a valid non-negative nightly rate.", "error")
        return admin_section("apartments")
    conn = db()
    cur = conn.cursor()
    try:
        cur.execute(
            """UPDATE apartments
            SET name=%s, description=%s, price_per_night=%s, amenities=%s
            WHERE id=%s""",
            (name, description, price, amenities, apartment_id),
        )
        conn.commit()
        if cur.rowcount == 0:
            flash("No apartment changes were made.", "error")
            return admin_section("apartments")
    finally:
        cur.close()
        conn.close()
    flash("Apartment details updated.", "success")
    return admin_section("apartments")


@app.route("/admin/apartment/<int:apartment_id>/toggle", methods=["POST"])
@admin_required
def toggle_apartment(apartment_id):
    conn = db()
    cur = conn.cursor()
    try:
        cur.execute("UPDATE apartments SET is_active = NOT is_active WHERE id=%s", (apartment_id,))
        conn.commit()
    finally:
        cur.close()
        conn.close()
    flash("Apartment visibility updated.", "success")
    return admin_section("apartments")


@app.route("/admin/apartment/<int:apartment_id>/delete", methods=["POST"])
@admin_required
def delete_apartment(apartment_id):
    conn = db()
    cur = conn.cursor()
    try:
        cur.execute(
            "SELECT image_path FROM apartment_images WHERE apartment_id=%s",
            (apartment_id,),
        )
        image_paths = [row[0] for row in cur.fetchall()]
        cur.execute("DELETE FROM apartments WHERE id=%s", (apartment_id,))
        deleted = cur.rowcount
        conn.commit()
    finally:
        cur.close()
        conn.close()
    if not deleted:
        flash("Apartment was not found.", "error")
    else:
        for image_path in image_paths:
            remove_uploaded_image(image_path)
        flash("Apartment deleted.", "success")
    return admin_section("apartments")


@app.route("/admin/apartment/<int:apartment_id>/images", methods=["POST"])
@admin_required
def upload_apartment_images(apartment_id):
    conn = db()
    cur = conn.cursor()
    try:
        cur.execute("SELECT id FROM apartments WHERE id=%s", (apartment_id,))
        if cur.fetchone() is None:
            flash("Apartment was not found.", "error")
            return admin_section("apartments")
    finally:
        cur.close()
        conn.close()

    try:
        image_paths = store_uploaded_images(request.files.getlist("images"))
    except ValueError as exc:
        flash(str(exc), "error")
        return admin_section("apartments")

    conn = None
    cur = None
    try:
        conn = db()
        cur = conn.cursor()
        cur.execute(
            "SELECT COALESCE(MAX(sort_order), -1) + 1 FROM apartment_images WHERE apartment_id=%s",
            (apartment_id,),
        )
        next_order = cur.fetchone()[0]
        cur.executemany(
            "INSERT INTO apartment_images (apartment_id, image_path, sort_order) VALUES (%s,%s,%s)",
            [
                (apartment_id, image_path, next_order + index)
                for index, image_path in enumerate(image_paths)
            ],
        )
        conn.commit()
    except MySQLConnectorError:
        if conn is not None:
            conn.rollback()
        for image_path in image_paths:
            remove_uploaded_image(image_path)
        raise
    finally:
        if cur is not None:
            cur.close()
        if conn is not None:
            conn.close()
    flash(f"{len(image_paths)} apartment photo(s) uploaded to the server.", "success")
    return admin_section("apartments")


@app.route("/admin/apartment-image/<int:image_id>/delete", methods=["POST"])
@admin_required
def delete_apartment_image(image_id):
    conn = db()
    cur = conn.cursor()
    try:
        cur.execute("SELECT image_path FROM apartment_images WHERE id=%s", (image_id,))
        row = cur.fetchone()
        if row is None:
            flash("Apartment photo was not found.", "error")
            return admin_section("apartments")
        image_path = row[0]
        cur.execute("DELETE FROM apartment_images WHERE id=%s", (image_id,))
        conn.commit()
    finally:
        cur.close()
        conn.close()
    remove_uploaded_image(image_path)
    flash("Apartment photo deleted.", "success")
    return admin_section("apartments")


@app.route("/admin/site-images/<string:section>", methods=["POST"])
@admin_required
def upload_site_images(section):
    if section not in ("hero", "experience"):
        abort(404)
    try:
        image_paths = store_uploaded_images(request.files.getlist("images"))
    except ValueError as exc:
        flash(str(exc), "error")
        return admin_section("site-images")

    conn = None
    cur = None
    try:
        conn = db()
        cur = conn.cursor()
        cur.execute(
            "SELECT COALESCE(MAX(sort_order), -1) + 1 FROM site_images WHERE section=%s",
            (section,),
        )
        next_order = cur.fetchone()[0]
        cur.executemany(
            "INSERT INTO site_images (section, image_path, sort_order) VALUES (%s,%s,%s)",
            [
                (section, image_path, next_order + index)
                for index, image_path in enumerate(image_paths)
            ],
        )
        conn.commit()
    except MySQLConnectorError:
        if conn is not None:
            conn.rollback()
        for image_path in image_paths:
            remove_uploaded_image(image_path)
        raise
    finally:
        if cur is not None:
            cur.close()
        if conn is not None:
            conn.close()
    flash(f"{len(image_paths)} homepage photo(s) uploaded to the server.", "success")
    return admin_section("site-images")


@app.route("/admin/site-image/<int:image_id>/delete", methods=["POST"])
@admin_required
def delete_site_image(image_id):
    conn = db()
    cur = conn.cursor()
    try:
        cur.execute("SELECT image_path FROM site_images WHERE id=%s", (image_id,))
        row = cur.fetchone()
        if row is None:
            flash("Homepage photo was not found.", "error")
            return admin_section("site-images")
        image_path = row[0]
        cur.execute("DELETE FROM site_images WHERE id=%s", (image_id,))
        conn.commit()
    finally:
        cur.close()
        conn.close()
    remove_uploaded_image(image_path)
    flash("Homepage photo deleted.", "success")
    return admin_section("site-images")


@app.route("/admin/settings", methods=["POST"])
@admin_required
def update_settings():
    text_fields = tuple(
        key
        for key in DEFAULT_SITE_SETTINGS
        if key not in ("logo_image_path", "favicon_image_path")
    )
    values = {key: request.form.get(key, "").strip() for key in text_fields}
    if not values["business_name"] or len(values["business_name"]) > 150:
        flash("Business name is required and must be 150 characters or fewer.", "error")
        return admin_section("site-settings")
    if any(len(value) > 5000 for value in values.values()):
        flash("Please keep each website text field under 5,000 characters.", "error")
        return admin_section("site-settings")

    conn = db()
    cur = conn.cursor()
    try:
        cur.executemany(
            """INSERT INTO site_settings (setting_key, setting_value)
            VALUES (%s, %s)
            ON DUPLICATE KEY UPDATE setting_value=VALUES(setting_value)""",
            list(values.items()),
        )
        conn.commit()
    finally:
        cur.close()
        conn.close()
    flash("Website settings saved.", "success")
    return admin_section("site-settings")


@app.route("/admin/brand-assets", methods=["POST"])
@admin_required
def update_brand_assets():
    assets = {}
    try:
        for setting_key, field_name, asset_type in (
            ("logo_image_path", "logo_file", "logo"),
            ("favicon_image_path", "favicon_file", "favicon"),
        ):
            prepared = prepare_brand_asset(request.files.get(field_name), asset_type)
            if prepared:
                assets[setting_key] = prepared
    except ValueError as exc:
        flash(str(exc), "error")
        return admin_section("site-settings")

    if not assets:
        flash("Choose a logo or favicon to upload.", "error")
        return admin_section("site-settings")

    stored_paths = {}
    old_paths = {}
    conn = None
    cur = None
    try:
        conn = db()
        cur = conn.cursor()
        for setting_key, (extension, content) in assets.items():
            cur.execute(
                "SELECT setting_value FROM site_settings WHERE setting_key=%s",
                (setting_key,),
            )
            previous = cur.fetchone()
            old_paths[setting_key] = previous[0] if previous else None

            UPLOAD_DIRECTORY.mkdir(parents=True, exist_ok=True)
            filename = f"{uuid.uuid4().hex}{extension}"
            image_path = f"uploads/{filename}"
            stored_paths[setting_key] = image_path
            (UPLOAD_DIRECTORY / filename).write_bytes(content)
            cur.execute(
                """INSERT INTO site_settings (setting_key, setting_value)
                VALUES (%s, %s)
                ON DUPLICATE KEY UPDATE setting_value=VALUES(setting_value)""",
                (setting_key, image_path),
            )
        conn.commit()
    except (MySQLConnectorError, OSError):
        if conn is not None:
            conn.rollback()
        for image_path in stored_paths.values():
            remove_uploaded_image(image_path)
        raise
    finally:
        if cur is not None:
            cur.close()
        if conn is not None:
            conn.close()

    for image_path in old_paths.values():
        if image_path:
            remove_uploaded_image(image_path)
    flash("Brand assets uploaded and published.", "success")
    return admin_section("site-settings")


@app.route("/admin/faq", methods=["POST"])
@admin_required
def add_faq():
    question = request.form.get("question", "").strip()
    answer = request.form.get("answer", "").strip()
    try:
        sort_order = int(request.form.get("sort_order", "0"))
        if not question or len(question) > 255 or not answer or len(answer) > 5000:
            raise ValueError()
    except ValueError:
        flash("Add a question of up to 255 characters and an answer of up to 5,000 characters.", "error")
        return admin_section("faqs")
    conn = db()
    cur = conn.cursor()
    try:
        cur.execute(
            "INSERT INTO faqs (question, answer, sort_order) VALUES (%s,%s,%s)",
            (question, answer, sort_order),
        )
        conn.commit()
    finally:
        cur.close()
        conn.close()
    flash("FAQ added.", "success")
    return admin_section("faqs")


@app.route("/admin/faq/<int:faq_id>/update", methods=["POST"])
@admin_required
def update_faq(faq_id):
    question = request.form.get("question", "").strip()
    answer = request.form.get("answer", "").strip()
    try:
        sort_order = int(request.form.get("sort_order", "0"))
        if not question or len(question) > 255 or not answer or len(answer) > 5000:
            raise ValueError()
    except ValueError:
        flash("Add a question of up to 255 characters and an answer of up to 5,000 characters.", "error")
        return admin_section("faqs")
    active = 1 if request.form.get("is_active") == "on" else 0
    conn = db()
    cur = conn.cursor()
    try:
        cur.execute(
            """UPDATE faqs SET question=%s, answer=%s, sort_order=%s, is_active=%s
            WHERE id=%s""",
            (question, answer, sort_order, active, faq_id),
        )
        conn.commit()
        if cur.rowcount == 0:
            flash("No FAQ changes were made.", "error")
            return admin_section("faqs")
    finally:
        cur.close()
        conn.close()
    flash("FAQ updated.", "success")
    return admin_section("faqs")


@app.route("/admin/faq/<int:faq_id>/delete", methods=["POST"])
@admin_required
def delete_faq(faq_id):
    conn = db()
    cur = conn.cursor()
    try:
        cur.execute("DELETE FROM faqs WHERE id=%s", (faq_id,))
        deleted = cur.rowcount
        conn.commit()
    finally:
        cur.close()
        conn.close()
    flash("FAQ deleted." if deleted else "FAQ was not found.", "success" if deleted else "error")
    return admin_section("faqs")


@app.route("/admin/enquiry/<int:enquiry_id>/delete", methods=["POST"])
@admin_required
def delete_enquiry(enquiry_id):
    conn = db()
    cur = conn.cursor()
    try:
        cur.execute("DELETE FROM enquiries WHERE id=%s", (enquiry_id,))
        deleted = cur.rowcount
        conn.commit()
    finally:
        cur.close()
        conn.close()
    flash("Enquiry deleted." if deleted else "Enquiry was not found.", "success" if deleted else "error")
    return admin_section("enquiries")


@app.route("/admin/users", methods=["POST"])
@admin_required
def add_admin_user():
    username = request.form.get("username", "").strip()
    password = request.form.get("password", "")
    if len(username) < 3 or len(username) > 80:
        flash("Admin usernames must be between 3 and 80 characters.", "error")
        return admin_section("admin-users")
    if len(password) < 12:
        flash("Admin passwords must be at least 12 characters.", "error")
        return admin_section("admin-users")

    conn = db()
    cur = conn.cursor()
    try:
        cur.execute("SELECT id FROM admins WHERE username=%s", (username,))
        if cur.fetchone():
            flash("That admin username already exists.", "error")
            return admin_section("admin-users")
        cur.execute(
            "INSERT INTO admins (username, password_hash) VALUES (%s,%s)",
            (username, generate_password_hash(password)),
        )
        conn.commit()
    finally:
        cur.close()
        conn.close()
    flash("Admin account created.", "success")
    return admin_section("admin-users")


@app.route("/admin/users/<int:admin_id>/password", methods=["POST"])
@admin_required
def update_admin_password(admin_id):
    password = request.form.get("password", "")
    if len(password) < 12:
        flash("Admin passwords must be at least 12 characters.", "error")
        return admin_section("admin-users")
    conn = db()
    cur = conn.cursor()
    try:
        cur.execute(
            "UPDATE admins SET password_hash=%s WHERE id=%s",
            (generate_password_hash(password), admin_id),
        )
        updated = cur.rowcount
        conn.commit()
    finally:
        cur.close()
        conn.close()
    flash("Password updated." if updated else "Admin account was not found.", "success" if updated else "error")
    return admin_section("admin-users")


@app.route("/admin/users/<int:admin_id>/delete", methods=["POST"])
@admin_required
def delete_admin_user(admin_id):
    if admin_id == session.get("admin_id"):
        flash("You cannot delete the account you are currently using.", "error")
        return admin_section("admin-users")
    conn = db()
    cur = conn.cursor()
    try:
        cur.execute("SELECT COUNT(*) FROM admins")
        if cur.fetchone()[0] <= 1:
            flash("The last admin account cannot be deleted.", "error")
            return admin_section("admin-users")
        cur.execute("DELETE FROM admins WHERE id=%s", (admin_id,))
        deleted = cur.rowcount
        conn.commit()
    finally:
        cur.close()
        conn.close()
    flash("Admin account deleted." if deleted else "Admin account was not found.", "success" if deleted else "error")
    return admin_section("admin-users")


if __name__ == "__main__":
    app.run(
        debug=os.getenv("FLASK_DEBUG", "0") == "1",
        host="0.0.0.0",
        port=int(os.getenv("PORT", "5000")),
    )
