import getpass

from werkzeug.security import generate_password_hash

from database import ensure_schema, get_connection

username = input("Admin username: ").strip()
password = getpass.getpass("Admin password (minimum 12 characters): ")
if len(password) < 12:
    raise SystemExit("Use a password of at least 12 characters.")
if not username or len(username) > 80:
    raise SystemExit("Choose a username between 1 and 80 characters.")

ensure_schema()
conn = get_connection()
cur = conn.cursor()
try:
    cur.execute("SELECT id FROM admins WHERE username=%s", (username,))
    if cur.fetchone():
        raise SystemExit("That admin username already exists.")

    cur.execute(
        "INSERT INTO admins (username,password_hash) VALUES (%s,%s)",
        (username, generate_password_hash(password)),
    )
    conn.commit()
finally:
    cur.close()
    conn.close()

print("Admin account created.")
