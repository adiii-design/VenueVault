"""
VenueVault — Stage 2.1 Security Test Suite
Tests Authentication, Session Fixation, CSRF, RBAC, Privilege Escalation,
SQL Injection, Invalid Input, Malicious File Upload, QR Forgery/Reuse, and Booking Auth.
"""
import base64
import http.cookiejar
import json
import os
import shutil
import subprocess
import tempfile
import time
import urllib.error
import urllib.request

tmp = tempfile.mkdtemp(prefix="vv_sec_test_")
db = os.path.join(tmp, "sec.db")
shutil.copy2("venuevault.db", db)
import db_bridge as _dbb  # noqa: E402
_conn = _dbb.sqlite3.connect(db)
_conn.execute("UPDATE Users SET password_hash = ? WHERE lower(email) = 'organizer@venuevault.in'", (_dbb.hash_password("SecOrgTest123!"),))
_conn.commit()
_conn.close()
env = os.environ.copy()
env["PORT"] = "3006"
env["HOST"] = "127.0.0.1"
env["VENUEVAULT_DB_PATH"] = db
env["VENUEVAULT_QR_SECRET"] = "test-security-qr-secret-key-2026"

srv = subprocess.Popen(["node", "server.js"], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)

try:
    for _ in range(25):
        try:
            urllib.request.urlopen("http://127.0.0.1:3006/api/health", timeout=1)
            break
        except Exception:
            time.sleep(0.25)

    def make_client():
        cj = http.cookiejar.CookieJar()
        return cj, urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))

    def req(opener, cj, method, path, body=None, send_csrf=True, extra_headers=None):
        data = json.dumps(body).encode() if body is not None else None
        headers = {"Content-Type": "application/json"} if data else {}
        if send_csrf and method != "GET":
            for c in cj:
                if c.name == "vv_csrf" and c.value:
                    headers["X-CSRF-Token"] = c.value
        if extra_headers:
            headers.update(extra_headers)
        r = urllib.request.Request("http://127.0.0.1:3006" + path, data=data, headers=headers, method=method)
        try:
            with opener.open(r, timeout=10) as resp:
                return resp.status, dict(resp.headers), json.loads(resp.read().decode())
        except urllib.error.HTTPError as e:
            return e.code, dict(e.headers), json.loads(e.read().decode())

    results = []
    def chk(name, cond, detail=""):
        results.append((name, bool(cond), detail))
        if not cond:
            raise AssertionError(f"SECURITY TEST FAILED: {name} -> {detail}")

    # 1. Security Headers & Dotfile blocking
    with urllib.request.urlopen("http://127.0.0.1:3006/", timeout=5) as resp:
        hdrs = {k.lower(): v for k, v in resp.headers.items()}
        chk("CSP header present", "content-security-policy" in hdrs)
        chk("X-Frame-Options SAMEORIGIN", hdrs.get("x-frame-options") == "SAMEORIGIN")
        chk("X-Content-Type-Options nosniff", hdrs.get("x-content-type-options") == "nosniff")

    # 2. Authentication failures & privilege escalation
    cj1, op1 = make_client()
    st, _, r = req(op1, cj1, "POST", "/api/auth/login", {"email": "admin@venuevault.in", "password": "WrongPassword!"})
    chk("Wrong password rejected (401)", st == 401 and not r["ok"])

    st, _, r = req(op1, cj1, "POST", "/api/auth/register", {
        "firstName": "Evil", "lastName": "User", "email": "evil@venuevault.in",
        "password": "Password123!", "role": "Admin"
    })
    chk("Self-register as Admin blocked (403)", st == 403 and not r["ok"])

    st, _, r = req(op1, cj1, "POST", "/api/auth/register", {
        "firstName": "Weak", "lastName": "Pass", "email": "weak@venuevault.in",
        "password": "123", "role": "Customer"
    })
    chk("Weak password rejected (400)", st == 400 and not r["ok"])

    # 3. SQL injection attempts
    st, _, r = req(op1, cj1, "POST", "/api/auth/login", {"email": "' OR '1'='1", "password": "' OR '1'='1"})
    chk("SQLi on login rejected (400/401)", st in (400, 401) and not r["ok"])

    # 4. Valid Customer A & Customer B + Session Fixation test
    st, _, r = req(op1, cj1, "POST", "/api/auth/register", {
        "firstName": "Cust", "lastName": "A", "email": "sec_a@venuevault.in",
        "password": "Password123!", "role": "Customer"
    })
    chk("Customer A registered", st == 201 and r["ok"])
    old_sess = next(c.value for c in cj1 if c.name == "vv_session")

    # Re-login on same cookie jar -> old session token must be invalidated (session fixation prevention)
    st, _, r = req(op1, cj1, "POST", "/api/auth/login", {"email": "sec_a@venuevault.in", "password": "Password123!"})
    new_sess = next(c.value for c in cj1 if c.name == "vv_session")
    chk("Session rotated on login", old_sess != new_sess)

    cj_fix, op_fix = make_client()
    st, _, r = req(op_fix, cj_fix, "GET", "/api/state", extra_headers={"Cookie": f"vv_session={old_sess}"})
    chk("Pre-login session token invalidated (401)", st == 401)

    # 5. CSRF protection: mutating request without X-CSRF-Token rejected (403)
    st, _, pub = req(op1, cj1, "GET", "/api/public/events")
    ev_id = pub["events"][0]["id"]
    st, _, r = req(op1, cj1, "POST", "/api/bookings", {"eventId": ev_id, "category": "General", "qty": 1}, send_csrf=False)
    chk("Missing X-CSRF-Token blocked (403)", st == 403)

    st, _, r = req(op1, cj1, "POST", "/api/bookings", {"eventId": ev_id, "category": "General", "qty": 1}, extra_headers={"Origin": "https://evil.example.com"})
    chk("Cross-origin POST blocked (403)", st == 403)

    # 6. Invalid input & Booking authorization
    st, _, r = req(op1, cj1, "POST", "/api/bookings", {"eventId": ev_id, "category": "General", "qty": 99})
    chk("Excessive qty (>10) rejected (400)", st == 400)

    st, _, bk_a = req(op1, cj1, "POST", "/api/bookings", {"eventId": ev_id, "category": "General", "qty": 1})
    chk("Customer A valid booking succeeds", st == 201 and bk_a["ok"])
    bk_a_id = bk_a["bookingId"]
    qr_a = bk_a["state"]["bookings"][0]["tickets"][0]["qrPayload"]

    cj2, op2 = make_client()
    req(op2, cj2, "POST", "/api/auth/register", {
        "firstName": "Cust", "lastName": "B", "email": "sec_b@venuevault.in",
        "password": "Password123!", "role": "Customer"
    })
    st, _, r = req(op2, cj2, "POST", f"/api/bookings/{bk_a_id}/cancel")
    chk("Customer B cannot cancel Customer A booking (403)", st == 403)
    st, _, r = req(op2, cj2, "GET", f"/api/bookings/{bk_a_id}")
    chk("Customer B cannot view Customer A booking (403)", st == 403)

    # 7. RBAC: Customer blocked from Organizer & Admin endpoints
    st, _, r = req(op1, cj1, "GET", "/api/organizer/dashboard")
    chk("Customer blocked from Organizer dashboard (403)", st == 403)
    st, _, r = req(op1, cj1, "GET", "/api/admin/dashboard")
    chk("Customer blocked from Admin dashboard (403)", st == 403)

    # 8. Malicious file upload (HTML disguised as PNG)
    cj_o, op_o = make_client()
    st, _, r = req(op_o, cj_o, "POST", "/api/auth/login", {"email": "organizer@venuevault.in", "password": "SecOrgTest123!"})
    chk("Organizer login succeeds", st == 200 and r["ok"])

    fake_png = "data:image/png;base64," + base64.b64encode(b"<script>alert(1)</script>").decode()
    st, _, r = req(op_o, cj_o, "POST", "/api/organizer/upload-poster", {"dataUrl": fake_png})
    chk("Malicious disguised PNG upload rejected (400)", st == 400)

    # 9. Forged QR & Duplicate verification
    st, _, r = req(op_o, cj_o, "POST", "/api/tickets/verify", {"qrPayload": "VVQR|VV-T-1-1|forged_token_123", "eventId": ev_id})
    chk("Forged QR rejected (404)", st == 404)

    st, _, r = req(op_o, cj_o, "POST", "/api/tickets/verify", {"qrPayload": qr_a, "eventId": ev_id})
    chk("Valid QR check-in succeeds (200)", st == 200 and r["ok"])

    st, _, r = req(op_o, cj_o, "POST", "/api/tickets/verify", {"qrPayload": qr_a, "eventId": ev_id})
    chk("Duplicate QR check-in rejected (409)", st == 409)

    # 10. Logout invalidates session
    st, _, r = req(op1, cj1, "POST", "/api/auth/logout")
    chk("Logout succeeds", st == 200 and r["ok"])
    st, _, r = req(op1, cj1, "GET", "/api/state")
    chk("Session invalid after logout (401)", st == 401)

    for name, ok, _ in results:
        print("PASS:", name)
    print(f"\nALL {len(results)} SECURITY TESTS PASSED!")
finally:
    srv.terminate()
    srv.communicate(timeout=5)
    shutil.rmtree(tmp, ignore_errors=True)
