"""Generate a hash for the dashboard password: python -m app.hashpw"""
import getpass

from .secrets_util import hash_password

p1 = getpass.getpass("New dashboard password: ")
if len(p1) < 10:
    raise SystemExit("Use at least 10 characters.")
if p1 != getpass.getpass("Repeat: "):
    raise SystemExit("Passwords do not match.")
print(hash_password(p1))
