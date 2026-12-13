"""Command-line administration (runs on the server, directly on the database).

  docker compose exec salus-plus python -m app.admin list-users
  docker compose exec salus-plus python -m app.admin reset-password EMAIL
  docker compose exec salus-plus python -m app.admin create-admin EMAIL

If the app is not running: docker compose run --rm salus-plus python -m app.admin reset-password EMAIL
"""
from __future__ import annotations

import getpass
import os
import sys

from .db import DB
from .secrets_util import hash_password

MIN_PASSWORD = 8


def _ask_password() -> str:
    p1 = getpass.getpass("New password (min. 8 characters): ")
    if len(p1) < MIN_PASSWORD:
        sys.exit(f"The password must have at least {MIN_PASSWORD} characters.")
    if getpass.getpass("Repeat password: ") != p1:
        sys.exit("Passwords do not match.")
    return p1


def main(argv: list[str]) -> None:
    db = DB(os.environ.get("DB_PATH", "/data/salus.db"))
    cmd = argv[1] if len(argv) > 1 else ""
    if cmd == "list-users":
        for u in db.users():
            print(f"{u['id']:>3}  {u['email']}  {'admin' if u['is_admin'] else 'user'}  thermostats: {len(db.thermostats(u['id']))}")
    elif cmd == "reset-password" and len(argv) == 3:
        u = db.user_by_email(argv[2])
        if not u:
            sys.exit("No such user: " + argv[2])
        db.set_password(u["id"], hash_password(_ask_password()))   # invalidates their old sessions
        print("Password changed.")
    elif cmd == "create-admin" and len(argv) == 3:
        if db.user_by_email(argv[2]):
            sys.exit("User already exists: " + argv[2])
        db.add_user(argv[2], hash_password(_ask_password()), is_admin=True)
        print("Admin created.")
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main(sys.argv)
