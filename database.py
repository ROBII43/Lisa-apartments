
import os
import re
from pathlib import Path

import mysql.connector
from dotenv import load_dotenv

load_dotenv()

_schema_ready = False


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


def get_connection():
    return mysql.connector.connect(**_connection_config())


def ensure_schema():
    global _schema_ready

    if _schema_ready:
        return

    connection = mysql.connector.connect(
        **_connection_config(include_database=False)
    )
    cursor = connection.cursor()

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
            cursor.execute(
                f"SHOW COLUMNS FROM bookings LIKE '{column}'"
            )

            if cursor.fetchone() is None:
                cursor.execute(
                    f"ALTER TABLE bookings ADD COLUMN {column} TIME NULL"
                )

        cursor.execute("SHOW COLUMNS FROM apartments LIKE 'capacity'")
        if cursor.fetchone() is None:
            cursor.execute(
                "ALTER TABLE apartments ADD COLUMN capacity INT NOT NULL DEFAULT 1"
            )

        cursor.execute("SHOW COLUMNS FROM bookings LIKE 'booking_reference'")
        if cursor.fetchone() is None:
            cursor.execute(
                "ALTER TABLE bookings ADD COLUMN booking_reference VARCHAR(20) NULL"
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
            cursor.execute(
                "ALTER TABLE bookings "
                "MODIFY COLUMN booking_reference VARCHAR(20) NOT NULL"
            )
            cursor.execute(
                "SHOW INDEX FROM bookings WHERE Key_name='idx_bookings_reference'"
            )
            if cursor.fetchone() is None:
                cursor.execute(
                    "CREATE UNIQUE INDEX idx_bookings_reference "
                    "ON bookings (booking_reference)"
                )

        for table, column in (
            ("site_images", "public_id"),
            ("apartment_images", "public_id"),
        ):
            cursor.execute(
                f"SHOW COLUMNS FROM `{table}` LIKE '{column}'"
            )
            if cursor.fetchone() is None:
                cursor.execute(
                    f"ALTER TABLE `{table}` ADD COLUMN `{column}` VARCHAR(255) NULL"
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
