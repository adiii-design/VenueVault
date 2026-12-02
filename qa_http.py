import http.cookiejar
import json
import os
import shutil
import subprocess
import tempfile
import time
import urllib.error
import urllib.request

tmp = tempfile.mkdtemp(prefix="vv_http_qa_")
db = os.path.join(tmp, "qa.db")
shutil.copy2("venuevault.db", db)
import db_bridge as _dbb  # noqa: E402
_conn = _dbb.sqlite3.connect(db)
_conn.execute("UPDATE Users SET password_hash = ? WHERE lower(email) = 'organizer@venuevault.in'", (_dbb.hash_password("QaOrgPass123!"),))
_conn.execute("UPDATE Users SET password_hash = ? WHERE lower(email) = 'admin@venuevault.in'", (_dbb.hash_password("QaAdminPass123!"),))
_conn.commit()
_conn.close()
env = os.environ.copy()
env["PORT"] = "3005"
env["HOST"] = "127.0.0.1"
env["VENUEVAULT_DB_PATH"] = db
env["VENUEVAULT_QR_SECRET"] = "test-http-qa-qr-secret-2026"

srv = subprocess.Popen(["node", "server.js"], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
try:
    for _ in range(25):
        try:
            urllib.request.urlopen("http://127.0.0.1:3005/api/health", timeout=1)
            break
        except Exception:
            time.sleep(0.25)

    def req(opener, cj, method, path, body=None):
        data = json.dumps(body).encode() if body is not None else None
        headers = {"Content-Type": "application/json"} if data else {}
        if method != "GET":
            for c in cj:
                if c.name == "vv_csrf" and c.value:
                    headers["X-CSRF-Token"] = c.value
        r = urllib.request.Request("http://127.0.0.1:3005" + path, data=data, headers=headers, method=method)
        try:
            with opener.open(r, timeout=10) as resp:
                return resp.status, json.loads(resp.read().decode())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read().decode())

    def get_raw(path):
        try:
            with urllib.request.urlopen("http://127.0.0.1:3005" + path, timeout=5) as resp:
                return resp.status, len(resp.read())
        except urllib.error.HTTPError as e:
            return e.code, 0

    checks = []
    def chk(name, cond, detail=""):
        checks.append((name, bool(cond), detail))
        if not cond:
            raise AssertionError(f"{name}: {detail}")

    # Static assets & security blocks
    for p in ("/", "/app.js", "/qr_util.js", "/phase3_ui.js", "/phase4_ai.js", "/dsa_lab.js", "/style.css"):
        st, ln = get_raw(p)
        chk(f"GET {p}", st == 200 and ln > 100, f"status={st}")
    for p in ("/.env", "/.git/HEAD", "/server.js", "/venuevault.db", "/db_bridge.py"):
        st, _ = get_raw(p)
        chk(f"Blocked {p} (403)", st == 403, f"status={st}")

    # Customer cookie session flow
    cj_c = http.cookiejar.CookieJar()
    op_c = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj_c))
    st, r = req(op_c, "POST", "/api/auth/register", {
        "firstName": "HTTP", "lastName": "Cust",
        "email": "http_cust@venuevault.in", "password": "Password123!", "role": "Customer"
    })
    chk("HTTP Customer Register", st == 201 and r["ok"], f"st={st} r={r}")
    st, r = req(op_c, "GET", "/api/ai/recommendations")
    chk("HTTP AI Recommendations", st == 200 and r["ok"] and len(r["recommendations"]) > 0)
    st, r = req(op_c, "POST", "/api/ai/search", {"query": "Find technology events under 500"})
    chk("HTTP AI Smart Search", st == 200 and r["ok"])
    st, r = req(op_c, "POST", "/api/ai/chat", {"message": "How can I download my ticket?"})
    chk("HTTP AI Chat", st == 200 and r["ok"])
    st, r = req(op_c, "GET", "/api/dsa/benchmark?n=100")
    chk("HTTP DSA Benchmark", st == 200 and r["ok"] and len(r["benchmarks"]) >= 6)
    st, r = req(op_c, "GET", "/api/organizer/dashboard")
    chk("HTTP Customer blocked from Organizer (403)", st == 403)
    st, r = req(op_c, "GET", "/api/admin/dashboard")
    chk("HTTP Customer blocked from Admin (403)", st == 403)

    # Book ticket & get QR
    st, pub = req(op_c, "GET", "/api/public/events")
    ev_id = pub["events"][0]["id"]
    st, bk = req(op_c, "POST", "/api/bookings", {"eventId": ev_id, "category": "General", "qty": 1})
    chk("HTTP Book Ticket", st == 201 and bk["ok"])
    qr_payload = bk["state"]["bookings"][0]["tickets"][0]["qrPayload"]
    chk("HTTP QR Payload returned to owner", qr_payload.startswith("VVQR|"))

    # Organizer cookie session flow
    cj_o = http.cookiejar.CookieJar()
    op_o = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj_o))
    st, r = req(op_o, cj_o, "POST", "/api/auth/login", {"email": "organizer@venuevault.in", "password": "QaOrgPass123!"})
    chk("HTTP Organizer Login", st == 200 and r["ok"])
    st, r = req(op_o, "GET", "/api/organizer/dashboard")
    chk("HTTP Organizer Dashboard", st == 200 and r["ok"])
    st, r = req(op_o, "POST", "/api/tickets/verify", {"qrPayload": qr_payload, "eventId": ev_id})
    chk("HTTP QR Verify Check-In", st == 200 and r["ok"])
    st, r = req(op_o, "POST", "/api/tickets/verify", {"qrPayload": qr_payload, "eventId": ev_id})
    chk("HTTP Duplicate QR Scan Rejected (409)", st == 409)
    st, r = req(op_o, "GET", "/api/ai/demand")
    chk("HTTP Organizer AI Demand", st == 200 and r["ok"])
    st, r = req(op_o, "GET", "/api/admin/dashboard")
    chk("HTTP Organizer blocked from Admin (403)", st == 403)

    # Admin cookie session flow
    cj_a = http.cookiejar.CookieJar()
    op_a = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj_a))
    st, r = req(op_a, cj_a, "POST", "/api/auth/login", {"email": "admin@venuevault.in", "password": "QaAdminPass123!"})
    chk("HTTP Admin Login", st == 200 and r["ok"])
    st, r = req(op_a, "GET", "/api/admin/dashboard")
    chk("HTTP Admin Dashboard", st == 200 and r["ok"])
    st, r = req(op_a, "GET", "/api/admin/users")
    chk("HTTP Admin Users", st == 200 and r["ok"])
    st, r = req(op_a, "GET", "/api/admin/events")
    chk("HTTP Admin Events", st == 200 and r["ok"])

    for name, ok, _ in checks:
        print("PASS:", name)
    print(f"\nALL {len(checks)} LIVE HTTP QA CHECKS PASSED!")
finally:
    srv.terminate()
    out, err = srv.communicate(timeout=5)
    if err.strip():
        print("SERVER STDERR:\n", err.strip())
    shutil.rmtree(tmp, ignore_errors=True)
