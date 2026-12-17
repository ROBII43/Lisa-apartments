
import os
import re
from pathlib import Path
from threading import Lock
from urllib.parse import urlsplit

import mysql.connector
from dotenv import load_dotenv

load_dotenv()

_schema_ready = False
_schema_lock = Lock()


def _fetch_all(cursor):
    if hasattr(cursor, "fetchall"):
        return cursor.fetchall()
    row = cursor.fetchone()
    return [row] if row is not None else []


def _column_exists(cursor, table, column):
    cursor.execute(
        f"SHOW COLUMNS FROM `{table}` LIKE %s",
        (column,),
    )
    return bool(_fetch_all(cursor))


def _add_column_if_missing(cursor, table, column, definition):
    if _column_exists(cursor, table, column):
        return
    try:
        cursor.execute(
            f"ALTER TABLE `{table}` ADD COLUMN `{column}` {definition}"
        )
    except mysql.connector.Error as exc:
        if exc.errno != 1060 or not _column_exists(cursor, table, column):
            raise


def _create_unique_index_if_missing(cursor, table, index_name, column):
    cursor.execute(
        f"SHOW INDEX FROM `{table}` "
        "WHERE Column_name=%s AND Non_unique=0",
        (column,),
    )
    if _fetch_all(cursor):
        return
    try:
        cursor.execute(
            f"CREATE UNIQUE INDEX `{index_name}` ON `{table}` (`{column}`)"
        )
    except mysql.connector.Error as exc:
        cursor.execute(
            f"SHOW INDEX FROM `{table}` "
            "WHERE Column_name=%s AND Non_unique=0",
            (column,),
        )
        if exc.errno != 1061 or not _fetch_all(cursor):
            raise


def _create_index_if_missing(cursor, table, index_name, columns):
    cursor.execute(
        "SHOW INDEX FROM `{}` WHERE Key_name=%s".format(table),
        (index_name,),
    )
    if _fetch_all(cursor):
        return
    quoted_columns = ", ".join(f"`{column}`" for column in columns)
    try:
        cursor.execute(
            f"CREATE INDEX `{index_name}` ON `{table}` ({quoted_columns})"
        )
    except mysql.connector.Error as exc:
        cursor.execute(
            "SHOW INDEX FROM `{}` WHERE Key_name=%s".format(table),
            (index_name,),
        )
        if exc.errno != 1061 or not _fetch_all(cursor):
            raise


def _create_foreign_key_if_missing(cursor, table, constraint_name, definition):
    cursor.execute(
        "SELECT CONSTRAINT_NAME FROM information_schema.REFERENTIAL_CONSTRAINTS "
        "WHERE CONSTRAINT_SCHEMA=DATABASE() AND CONSTRAINT_NAME=%s",
        (constraint_name,),
    )
    if _fetch_all(cursor):
        return
    try:
        cursor.execute(
            f"ALTER TABLE `{table}` ADD CONSTRAINT `{constraint_name}` {definition}"
        )
    except mysql.connector.Error as exc:
        cursor.execute(
            "SELECT CONSTRAINT_NAME FROM information_schema.REFERENTIAL_CONSTRAINTS "
            "WHERE CONSTRAINT_SCHEMA=DATABASE() AND CONSTRAINT_NAME=%s",
            (constraint_name,),
        )
        if exc.errno != 1826 or not _fetch_all(cursor):
            raise


def _database_name():
    name = os.getenv("DB_NAME", "lisa_apartments")
    if not re.fullmatch(r"[A-Za-z0-9_]+", name):
        raise ValueError(
            "DB_NAME may contain only letters, numbers, and underscores."
        )
    return name


def _legacy_room_number(listing_name):
    match = re.fullmatch(
        r"(?:standard\s+|economy\s+)?room\s*#?\s*(\d+)",
        str(listing_name or "").strip(),
        re.IGNORECASE,
    )
    return int(match.group(1)) if match else None


def _is_cloudinary_https_url(value):
    try:
        parsed = urlsplit(str(value or ""))
        hostname = parsed.hostname
    except ValueError:
        return False
    return (
        parsed.scheme == "https"
        and (hostname or "").lower() == "res.cloudinary.com"
    )


def _connection_config(include_database=True):
    config = {
        "host": os.getenv("DB_HOST", "localhost"),
        "port": int(os.getenv("DB_PORT", "4000")),
        "user": os.getenv("DB_USER", "root"),
        "password": os.getenv("DB_PASSWORD", ""),
        "use_pure": True,
        "ssl_ca": os.getenv("DB_SSL_CA"),
        "ssl_verify_cert": True,
        "ssl_verify_identity": True,
        "connection_timeout": 20,
    }

    if include_database:
        config["database"] = _database_name()

    return config


