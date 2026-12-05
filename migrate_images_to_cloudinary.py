import re
from pathlib import Path
from urllib.parse import urlsplit

from app import (
    LEGACY_UPLOAD_DIRECTORY,
    UPLOAD_DIRECTORY,
    cloudinary_config,
    destroy_cloudinary_image,
    upload_cloudinary_image,
)
from database import ensure_schema, get_connection
from mysql.connector.errors import Error as MySQLConnectorError


LOCAL_IMAGE_PATTERN = re.compile(
    r"[a-f0-9]{32}\.(?:jpg|jpeg|png|webp|gif|avif|ico)"
)


def local_image_file(image_path):
    if not isinstance(image_path, str):
        return None
    normalized = image_path.replace("\\", "/")
    filename = normalized.rsplit("/", 1)[-1]
    if not LOCAL_IMAGE_PATTERN.fullmatch(filename):
        return None
    if normalized not in (filename, f"uploads/{filename}", f"static/uploads/{filename}"):
        return None
    for directory in dict.fromkeys((UPLOAD_DIRECTORY, LEGACY_UPLOAD_DIRECTORY)):
        candidate = Path(directory) / filename
        if candidate.is_file():
            return candidate
    return None


def is_cloudinary_url(image_path):
    parsed = urlsplit(image_path or "")
    return (
        parsed.scheme == "https"
        and parsed.netloc == "res.cloudinary.com"
        and "/image/upload/" in parsed.path
    )


def migrate_record(connection, cursor, table, record_id, image_path, folder):
    if is_cloudinary_url(image_path):
        return "already"
    file_path = local_image_file(image_path)
    if file_path is None:
        print(f"SKIP {table} #{record_id}: local image is missing or path is unsupported ({image_path})")
        return "missing"

    extension = file_path.suffix.lower()
    asset = upload_cloudinary_image(file_path.read_bytes(), extension, folder)
    try:
        cursor.execute(
            f"UPDATE `{table}` SET image_path=%s, public_id=%s WHERE id=%s",
            (asset["image_path"], asset["public_id"], record_id),
        )
        if cursor.rowcount != 1:
            connection.rollback()
            destroy_cloudinary_image(asset["public_id"])
            raise RuntimeError(f"Image record {table} #{record_id} changed during migration.")
        connection.commit()
    except MySQLConnectorError:
        connection.rollback()
        destroy_cloudinary_image(asset["public_id"])
        raise

    return "migrated"


def migrate_setting(connection, cursor, setting_key, public_id_key, folder):
    cursor.execute(
        "SELECT setting_value FROM site_settings WHERE setting_key=%s",
        (setting_key,),
    )
    row = cursor.fetchone()
    if row is None or not row[0] or is_cloudinary_url(row[0]):
        return "already"

    image_path = row[0]
    file_path = local_image_file(image_path)
    if file_path is None:
        print(f"SKIP site_settings.{setting_key}: local image is missing or path is unsupported ({image_path})")
        return "missing"

    asset = upload_cloudinary_image(
        file_path.read_bytes(),
        file_path.suffix.lower(),
        folder,
    )
    try:
        cursor.executemany(
            """INSERT INTO site_settings (setting_key, setting_value)
            VALUES (%s, %s)
            ON DUPLICATE KEY UPDATE setting_value=VALUES(setting_value)""",
            [
                (setting_key, asset["image_path"]),
                (public_id_key, asset["public_id"]),
            ],
        )
        connection.commit()
    except MySQLConnectorError:
        connection.rollback()
        destroy_cloudinary_image(asset["public_id"])
        raise
    return "migrated"


def main():
    cloudinary_config()
    ensure_schema()
    connection = get_connection()
    cursor = connection.cursor()
    counts = {"migrated": 0, "missing": 0, "already": 0}
    try:
        for table, query in (
            (
                "apartment_images",
                "SELECT id, apartment_id, image_path FROM apartment_images",
            ),
            (
                "site_images",
                "SELECT id, section, image_path FROM site_images",
            ),
        ):
            cursor.execute(query)
            rows = cursor.fetchall()
            for record_id, parent, image_path in rows:
                folder = (
                    f"lisa-apartments/rooms/{parent}"
                    if table == "apartment_images"
                    else f"lisa-apartments/gallery/{parent}"
                )
                result = migrate_record(
                    connection,
                    cursor,
                    table,
                    record_id,
                    image_path,
                    folder,
                )
                counts[result] += 1

        for setting_key, public_id_key, folder in (
            ("logo_image_path", "logo_public_id", "lisa-apartments/logo"),
            ("favicon_image_path", "favicon_public_id", "lisa-apartments/general"),
        ):
            result = migrate_setting(
                connection,
                cursor,
                setting_key,
                public_id_key,
                folder,
            )
            counts[result] += 1
    finally:
        cursor.close()
        connection.close()

    print(
        "Migration complete: "
        f"{counts['migrated']} migrated, {counts['already']} already remote, "
        f"{counts['missing']} missing local files."
    )
    print("Original local files were kept unchanged.")


if __name__ == "__main__":
    main()
