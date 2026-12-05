import io
import hmac
import math
import os
import re
import secrets
import uuid
from datetime import datetime, timedelta
from functools import wraps
from pathlib import Path
from urllib.parse import quote, unquote, urlsplit
from xml.sax.saxutils import escape

import cloudinary
import cloudinary.uploader
from dotenv import load_dotenv
from cloudinary.exceptions import Error as CloudinaryError
from flask import (
    Flask,
    abort,
    flash,
    jsonify,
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
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
app.config["SESSION_COOKIE_SECURE"] = os.getenv("SESSION_COOKIE_SECURE", "0") == "1"
app.config["SEND_FILE_MAX_AGE_DEFAULT"] = timedelta(days=1)

SEO_PAGE_METADATA = {
    "home": (
        "Lisa Apartments Tenwek | BNB & Accommodation in Bomet",
        "Explore Lisa Apartments in Tenwek, Bomet County. Browse short-stay apartments and contact our team to ask about availability for your visit.",
    ),
    "apartments_page": (
        "Apartments in Tenwek, Bomet | Lisa Apartments",
        "Browse short-stay apartment listings at Lisa Apartments in Tenwek, Bomet County. View available details and rates, then contact us to check your dates.",
    ),
    "book": (
        "Request Accommodation in Tenwek | Lisa Apartments",
        "Send Lisa Apartments a stay enquiry for Tenwek, Bomet County. Share your dates and our team will contact you about the current apartment options.",
    ),
    "contact": (
        "Contact Lisa Apartments | Tenwek, Bomet County",
        "Contact Lisa Apartments in Tenwek, Bomet County by phone, WhatsApp or message to ask about accommodation and current availability.",
    ),
}


@app.after_request
def security_headers(response):
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    response.headers.setdefault(
        "Permissions-Policy",
        "geolocation=(), microphone=(), camera=()",
    )
    if request.is_secure:
        response.headers.setdefault(
            "Strict-Transport-Security",
            "max-age=31536000; includeSubDomains",
        )
    if request.path == "/admin" or request.path.startswith(("/admin/", "/api/")):
        response.headers["X-Robots-Tag"] = "noindex, nofollow, noarchive"
    return response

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
    "logo_public_id": "",
    "favicon_image_path": "",
    "favicon_public_id": "",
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


def cloudinary_config():
    cloud_name = os.getenv("CLOUDINARY_CLOUD_NAME", "").strip()
    api_key = os.getenv("CLOUDINARY_API_KEY", "").strip()
    api_secret = os.getenv("CLOUDINARY_API_SECRET", "").strip()
    if cloud_name and api_key and api_secret:
        return cloudinary.config(
            cloud_name=cloud_name,
            api_key=api_key,
            api_secret=api_secret,
            secure=True,
        )

    # Keep deployments using the previous single-variable setting working.
    cloudinary_url = os.getenv("CLOUDINARY_URL", "")
    parsed = urlsplit(cloudinary_url)
    if parsed.scheme == "cloudinary" and parsed.hostname and parsed.username and parsed.password:
        return cloudinary.config(
            cloud_name=parsed.hostname,
            api_key=unquote(parsed.username),
            api_secret=unquote(parsed.password),
            secure=True,
        )

    raise RuntimeError(
        "Set CLOUDINARY_CLOUD_NAME, CLOUDINARY_API_KEY and "
        "CLOUDINARY_API_SECRET to enable image uploads."
    )


def upload_cloudinary_image(content, extension, folder, image_name=None):
    cloudinary_config()
    stream = io.BytesIO(content)
    stream.name = f"upload{extension}"
    safe_name = re.sub(
        r"[^a-z0-9]+",
        "-",
        Path(image_name or "").stem.lower(),
    ).strip("-")[:48]
    public_id = (
        f"{safe_name or 'image'}-{uuid.uuid4().hex[:12]}"
    )
    result = cloudinary.uploader.upload(
        stream,
        folder=folder,
        public_id=public_id,
        resource_type="image",
        overwrite=False,
        unique_filename=False,
    )
    secure_url = result.get("secure_url")
    public_id = result.get("public_id")
    if (
        not secure_url
        or not secure_url.startswith("https://res.cloudinary.com/")
        or not public_id
    ):
        raise RuntimeError("Cloudinary returned an incomplete image upload result.")
    return {"image_path": secure_url, "public_id": public_id}


def destroy_cloudinary_image(public_id):
    cloudinary_config()
    result = cloudinary.uploader.destroy(
        public_id,
        resource_type="image",
        invalidate=True,
    )
    if result.get("result") not in {"ok", "not found"}:
        raise RuntimeError("Cloudinary did not confirm image deletion.")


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
    endpoint = request.endpoint or ""
    page_title, page_description = SEO_PAGE_METADATA.get(
        endpoint,
        (settings["business_name"], ""),
    )
    public_page = endpoint in SEO_PAGE_METADATA
    canonical_url = public_site_url(url_for(endpoint)) if public_page else ""
    logo_path = settings.get("logo_image_path")
    social_image_paths = [
        image["image_path"] for image in hero_images[:1]
    ]
    if logo_path and logo_path not in social_image_paths:
        social_image_paths.append(logo_path)
    if not social_image_paths:
        social_image_paths.append(None)
    social_images = []
    for image_path in social_image_paths:
        is_featured_image = bool(hero_images and image_path == hero_images[0]["image_path"])
        image_url = (
            uploaded_image_url(
                image_path,
                width=1200,
                height=630,
                crop="fill",
            )
            if is_featured_image
            else uploaded_image_url(image_path, width=1200)
            if image_path
            else url_for("static", filename="images/image-fallback.svg")
        )
        social_images.append(
            {
                "url": public_site_url(image_url),
                "kind": (
                    "photo"
                    if is_featured_image
                    else "logo"
                    if image_path and image_path == logo_path
                    else "image"
                    if image_path
                    else "fallback"
                ),
                "dimensions": (
                    (1200, 630)
                    if is_featured_image
                    and urlsplit(image_path).netloc == "res.cloudinary.com"
                    else (None, None)
                    if image_path
                    else (1200, 800)
                ),
            }
        )
    social_image_url = social_images[0]["url"]
    structured_data = build_public_structured_data(
        settings,
        endpoint,
        canonical_url,
        social_image_url,
    ) if public_page else []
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
        "seo": {
            "title": page_title,
            "description": page_description,
            "canonical_url": canonical_url,
            "social_image_url": social_image_url,
            "social_images": social_images,
            "is_public": public_page,
            "google_site_verification": os.getenv(
                "GOOGLE_SITE_VERIFICATION", ""
            ).strip(),
            "structured_data": structured_data,
        },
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


def store_uploaded_images(files, cloudinary_folder):
    uploads = [image for image in files if image and image.filename]
    if not uploads:
        raise ValueError("Choose at least one photo to upload.")
    if len(uploads) > MAX_IMAGES_PER_UPLOAD:
        raise ValueError(f"Upload no more than {MAX_IMAGES_PER_UPLOAD} photos at a time.")

    prepared = []
    allowed_extensions = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".avif"}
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
        if extension == ".gif" and not content.startswith((b"GIF87a", b"GIF89a")):
            raise ValueError("A selected GIF file is not a valid GIF image.")
        if extension == ".avif" and not (
            len(content) >= 12 and content[4:12] in (b"ftypavif", b"ftypavis")
        ):
            raise ValueError("A selected AVIF file is not a valid AVIF image.")
        prepared.append((extension, content, Path(image.filename).stem))

    uploaded_assets = []
    try:
        for extension, content, image_name in prepared:
            uploaded_assets.append(
                upload_cloudinary_image(
                    content,
                    extension,
                    cloudinary_folder,
                    image_name=image_name,
                )
            )
    except (CloudinaryError, RuntimeError):
        for asset in uploaded_assets:
            destroy_cloudinary_image(asset["public_id"])
        raise
    return uploaded_assets