def _connect(config):
    connection = mysql.connector.connect(**config)
    cursor = connection.cursor()
    try:
        cursor.execute("SET time_zone = '+00:00'")
    except mysql.connector.Error:
        connection.close()
        raise
    finally:
        cursor.close()
    return connection


def get_connection():
    return _connect(_connection_config())


def ensure_schema():
    with _schema_lock:
        _ensure_schema_locked()


def _ensure_schema_locked():
    global _schema_ready

    if _schema_ready:
        return

    connection = _connect(_connection_config(include_database=False))
    cursor = connection.cursor(buffered=True)

    try:
        database_name = _database_name()

        cursor.execute(
            f"CREATE DATABASE IF NOT EXISTS `{database_name}` "
            "CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci"
        )

        cursor.execute(f"USE `{database_name}`")

        schema_path = Path(__file__).with_name("schema.sql")

        schema = "\n".join(
            line
            for line in schema_path.read_text(
                encoding="utf-8"
            ).splitlines()
            if not line.lstrip().startswith("--")
        )

        for statement in schema.split(";"):
            statement = statement.strip()

            if not statement:
                continue

            if statement.upper().startswith(
                ("CREATE DATABASE ", "USE ")
            ):
                continue

            cursor.execute(statement)

        for column in ("check_in_time", "check_out_time"):
            _add_column_if_missing(
                cursor,
                "bookings",
                column,
                "TIME NULL",
            )

        _add_column_if_missing(
            cursor,
            "apartments",
            "capacity",
            "INT NOT NULL DEFAULT 1",
        )
        for column, definition in (
            ("category_key", "VARCHAR(32) NULL"),
            ("room_start", "INT NULL"),
            ("room_end", "INT NULL"),
            ("discount_enabled", "BOOLEAN NOT NULL DEFAULT FALSE"),
            ("discount_type", "VARCHAR(20) NULL"),
            ("discount_value", "DECIMAL(10,2) NOT NULL DEFAULT 0"),
            ("discount_start_date", "DATE NULL"),
            ("discount_end_date", "DATE NULL"),
        ):
            _add_column_if_missing(cursor, "apartments", column, definition)
        _create_unique_index_if_missing(
            cursor,
            "apartments",
            "idx_apartments_category_key",
            "category_key",
        )

        _add_column_if_missing(
            cursor,
            "bookings",
            "booking_reference",
            "VARCHAR(20) NULL",
        )
        cursor.execute(
            "SELECT id FROM bookings "
            "WHERE booking_reference IS NULL OR booking_reference=''"
        )
        missing = cursor.fetchall()
        for (booking_id,) in missing:
            cursor.execute(
                "UPDATE bookings "
                "SET booking_reference=%s "
                "WHERE id=%s",
                (f"LISA-{booking_id:06d}", booking_id),
            )
        cursor.execute("SHOW COLUMNS FROM bookings LIKE 'booking_reference'")
        booking_reference = cursor.fetchone()
        if booking_reference and booking_reference[2] == "YES":
            cursor.execute(
                "ALTER TABLE bookings "
                "MODIFY COLUMN booking_reference VARCHAR(20) NOT NULL"
            )
        _create_unique_index_if_missing(
            cursor,
            "bookings",
            "idx_bookings_reference",
            "booking_reference",
        )

        for table, column in (
            ("site_images", "public_id"),
            ("apartment_images", "public_id"),
        ):
            _add_column_if_missing(
                cursor,
                table,
                column,
                "VARCHAR(255) NULL",
            )

        _add_column_if_missing(
            cursor,
            "bookings",
            "booking_value",
            "DECIMAL(10,2) NULL",
        )
        for column, definition in (
            ("room_id", "INT NULL"),
            ("rooms_booked", "INT NOT NULL DEFAULT 1"),
            ("nights", "INT NOT NULL DEFAULT 1"),
            ("price_per_room_per_night", "DECIMAL(10,2) NULL"),
            ("capacity_per_room", "INT NULL"),
            ("original_booking_value", "DECIMAL(10,2) NULL"),
            ("discount_amount", "DECIMAL(10,2) NULL"),
            ("discounted_booking", "BOOLEAN NOT NULL DEFAULT FALSE"),
        ):
            _add_column_if_missing(cursor, "bookings", column, definition)

        _create_foreign_key_if_missing(
            cursor,
            "bookings",
            "fk_booking_room",
            "FOREIGN KEY (`room_id`) REFERENCES `apartment_rooms` (`id`) "
            "ON DELETE SET NULL",
        )
        _create_index_if_missing(
            cursor,
            "bookings",
            "idx_booking_room_dates",
            ("room_id", "status", "check_in", "check_out"),
        )

        for category in (
            (
                "standard",
                "Standard Rooms",
                1,
                20,
                4000,
                2,
                "Comfortable standard rooms for your stay in Tenwek.",
            ),
            (
                "economy",
                "Economy Rooms",
                21,
                30,
                2000,
                1,
                "Simple, comfortable accommodation at an accessible rate.",
            ),
        ):
            cursor.execute(
                """INSERT IGNORE INTO apartments
                (name, description, price_per_night, capacity, amenities,
                 is_active, category_key, room_start, room_end)
                VALUES (%s,%s,%s,%s,'',TRUE,%s,%s,%s)""",
                (
                    category[1],
                    category[6],
                    category[4],
                    category[5],
                    category[0],
                    category[2],
                    category[3],
                ),
            )
        cursor.execute(
            """UPDATE apartments SET capacity=LEAST(capacity,
            CASE category_key WHEN 'economy' THEN 1 ELSE 2 END)
            WHERE category_key IN ('economy','standard')"""
        )
        cursor.execute(
            """SELECT id, category_key FROM apartments
            WHERE category_key IS NOT NULL FOR UPDATE"""
        )
        category_ids = {
            category_key: category_id
            for category_id, category_key in cursor.fetchall()
        }
        cursor.execute(
            "SELECT id, room_start, room_end FROM apartments "
            "WHERE category_key IS NOT NULL"
        )
        for category_id, room_start, room_end in cursor.fetchall():
            if room_start is None or room_end is None:
                continue
            cursor.executemany(
                """INSERT IGNORE INTO apartment_rooms
                (room_number, category_id, status) VALUES (%s,%s,'Available')""",
                [
                    (room_number, category_id)
                    for room_number in range(room_start, room_end + 1)
                ],
            )

        cursor.execute(
            """SELECT room_number, category_id FROM apartment_rooms"""
        )
        room_categories = {
            room_number: category_id
            for room_number, category_id in cursor.fetchall()
        }
        category_id_set = tuple(category_ids.values())
        cursor.execute(
            """SELECT DISTINCT image.apartment_id
            FROM apartment_images image
            JOIN apartments destination ON destination.id=image.apartment_id
            WHERE destination.category_key IS NOT NULL"""
        )
        categories_with_photos = {
            row[0] for row in cursor.fetchall()
        }
        category_sort_orders = {
            category_id: 0
            for category_id in category_id_set
        }
        cursor.execute(
            """SELECT image.apartment_id, image.image_path, image.public_id,
            image.sort_order, legacy.name
            FROM apartment_images image
            JOIN apartments legacy ON legacy.id=image.apartment_id
            WHERE legacy.category_key IS NULL
            ORDER BY image.apartment_id, image.sort_order, image.id"""
        )
        legacy_images = cursor.fetchall()
        cursor.execute(
            """SELECT id, name, image_url FROM apartments
            WHERE category_key IS NULL AND image_url IS NOT NULL"""
        )
        legacy_image_urls = cursor.fetchall()
        copied_image_paths = set()
        for (
            _source_apartment_id,
            image_path,
            public_id,
            _sort_order,
            listing_name,
        ) in legacy_images:
            room_number = _legacy_room_number(listing_name)
            category_id = room_categories.get(room_number)
            if (
                category_id not in category_id_set
                or category_id in categories_with_photos
                or not _is_cloudinary_https_url(image_path)
                or (category_id, image_path) in copied_image_paths
            ):
                continue
            cursor.execute(
                """INSERT INTO apartment_images
                (apartment_id, image_path, public_id, sort_order)
                VALUES (%s,%s,%s,%s)""",
                (
                    category_id,
                    image_path,
                    public_id,
                    category_sort_orders[category_id],
                ),
            )
            category_sort_orders[category_id] += 1
            copied_image_paths.add((category_id, image_path))
        for _source_id, listing_name, image_path in legacy_image_urls:
            room_number = _legacy_room_number(listing_name)
            category_id = room_categories.get(room_number)
            if (
                category_id not in category_id_set
                or category_id in categories_with_photos
                or not _is_cloudinary_https_url(image_path)
                or (category_id, image_path) in copied_image_paths
            ):
                continue
            cursor.execute(
                """INSERT INTO apartment_images
                (apartment_id, image_path, public_id, sort_order)
                VALUES (%s,%s,NULL,%s)""",
                (
                    category_id,
                    image_path,
                    category_sort_orders[category_id],
                ),
            )
            category_sort_orders[category_id] += 1
            copied_image_paths.add((category_id, image_path))

        cursor.execute(
            """SELECT b.id, a.name FROM bookings b
            JOIN apartments a ON a.id=b.apartment_id
            WHERE b.room_id IS NULL AND a.category_key IS NULL"""
        )
        legacy_bookings = cursor.fetchall()
        cursor.execute("SELECT id, room_number FROM apartment_rooms")
        room_ids = {
            room_number: room_id
            for room_id, room_number in cursor.fetchall()
        }
        for booking_id, listing_name in legacy_bookings:
            room_number = _legacy_room_number(listing_name)
            if room_number is not None:
                room_id = room_ids.get(room_number)
                if room_id is not None:
                    cursor.execute(
                        "UPDATE bookings SET room_id=%s "
                        "WHERE id=%s AND room_id IS NULL",
                        (room_id, booking_id),
                    )

        cursor.execute(
            """UPDATE bookings SET nights=GREATEST(DATEDIFF(check_out, check_in),1)"""
        )
        cursor.execute(
            """UPDATE bookings b LEFT JOIN apartments a ON a.id=b.apartment_id
            SET b.capacity_per_room=COALESCE(a.capacity,1)
            WHERE b.capacity_per_room IS NULL"""
        )
        cursor.execute(
            """UPDATE bookings SET price_per_room_per_night=
            ROUND(booking_value / nights,2)
            WHERE price_per_room_per_night IS NULL
              AND booking_value IS NOT NULL AND nights > 0"""
        )
        cursor.execute(
            """INSERT IGNORE INTO booking_rooms (booking_id, room_id)
            SELECT id, room_id FROM bookings WHERE room_id IS NOT NULL"""
        )

        cursor.execute("SHOW COLUMNS FROM bookings LIKE 'status'")
        booking_status = cursor.fetchone()
        if booking_status and "Approved" not in booking_status[1]:
            cursor.execute(
                "ALTER TABLE bookings MODIFY COLUMN status "
                "ENUM('Pending','Confirmed','Approved','Rejected','Cancelled','Completed') "
                "NOT NULL DEFAULT 'Pending'"
            )

        enquiry_columns = (
            ("email", "VARCHAR(254) NULL"),
            ("subject", "VARCHAR(255) NULL"),
            ("category", "ENUM('contact','inquiry') NOT NULL DEFAULT 'contact'"),
            ("status", "ENUM('New','In Progress','Responded','Closed') "
             "NOT NULL DEFAULT 'New'"),
        )
        for column, definition in enquiry_columns:
            _add_column_if_missing(
                cursor,
                "enquiries",
                column,
                definition,
            )

        _add_column_if_missing(
            cursor,
            "admins",
            "role",
            "VARCHAR(30) NOT NULL DEFAULT 'super_admin'",
        )

        for column, definition in (
            ("reply_to_email", "VARCHAR(254) NULL"),
            ("provider", "VARCHAR(30) NOT NULL DEFAULT 'smtp'"),
            ("provider_message_id", "VARCHAR(255) NULL"),
            ("http_status_code", "SMALLINT UNSIGNED NULL"),
            ("delivery_status", "VARCHAR(40) NULL"),
            ("delivered_at", "DATETIME NULL"),
        ):
            _add_column_if_missing(
                cursor,
                "email_logs",
                column,
                definition,
            )
        _add_column_if_missing(
            cursor,
            "ai_conversations",
            "booking_draft",
            "MEDIUMTEXT NULL",
        )
        _add_column_if_missing(
            cursor,
            "ai_conversations",
            "booking_state",
            "MEDIUMTEXT NULL",
        )
        _create_index_if_missing(
            cursor,
            "email_logs",
            "idx_email_logs_provider_message",
            ("provider", "provider_message_id"),
        )

        cursor.execute(
            "INSERT IGNORE INTO site_settings "
            "(setting_key, setting_value) "
            "VALUES ('initial_faqs_seeded', '1')"
        )

        if cursor.rowcount == 1:
            initial_faqs = (
                (
                    "Is my stay confirmed when I submit a request?",
                    "Not yet. A request is an enquiry only. Our team will contact you to confirm availability before your stay is finalized.",
                    1,
                ),
                (
                    "Can I ask about rates or a specific apartment?",
                    "Yes. Choose an apartment in the request form or contact us directly with your questions and dates.",
                    2,
                ),
                (
                    "Can I pay online through this website?",
                    "No online payment is collected here. The website sends your enquiry to our team so you can discuss the next steps directly.",
                    3,
                ),
            )

            cursor.executemany(
                "INSERT INTO faqs "
                "(question, answer, sort_order) "
                "VALUES (%s, %s, %s)",
                initial_faqs,
            )

        connection.commit()
        _schema_ready = True

    finally:
        cursor.close()
        connection.close()
