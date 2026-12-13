# Security

Salus Plus controls a heating system and stores the credentials of your Salus cloud account (encrypted), so please treat it like any other self-hosted service that touches your home.

## Reporting a vulnerability

Please **do not open a public issue** for security problems. Use GitHub's private vulnerability reporting
("Security" tab → "Report a vulnerability") and include steps to reproduce. You will get an answer as soon as possible.

## Notes for operators

- Never expose the dashboard directly to the internet over plain HTTP. Put it behind a reverse proxy with HTTPS and set `HTTPS_ONLY=1`.
- Secrets live in `./secrets/` (Docker secrets, `chmod 600`). Do not commit them and do not put them in an unencrypted backup.
- Back up `./data/salus.db` **and** keep `secrets/secret_key` somewhere safe and separate: the Salus passwords in the database can only be decrypted with that key.
- Dashboard passwords are stored as scrypt hashes; Salus passwords are encrypted (AES, key derived from `secret_key`) because Salus needs the real password on every login.
- Login attempts are rate-limited per IP; the Telegram bot only answers linked private chats.
- This project talks to an unofficial, undocumented vendor API. It is not audited; use it at your own risk.