def prepare_brand_asset(upload, asset_type):
    if not upload or not upload.filename:
        return None

    extension = Path(upload.filename).suffix.lower()
    allowed_extensions = {
        "logo": {".jpg", ".jpeg", ".png", ".webp", ".gif", ".avif"},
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
    if extension == ".gif" and not content.startswith((b"GIF87a", b"GIF89a")):
        raise ValueError("The selected logo is not a valid GIF image.")
    if extension == ".avif" and not (
        len(content) >= 12 and content[4:12] in (b"ftypavif", b"ftypavis")
    ):
        raise ValueError("The selected logo is not a valid AVIF image.")
    if extension == ".ico" and not (
        content.startswith(b"\x00\x00\x01\x00")
        and len(content) >= 6
        and int.from_bytes(content[4:6], "little") > 0
    ):
        raise ValueError("The selected favicon is not a valid ICO image.")
    return extension, content, Path(upload.filename).stem


def remove_uploaded_image(image_path, public_id=None):
    if public_id:
        destroy_cloudinary_image(public_id)
        return
    if not re.fullmatch(
        r"uploads/[a-f0-9]{32}\.(?:jpg|jpeg|png|webp|gif|avif|ico)", image_path
    ):
        raise ValueError("Invalid image path stored in the database.")
    filename = Path(image_path).name
    for directory in dict.fromkeys((UPLOAD_DIRECTORY, LEGACY_UPLOAD_DIRECTORY)):
        path = directory / filename
        if path.is_file():
            path.unlink()
            return


def uploaded_image_url(image_path, width=None, height=None, crop="limit"):
    parsed = urlsplit(image_path)
    if (
        parsed.scheme == "https"
        and parsed.netloc == "res.cloudinary.com"
        and re.match(r"^/[A-Za-z0-9_-]+/image/upload/", parsed.path)
    ):
        transformations = ["f_auto", "q_auto"]
        if width:
            transformations.append(f"w_{int(width)}")
        if height:
            transformations.extend((f"h_{int(height)}", f"c_{crop}"))
        transformed_path = parsed.path.replace(
            "/image/upload/",
            f"/image/upload/{','.join(transformations)}/",
            1,
        )
        return parsed._replace(path=transformed_path).geturl()
    if not re.fullmatch(
        r"uploads/[a-f0-9]{32}\.(?:jpg|jpeg|png|webp|gif|avif|ico)", image_path
    ):
        raise ValueError("Invalid image path stored in the database.")
    return url_for("uploaded_file", filename=Path(image_path).name)


app.add_template_global(uploaded_image_url)


def public_site_url(path):
    path_parts = urlsplit(path)
    if path_parts.scheme in ("http", "https") and path_parts.hostname:
        scheme = (
            path_parts.scheme
            if path_parts.hostname in ("localhost", "127.0.0.1", "::1")
            else "https"
        )
        return path_parts._replace(scheme=scheme).geturl()

    configured_origin = (
        os.getenv("PUBLIC_SITE_URL", "").strip()
        or os.getenv("RENDER_EXTERNAL_URL", "").strip()
    )
    if configured_origin:
        parsed = urlsplit(configured_origin)
        if (
            parsed.scheme not in ("http", "https")
            or not parsed.hostname
            or parsed.username
            or parsed.password
        ):
            raise RuntimeError(
                "PUBLIC_SITE_URL must be an absolute HTTP(S) website origin."
            )
        scheme = (
            parsed.scheme
            if parsed.hostname in ("localhost", "127.0.0.1", "::1")
            else "https"
        )
        origin = f"{scheme}://{parsed.netloc}"
    else:
        parsed = urlsplit(request.host_url)
        scheme = (
            "http"
            if parsed.hostname in ("localhost", "127.0.0.1", "::1")
            else "https"
        )
        origin = f"{scheme}://{parsed.netloc}"
    return f"{origin.rstrip('/')}/{path.lstrip('/')}"


def build_public_structured_data(settings, endpoint, canonical_url, social_image_url):
    origin = public_site_url("/")
    business_name = settings["business_name"]
    description = SEO_PAGE_METADATA.get(endpoint, ("", ""))[1]
    organization_id = f"{origin}#organization"
    business_id = f"{origin}#lodging-business"
    website_id = f"{origin}#website"
    organization = {
        "@type": "Organization",
        "@id": organization_id,
        "name": business_name,
        "url": origin,
    }
    if settings.get("logo_image_path"):
        organization["logo"] = public_site_url(
            uploaded_image_url(settings["logo_image_path"], width=512)
        )
    graph = [
        organization,
        {
            "@type": "WebSite",
            "@id": website_id,
            "name": business_name,
            "url": origin,
            "publisher": {"@id": organization_id},
            "inLanguage": "en",
        },
        {
            "@type": "LodgingBusiness",
            "@id": business_id,
            "name": business_name,
            "url": origin,
            "description": description,
            "image": social_image_url,
            "address": {
                "@type": "PostalAddress",
                "addressLocality": "Tenwek",
                "addressRegion": "Bomet County",
                "addressCountry": "KE",
            },
        },
    ]
    if settings.get("public_phone"):
        graph[-1]["telephone"] = settings["public_phone"]

    breadcrumb_names = {
        "home": [],
        "apartments_page": [("Apartments", canonical_url)],
        "book": [("Request a stay", canonical_url)],
        "contact": [("Contact", canonical_url)],
    }
    breadcrumb_items = [
        {
            "@type": "ListItem",
            "position": 1,
            "name": "Home",
            "item": origin,
        }
    ]
    for name, item_url in breadcrumb_names.get(endpoint, []):
        breadcrumb_items.append(
            {
                "@type": "ListItem",
                "position": len(breadcrumb_items) + 1,
                "name": name,
                "item": item_url,
            }
        )
    graph.append(
        {
            "@type": "BreadcrumbList",
            "@id": f"{canonical_url}#breadcrumb",
            "itemListElement": breadcrumb_items,
        }
    )
    return {"@context": "https://schema.org", "@graph": graph}


def build_apartment_list_schema(apartments):
    items = []
    for position, apartment in enumerate(apartments, start=1):
        apartment_data = {
            "@type": "Apartment",
            "name": apartment["name"],
        }
        if apartment.get("description"):
            apartment_data["description"] = apartment["description"]
        images = apartment.get("images") or []
        if images:
            apartment_data["image"] = [
                uploaded_image_url(image["image_path"], width=1200)
                for image in images
            ]
        if apartment.get("capacity"):
            apartment_data["occupancy"] = {
                "@type": "QuantitativeValue",
                "maxValue": int(apartment["capacity"]),
                "unitText": "guests",
            }
        if apartment.get("amenities"):
            apartment_data["amenityFeature"] = [
                {
                    "@type": "LocationFeatureSpecification",
                    "name": amenity.strip(),
                    "value": True,
                }
                for amenity in apartment["amenities"].split(",")
                if amenity.strip()
            ]
        items.append(
            {
                "@type": "ListItem",
                "position": position,
                "item": apartment_data,
            }
        )
    return {
        "@context": "https://schema.org",
        "@type": "ItemList",
        "name": "Apartments at Lisa Apartments in Tenwek",
        "itemListElement": items,
    }


app.add_template_global(build_apartment_list_schema)


@app.route("/uploads/<path:filename>")
def uploaded_file(filename):
    if not re.fullmatch(
        r"[a-f0-9]{32}\.(?:jpg|jpeg|png|webp|gif|avif|ico)", filename
    ):
        abort(404)
    for directory in dict.fromkeys((UPLOAD_DIRECTORY, LEGACY_UPLOAD_DIRECTORY)):
        if (directory / filename).is_file():
            return send_from_directory(directory, filename)
    abort(404)


@app.route("/google054f86b6793087f9.html")
def google_site_verification():
    return send_from_directory(
        app.static_folder,
        "google054f86b6793087f9.html",
        mimetype="text/html",
    )


@app.route("/robots.txt")
def robots():
    return (
        "User-agent: *\n"
        "Allow: /\n"
        "Disallow: /admin\n"
        "Disallow: /api/\n"
        f"Sitemap: {public_site_url(url_for('sitemap'))}\n",
        200,
        {"Content-Type": "text/plain; charset=utf-8"},
    )


@app.route("/sitemap.xml")
def sitemap():
    xml = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">',
    ]
    for endpoint in SEO_PAGE_METADATA:
        page_url = public_site_url(url_for(endpoint))
        xml.append(
            "<url>"
            f"<loc>{escape(page_url)}</loc>"
            "</url>"
        )
    xml.append("</urlset>")
    return "\n".join(xml), 200, {"Content-Type": "application/xml; charset=utf-8"}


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
    search = request.args.get("search", "").strip()
    sort = request.args.get("sort", "featured")
    conn = db()
    cur = conn.cursor(dictionary=True)
    try:
        where = "WHERE is_active=1"
        params = []
        if search:
            where += " AND (name LIKE %s OR description LIKE %s OR amenities LIKE %s)"
            term = f"%{search}%"
            params.extend((term, term, term))
        order_by = {
            "price_low": "price_per_night ASC",
            "price_high": "price_per_night DESC",
            "name": "name ASC",
        }.get(sort, "id DESC")
        cur.execute(
            f"SELECT * FROM apartments {where} ORDER BY {order_by}",
            tuple(params),
        )
        apartments = cur.fetchall()
    finally:
        cur.close()
        conn.close()
    apartments = add_apartment_images(apartments)
    return render_template(
        "apartments.html",
        apartments=apartments,
        search=search,
        sort=sort,
        apartment_list_schema=build_apartment_list_schema(apartments),
    )


