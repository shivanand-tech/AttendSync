# AttendSync — Security Architecture & Hardening Guide

## 1. Authentication Security

- **Password Storage**: Uses Django's PBKDF2 with SHA-256 password hashing. Passwords are never stored in plain text.
- **Password Strength**: Minimum 8 characters with complexity validators (`MinimumLengthValidator`, `CommonPasswordValidator`, `NumericPasswordValidator`, `UserAttributeSimilarityValidator`).
- **Account Enumeration Defense**: The login interface returns generic error messages (*"Invalid credentials. Please verify your username and password, or contact an administrator."*) for both incorrect passwords and non-existent usernames.
- **Deactivated Account Enforcement**: Inactive accounts are prohibited from session generation.
- **Safe Next URL Validation**: Login redirects validate `next` parameters using Django's `url_has_allowed_host_and_scheme` to stop Open Redirect attacks.

---

## 2. Brute-Force & Denial-of-Service Defense

- **Active Rate Limiting**: The `accounts/rate_limit.py` module tracks failed attempts per `(username, client_ip)`.
- **Threshold**: 5 consecutive failures triggers a 15-minute temporary lockout.
- **Audit Logging**: Every rate-limit lockout is logged with the target handle and originating IP.

---

## 3. Session & Transport Hardening

- `SESSION_COOKIE_HTTPONLY = True` (prevents cross-site script access to session cookies)
- `X_FRAME_OPTIONS = 'DENY'` (clickjacking prevention)
- `SECURE_BROWSER_XSS_FILTER = True` (enables browser XSS filtering)
- `SECURE_CONTENT_TYPE_NOSNIFF = True` (disables MIME-type sniffing)
- **Production Toggles (via `.env`)**:
  - `SECURE_SSL_REDIRECT=True`
  - `SESSION_COOKIE_SECURE=True`
  - `CSRF_COOKIE_SECURE=True`

---

## 4. Audit Trail Architecture

- Audit logs are permanently captured in the database via `core.services.log_audit`.
- All administrative lifecycle actions (user creation, editing, activation, deactivation, password reset) record:
  - Timestamp
  - Actor User ID & username
  - Target Model & Target ID
  - Originating IP Address
  - Reason / Context
- Sensitive payload redaction: Keys containing `password`, `token`, `secret`, or `auth` are replaced with `[REDACTED]` before writing to database.

