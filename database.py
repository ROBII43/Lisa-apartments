
import os
import re
from pathlib import Path
from threading import Lock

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


def _database_name():
    name = os.getenv("DB_NAME", "lisa_apartments")
    if not re.fullmatch(r"[A-Za-z0-9_]+", name):
        raise ValueError(
            "DB_NAME may contain only letters, numbers, and underscores."
        )
    return name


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