@app.route("/api/availability")
def availability():
    apartment_id = request.args.get("apartment_id")
    check_in = request.args.get("check_in", "")
    check_out = request.args.get("check_out", "")
    try:
        start = datetime.strptime(check_in, "%Y-%m-%d").date()
        end = datetime.strptime(check_out, "%Y-%m-%d").date()
        if end <= start:
            raise ValueError()
        apartment_id = int(apartment_id) if apartment_id else None
    except ValueError:
        return jsonify({"ok": False, "error": "Choose valid check-in and check-out dates."}), 400

    conn = db()
    cur = conn.cursor(dictionary=True)
    try:
        if apartment_id:
            cur.execute(
                "SELECT id, name, capacity FROM apartments "
                "WHERE id=%s AND is_active=1",
                (apartment_id,),
            )
            apartments = cur.fetchall()
        else:
            cur.execute(
                "SELECT id, name, capacity FROM apartments "
                "WHERE is_active=1 ORDER BY name"
            )
            apartments = cur.fetchall()

        available = []
        unavailable = []
        for apartment in apartments:
            cur.execute(
                """SELECT id FROM bookings
                WHERE apartment_id=%s
                  AND status IN ('Pending','Confirmed')
                  AND check_in < %s AND check_out > %s
                LIMIT 1""",
                (apartment["id"], end, start),
            )
            (unavailable if cur.fetchone() else available).append(apartment)
    finally:
        cur.close()
        conn.close()
    return jsonify({
        "ok": True,
        "available": available,
        "unavailable": unavailable,
        "nights": (end - start).days,
    })


