# VenueVault Security Architecture & Guidelines

## 1. Security Architecture
VenueVault enforces defense-in-depth across three layers:
1. **HTTP & Web Layer (`server.js`)**:
   - Security headers on all responses: `Content-Security-Policy`, `X-Content-Type-Options: nosniff`, `X-Frame-Options: SAMEORIGIN`, `Referrer-Policy: strict-origin-when-cross-origin`, and `Permissions-Policy`.
   - Double-submit CSRF protection (`vv_csrf` cookie + `X-CSRF-Token` header) + `Origin` allowlist check on all mutating API requests (`POST`, `PUT`, `PATCH`, `DELETE`).
   - IP-based rate limiting on `/api/auth/*` (30 req/min) and `/api/ai/*` (25 req/min).
   - Static file protection blocking all dotfiles (`.env`, `.git`), `.db`, `.bak`, `.py`, `.sql`, `.exe`, `.bat`, `.zip`, and `server.js` with `403 Forbidden`.
   - Production error masking (`NODE_ENV=production` returns generic `"Internal server error."` instead of internal messages).
2. **Application & Database Layer (`db_bridge.py`, `phase3_handlers.py`, `ai_engine.py`)**:
   - Parameterized SQLite queries (`?` placeholders) across all statements to prevent SQL injection.
   - `BEGIN IMMEDIATE` transactions for booking, cancellation, waitlist promotion, and atomic QR check-in (`WHERE status IN ('Active', 'Valid')`).
3. **File Uploads**:
   - Event poster uploads validate MIME prefix, `< 2 MB` size limit, **and binary magic bytes** (PNG, JPEG, WebP) before writing to `uploads/`.

## 2. Authentication Flow
- **Password Storage**: Salted `hashlib.scrypt` (`n=16384, r=8, p=1`, 16-byte random salt) verified with `hmac.compare_digest`. Plaintext passwords are never stored or returned.
- **Session Management**: 32-byte CSPRNG session tokens stored as SHA-256 hashes in `Sessions` with a 7-day expiration and `HttpOnly; SameSite=Lax` cookies (`Secure` when `NODE_ENV=production`).
- **Session Fixation Prevention**: Both `login` and `register` rotate the session token and delete any prior session token hash inside the same transaction.
- **Logout**: Deletes the session row from `Sessions` and clears `vv_session` and `vv_csrf` cookies.

## 3. Role-Based Access Control (RBAC)
- **Customer**: Discover events, book seats, view/download own QR passes, manage own wishlist/waitlist, cancel own eligible bookings. Blocked (`403`) from `/api/organizer/*`, `/api/admin/*`, `/api/ai/demand`, `/api/ai/organizer-insights`, and `/api/tickets/verify`. Self-registration is restricted to `Customer` or `Organizer` (attempting `role: "Admin"` returns `403`).
- **Organizer**: Manage only events owned by their `organizer_id`, view bookings/analytics/AI insights for own events, and verify QR tickets only for own events. Blocked (`403`) from cross-organizer events and `/api/admin/*`.
- **Admin**: Full platform user/organizer management, event moderation (`approved`/`rejected`/`suspended`/`reactivated`), and platform reports.

## 4. QR Ticket Security
- Unpredictable 24-byte `secrets.token_urlsafe` tokens are hashed with SHA-256 (`qr_token_hash`) before DB storage; raw tokens are never logged or exposed in public APIs.
- QR payloads (`VVQR|<ticket_code>|<raw_token>`) contain zero PII or payment data.
- Check-in uses an atomic conditional `UPDATE` + `UNIQUE(ticket_id)` constraint in `Checkins` to block simultaneous duplicate scans.

## 5. Environment Configuration
See `.env.example`:
- Set `NODE_ENV=production` in deployed environments.
- Set a strong random `VENUEVAULT_QR_SECRET` (do not rely on dev defaults).
- Set `GEMINI_API_KEY` only on the server (never in frontend JS).
- Never commit `.env` or `*.db` files (enforced by `.gitignore`).

## 6. Known Limitations
- Payments are simulated (`Sandbox Checkout (Simulated)`); no live payment gateway is connected.
- Rate limiting is in-memory per Node.js process (single-instance).
- This document describes implemented controls and does not represent a third-party security certification.

## 7. Security Testing Instructions
```powershell
python test_security.py
```