@app.route("/book", methods=["GET", "POST"])
def book():
    conn = db()
    cur = conn.cursor(dictionary=True)
    try:
        cur.execute(
            "SELECT id, name, capacity FROM apartments "
            "WHERE is_active=1 ORDER BY name"
        )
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
        if len(name) > 150 or len(phone_number) > 40 or len(email_address) > 150:
            flash("Please shorten the contact details and try again.", "error")
            return render_template("book.html", apartments=apartments)
        if email_address and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email_address):
            flash("Please enter a valid email address.", "error")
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
                    "SELECT id, capacity FROM apartments "
                    "WHERE id=%s AND is_active=1",
                    (apartment_id,),
                )
                selected = cur.fetchone()
                if selected is None:
                    flash("Please choose an available apartment or select any option.", "error")
                    return render_template("book.html", apartments=apartments)
                if guests > selected[1]:
                    flash(
                        f"This apartment accommodates up to {selected[1]} guests.",
                        "error",
                    )
                    return render_template("book.html", apartments=apartments)
                cur.execute(
                    """SELECT id FROM bookings
                    WHERE apartment_id=%s
                      AND status IN ('Pending','Confirmed')
                      AND check_in < %s AND check_out > %s
                    LIMIT 1""",
                    (apartment_id, end, start),
                )
                if cur.fetchone():
                    flash(
                        "Those dates are already unavailable for this apartment. "
                        "Please choose another apartment or different dates.",
                        "error",
                    )
                    return render_template("book.html", apartments=apartments)
            booking_reference = f"LISA-{uuid.uuid4().hex[:8].upper()}"
            cur.execute(
                """INSERT INTO bookings
                (booking_reference, guest_name, guest_phone, guest_email, apartment_id, check_in, check_in_time,
                check_out, check_out_time, guests, notes, status)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,'Pending')""",
                (
                    booking_reference,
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
            f"Request {booking_reference} received. Our team will contact you to confirm availability.",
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
    raw_capacity = request.form.get("capacity", "1")
    amenities = request.form.get("amenities", "").strip()
    try:
        price = float(raw_price)
        capacity = int(raw_capacity)
        if not name or len(name) > 150 or not math.isfinite(price) or price < 0 or capacity < 1 or capacity > 20:
            raise ValueError()
    except ValueError:
        flash("Enter an apartment name and a valid non-negative nightly rate.", "error")
        return admin_section("apartments")
    conn = db()
    cur = conn.cursor()
    try:
        cur.execute(
            """INSERT INTO apartments
            (name, description, price_per_night, capacity, amenities)
            VALUES (%s,%s,%s,%s,%s)""",
            (name, description, price, capacity, amenities),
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
    raw_capacity = request.form.get("capacity", "1")
    amenities = request.form.get("amenities", "").strip()
    try:
        price = float(raw_price)
        capacity = int(raw_capacity)
        if not name or len(name) > 150 or not math.isfinite(price) or price < 0 or capacity < 1 or capacity > 20:
            raise ValueError()
    except ValueError:
        flash("Enter an apartment name and a valid non-negative nightly rate.", "error")
        return admin_section("apartments")
    conn = db()
    cur = conn.cursor()
    try:
        cur.execute(
            """UPDATE apartments
            SET name=%s, description=%s, price_per_night=%s, capacity=%s, amenities=%s
            WHERE id=%s""",
            (name, description, price, capacity, amenities, apartment_id),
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
            "SELECT image_path, public_id FROM apartment_images WHERE apartment_id=%s",
            (apartment_id,),
        )
        image_assets = cur.fetchall()
        cur.execute("DELETE FROM apartments WHERE id=%s", (apartment_id,))
        deleted = cur.rowcount
        conn.commit()
    finally:
        cur.close()
        conn.close()
    if not deleted:
        flash("Apartment was not found.", "error")
    else:
        cleanup_failed = False
        for image_path, public_id in image_assets:
            try:
                remove_uploaded_image(image_path, public_id)
            except (CloudinaryError, RuntimeError, ValueError) as exc:
                app.logger.warning(
                    "Could not remove image after deleting apartment %s: %s",
                    apartment_id,
                    exc,
                )
                cleanup_failed = True
        if cleanup_failed:
            flash(
                "Apartment deleted, but one or more photos could not be removed from storage.",
                "error",
            )
        else:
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
        image_assets = store_uploaded_images(
            request.files.getlist("images"),
            f"lisa-apartments/rooms/{apartment_id}",
        )
    except ValueError as exc:
        flash(str(exc), "error")
        return admin_section("apartments")
    except RuntimeError as exc:
        app.logger.warning("Apartment image upload is not configured: %s", exc)
        flash(str(exc), "error")
        return admin_section("apartments")
    except CloudinaryError:
        app.logger.exception("Cloudinary failed while uploading apartment photos.")
        flash("Cloudinary upload failed. Check its credentials and the application logs.", "error")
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
            """INSERT INTO apartment_images
            (apartment_id, image_path, public_id, sort_order) VALUES (%s,%s,%s,%s)""",
            [
                (
                    apartment_id,
                    asset["image_path"],
                    asset["public_id"],
                    next_order + index,
                )
                for index, asset in enumerate(image_assets)
            ],
        )
        conn.commit()
    except MySQLConnectorError:
        if conn is not None:
            conn.rollback()
        for asset in image_assets:
            remove_uploaded_image(asset["image_path"], asset["public_id"])
        raise
    finally:
        if cur is not None:
            cur.close()
        if conn is not None:
            conn.close()
    flash(f"{len(image_assets)} apartment photo(s) uploaded to Cloudinary.", "success")
    return admin_section("apartments")


@app.route(
    "/admin/image/<string:image_kind>/<int:image_id>/replace",
    methods=["POST"],
)
@admin_required
def replace_uploaded_image(image_kind, image_id):
    if image_kind == "apartment":
        table = "apartment_images"
        select_query = (
            "SELECT image_path, public_id, apartment_id "
            "FROM apartment_images WHERE id=%s"
        )
    elif image_kind == "site":
        table = "site_images"
        select_query = (
            "SELECT image_path, public_id, section "
            "FROM site_images WHERE id=%s"
        )
    else:
        abort(404)

    conn = db()
    cur = conn.cursor()
    try:
        cur.execute(select_query, (image_id,))
        previous = cur.fetchone()
    finally:
        cur.close()
        conn.close()
    if previous is None:
        flash("The image to replace was not found.", "error")
        return admin_section("apartments" if image_kind == "apartment" else "site-images")

    old_image_path, old_public_id, parent = previous
    folder = (
        f"lisa-apartments/rooms/{parent}"
        if image_kind == "apartment"
        else f"lisa-apartments/gallery/{parent}"
    )
    try:
        new_asset = store_uploaded_images(
            [request.files.get("image")],
            folder,
        )[0]
    except ValueError as exc:
        flash(str(exc), "error")
        return admin_section("apartments" if image_kind == "apartment" else "site-images")
    except RuntimeError as exc:
        app.logger.warning("Image replacement is not configured: %s", exc)
        flash(str(exc), "error")
        return admin_section("apartments" if image_kind == "apartment" else "site-images")
    except CloudinaryError:
        app.logger.exception("Cloudinary failed while replacing an image.")
        flash("Cloudinary upload failed. Check its credentials and the application logs.", "error")
        return admin_section("apartments" if image_kind == "apartment" else "site-images")

    conn = None
    cur = None
    try:
        conn = db()
        cur = conn.cursor()
        cur.execute(
            f"UPDATE `{table}` SET image_path=%s, public_id=%s WHERE id=%s",
            (new_asset["image_path"], new_asset["public_id"], image_id),
        )
        if cur.rowcount != 1:
            conn.rollback()
            destroy_cloudinary_image(new_asset["public_id"])
            flash("The image was changed before replacement could finish.", "error")
            return admin_section("apartments" if image_kind == "apartment" else "site-images")
        conn.commit()
    except MySQLConnectorError:
        if conn is not None:
            conn.rollback()
        destroy_cloudinary_image(new_asset["public_id"])
        raise
    finally:
        if cur is not None:
            cur.close()
        if conn is not None:
            conn.close()

    try:
        remove_uploaded_image(old_image_path, old_public_id)
    except (CloudinaryError, RuntimeError, ValueError) as exc:
        app.logger.warning("Could not remove replaced image %s: %s", image_id, exc)
        flash(
            "The replacement is live, but the previous image could not be removed from storage.",
            "error",
        )
    else:
        flash("Image replaced and stored on Cloudinary.", "success")
    return admin_section("apartments" if image_kind == "apartment" else "site-images")


@app.route("/admin/apartment-image/<int:image_id>/delete", methods=["POST"])
@admin_required
def delete_apartment_image(image_id):
    conn = db()
    cur = conn.cursor()
    try:
        cur.execute(
            "SELECT image_path, public_id FROM apartment_images WHERE id=%s",
            (image_id,),
        )
        row = cur.fetchone()
        if row is None:
            flash("Apartment photo was not found.", "error")
            return admin_section("apartments")
        image_path, public_id = row
        if public_id:
            try:
                destroy_cloudinary_image(public_id)
            except (CloudinaryError, RuntimeError):
                flash("The photo could not be deleted from Cloudinary; its record was kept.", "error")
                return admin_section("apartments")
        cur.execute("DELETE FROM apartment_images WHERE id=%s", (image_id,))
        conn.commit()
    finally:
        cur.close()
        conn.close()
    if not public_id:
        remove_uploaded_image(image_path)
    flash("Apartment photo deleted.", "success")
    return admin_section("apartments")


@app.route("/admin/site-images/<string:section>", methods=["POST"])
@admin_required
def upload_site_images(section):
    if section not in ("hero", "experience"):
        abort(404)
    try:
        image_assets = store_uploaded_images(
            request.files.getlist("images"),
            f"lisa-apartments/gallery/{section}",
        )
    except ValueError as exc:
        flash(str(exc), "error")
        return admin_section("site-images")
    except RuntimeError as exc:
        app.logger.warning("Gallery image upload is not configured: %s", exc)
        flash(str(exc), "error")
        return admin_section("site-images")
    except CloudinaryError:
        app.logger.exception("Cloudinary failed while uploading gallery photos.")
        flash("Cloudinary upload failed. Check its credentials and the application logs.", "error")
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
            """INSERT INTO site_images
            (section, image_path, public_id, sort_order) VALUES (%s,%s,%s,%s)""",
            [
                (
                    section,
                    asset["image_path"],
                    asset["public_id"],
                    next_order + index,
                )
                for index, asset in enumerate(image_assets)
            ],
        )
        conn.commit()
    except MySQLConnectorError:
        if conn is not None:
            conn.rollback()
        for asset in image_assets:
            remove_uploaded_image(asset["image_path"], asset["public_id"])
        raise
    finally:
        if cur is not None:
            cur.close()
        if conn is not None:
            conn.close()
    flash(f"{len(image_assets)} homepage photo(s) uploaded to Cloudinary.", "success")
    return admin_section("site-images")


@app.route("/admin/site-image/<int:image_id>/delete", methods=["POST"])
@admin_required
def delete_site_image(image_id):
    conn = db()
    cur = conn.cursor()
    try:
        cur.execute(
            "SELECT image_path, public_id FROM site_images WHERE id=%s",
            (image_id,),
        )
        row = cur.fetchone()
        if row is None:
            flash("Homepage photo was not found.", "error")
            return admin_section("site-images")
        image_path, public_id = row
        if public_id:
            try:
                destroy_cloudinary_image(public_id)
            except (CloudinaryError, RuntimeError):
                flash("The photo could not be deleted from Cloudinary; its record was kept.", "error")
                return admin_section("site-images")
        cur.execute("DELETE FROM site_images WHERE id=%s", (image_id,))
        conn.commit()
    finally:
        cur.close()
        conn.close()
    if not public_id:
        remove_uploaded_image(image_path)
    flash("Homepage photo deleted.", "success")
    return admin_section("site-images")


@app.route("/admin/settings", methods=["POST"])
@admin_required
def update_settings():
    text_fields = tuple(
        key
        for key in DEFAULT_SITE_SETTINGS
        if key
        not in (
            "logo_image_path",
            "logo_public_id",
            "favicon_image_path",
            "favicon_public_id",
        )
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
        for path_key, public_id_key, field_name, asset_type in (
            ("logo_image_path", "logo_public_id", "logo_file", "logo"),
            ("favicon_image_path", "favicon_public_id", "favicon_file", "favicon"),
        ):
            prepared = prepare_brand_asset(request.files.get(field_name), asset_type)
            if prepared:
                assets[path_key] = (public_id_key, prepared)
    except ValueError as exc:
        flash(str(exc), "error")
        return admin_section("site-settings")

    if not assets:
        flash("Choose a logo or favicon to upload.", "error")
        return admin_section("site-settings")

    uploaded_assets = {}
    old_assets = {}
    conn = None
    cur = None
    try:
        conn = db()
        cur = conn.cursor()
        for path_key, (
            public_id_key,
            (extension, content, image_name),
        ) in assets.items():
            old_values = {}
            for setting_key in (path_key, public_id_key):
                cur.execute(
                    "SELECT setting_value FROM site_settings WHERE setting_key=%s",
                    (setting_key,),
                )
                previous = cur.fetchone()
                old_values[setting_key] = previous[0] if previous else None
            old_assets[path_key] = (
                old_values[path_key],
                old_values[public_id_key],
            )
            uploaded = upload_cloudinary_image(
                content,
                extension,
                "lisa-apartments/logo"
                if path_key == "logo_image_path"
                else "lisa-apartments/general",
                image_name=image_name,
            )
            uploaded_assets[path_key] = uploaded
            cur.executemany(
                """INSERT INTO site_settings (setting_key, setting_value)
                VALUES (%s, %s)
                ON DUPLICATE KEY UPDATE setting_value=VALUES(setting_value)""",
                [
                    (path_key, uploaded["image_path"]),
                    (public_id_key, uploaded["public_id"]),
                ],
            )
        conn.commit()
    except MySQLConnectorError:
        if conn is not None:
            conn.rollback()
        for uploaded in uploaded_assets.values():
            destroy_cloudinary_image(uploaded["public_id"])
        raise
    except RuntimeError as exc:
        app.logger.warning("Brand image upload is not configured: %s", exc)
        if conn is not None:
            conn.rollback()
        for uploaded in uploaded_assets.values():
            destroy_cloudinary_image(uploaded["public_id"])
        flash(str(exc), "error")
        return admin_section("site-settings")
    except CloudinaryError:
        app.logger.exception("Cloudinary failed while uploading brand images.")
        if conn is not None:
            conn.rollback()
        for uploaded in uploaded_assets.values():
            destroy_cloudinary_image(uploaded["public_id"])
        flash("Cloudinary upload failed. Check its credentials and the application logs.", "error")
        return admin_section("site-settings")
    finally:
        if cur is not None:
            cur.close()
        if conn is not None:
            conn.close()

    cleanup_failed = False
    for image_path, public_id in old_assets.values():
        try:
            if public_id:
                destroy_cloudinary_image(public_id)
            elif image_path:
                remove_uploaded_image(image_path)
        except (CloudinaryError, RuntimeError, ValueError) as exc:
            app.logger.warning("Could not remove replaced brand asset: %s", exc)
            cleanup_failed = True
    if cleanup_failed:
        flash(
            "Brand assets were published, but one or more previous files could not be removed.",
            "error",
        )
    else:
        flash("Brand assets uploaded to Cloudinary and published.", "success")
    return admin_section("site-settings")


@app.route(
    "/admin/brand-assets/<string:asset_type>/delete",
    methods=["POST"],
)
@admin_required
def delete_brand_asset(asset_type):
    setting_keys = {
        "logo": ("logo_image_path", "logo_public_id"),
        "favicon": ("favicon_image_path", "favicon_public_id"),
    }
    if asset_type not in setting_keys:
        abort(404)
    image_key, public_id_key = setting_keys[asset_type]

    conn = db()
    cur = conn.cursor()
    try:
        cur.execute(
            "SELECT setting_key, setting_value FROM site_settings "
            "WHERE setting_key IN (%s, %s)",
            (image_key, public_id_key),
        )
        values = {key: value for key, value in cur.fetchall()}
        image_path = values.get(image_key)
        public_id = values.get(public_id_key)
        if not image_path:
            flash(f"No {asset_type} image is currently set.", "error")
            return admin_section("site-settings")

        if public_id:
            try:
                destroy_cloudinary_image(public_id)
            except (CloudinaryError, RuntimeError):
                flash(
                    f"The {asset_type} could not be deleted from Cloudinary; its setting was kept.",
                    "error",
                )
                return admin_section("site-settings")

        cur.execute(
            "DELETE FROM site_settings WHERE setting_key IN (%s, %s)",
            (image_key, public_id_key),
        )
        conn.commit()
    finally:
        cur.close()
        conn.close()

    if not public_id:
        try:
            remove_uploaded_image(image_path)
        except (CloudinaryError, RuntimeError, ValueError) as exc:
            app.logger.warning("Could not remove deleted %s asset: %s", asset_type, exc)
            flash(
                f"The {asset_type} was removed from the website, but its old file could not be deleted.",
                "error",
            )
            return admin_section("site-settings")
    flash(f"{asset_type.capitalize()} image deleted.", "success")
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
