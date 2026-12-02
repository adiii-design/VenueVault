"""
Comprehensive Phase 3 + Phase 1/2 Regression Test Suite for VenueVault.
Runs against an isolated temporary SQLite database copy.
"""
import os
import shutil
import sqlite3
import tempfile
import threading

TMP_DIR = tempfile.mkdtemp(prefix="vv_p3_test_")
TEST_DB = os.path.join(TMP_DIR, "test_venuevault.db")
shutil.copy2("venuevault.db", TEST_DB)
os.environ["VENUEVAULT_DB_PATH"] = TEST_DB

import db_bridge  # noqa: E402

db_bridge.init_database()


def call(action, data=None):
    return db_bridge.handle_action(action, data or {})


def run_tests():
    results = []

    def check(name, cond, detail=""):
        results.append((name, bool(cond), detail))
        if not cond:
            raise AssertionError(f"FAILED: {name} -> {detail}")

    # 1. Regression: Public events discovery
    pub = call("get_public_events", {})
    check("Public event discovery", pub["ok"] and len(pub["events"]) >= 6, f"count={len(pub.get('events', []))}")

    # Ensure public API never exposes qr_token or qr_token_hash
    check("Public API exposes no QR tokens", "qrToken" not in str(pub) and "qr_token" not in str(pub))

    # 2. Regression: Existing logins (Customer, Organizer, Admin)
    cust_login = call("login", {"email": "aditi@venuevault.in", "password": "User@2026!"})
    if not cust_login["ok"]:
        # Register a fresh test customer if seeded password differs
        cust_login = call("register", {
            "firstName": "Test", "lastName": "Customer",
            "email": "testcust_p3@venuevault.in", "password": "Password123!", "role": "Customer"
        })
    check("Customer login/session", cust_login["ok"], cust_login.get("error", ""))
    cust_tok = cust_login["sessionToken"]

    org_reg = call("register", {
        "firstName": "Org", "lastName": "One",
        "email": "org1_p3@venuevault.in", "password": "Password123!",
        "role": "Organizer", "organizationName": "Org One Events"
    })
    check("Organizer 1 registration", org_reg["ok"], org_reg.get("error", ""))
    org1_tok = org_reg["sessionToken"]

    org2_reg = call("register", {
        "firstName": "Org", "lastName": "Two",
        "email": "org2_p3@venuevault.in", "password": "Password123!",
        "role": "Organizer", "organizationName": "Org Two Events"
    })
    check("Organizer 2 registration", org2_reg["ok"], org2_reg.get("error", ""))
    org2_tok = org2_reg["sessionToken"]

    # Create a dev Admin user directly if needed to test Admin APIs
    conn = db_bridge.get_conn()
    conn.execute(
        "INSERT OR IGNORE INTO Users (first_name, last_name, email, password_hash, role, is_active, is_verified) VALUES ('Test','Admin','admin_p3@venuevault.in',?,'Admin',1,1)",
        (db_bridge.hash_password("AdminPass123!"),),
    )
    conn.commit()
    conn.close()
    adm_login = call("login", {"email": "admin_p3@venuevault.in", "password": "AdminPass123!"})
    check("Admin login", adm_login["ok"], adm_login.get("error", ""))
    adm_tok = adm_login["sessionToken"]

    # 3. Organizer tests: create event, edit own event, cannot edit other's event
    ev_create = call("organizer_create_event", {
        "sessionToken": org1_tok,
        "title": "Phase 3 Test Summit",
        "category": "Technology",
        "date": "2027-03-15",
        "time": "10:00 AM",
        "venue": "Test Hall P3",
        "location": "Bengaluru",
        "generalPrice": 400,
        "vipPrice": 1200,
        "premiumPrice": 2000,
        "generalSeats": 5,
        "vipSeats": 3,
        "premiumSeats": 2,
    })
    check("Organizer creates event", ev_create["ok"] and ev_create.get("eventId"), ev_create.get("error", ""))
    ev1_id = ev_create["eventId"]

    ev2_create = call("organizer_create_event", {
        "sessionToken": org2_tok,
        "title": "Org 2 Private Concert",
        "category": "Music and Concerts",
        "date": "2027-03-20",
        "time": "07:00 PM",
        "venue": "Org2 Arena",
        "location": "Mumbai",
        "generalSeats": 5, "vipSeats": 2, "premiumSeats": 2,
    })
    check("Organizer 2 creates event", ev2_create["ok"])
    ev2_id = ev2_create["eventId"]

    ev_edit_ok = call("organizer_update_event", {"sessionToken": org1_tok, "eventId": ev1_id, "generalPrice": 450})
    check("Organizer edits own event", ev_edit_ok["ok"])

    ev_edit_forbidden = call("organizer_update_event", {"sessionToken": org2_tok, "eventId": ev1_id, "title": "Hacked"})
    check("Organizer cannot edit another organizer's event", not ev_edit_forbidden["ok"] and ev_edit_forbidden.get("status") == 403)

    # 4. Customer RBAC: cannot access organizer or admin APIs
    cust_org_dash = call("organizer_dashboard", {"sessionToken": cust_tok})
    check("Customer blocked from organizer API", not cust_org_dash["ok"] and cust_org_dash.get("status") == 403)

    cust_adm_dash = call("admin_dashboard", {"sessionToken": cust_tok})
    check("Customer blocked from admin API", not cust_adm_dash["ok"] and cust_adm_dash.get("status") == 403)

    org_adm_dash = call("admin_dashboard", {"sessionToken": org1_tok})
    check("Organizer blocked from admin API", not org_adm_dash["ok"] and org_adm_dash.get("status") == 403)

    # 5. Booking & QR Ticket generation + hash storage check
    bk1 = call("book_ticket", {"sessionToken": cust_tok, "eventId": ev1_id, "category": "General", "qty": 2})
    check("Customer books 2 General tickets", bk1["ok"] and not bk1.get("waitlisted"), bk1.get("error", ""))
    bk1_id = bk1["bookingId"]

    cust_state = call("get_state", {"sessionToken": cust_tok, "eventId": ev1_id})
    my_bk = [b for b in cust_state["state"]["bookings"] if b["id"] == bk1_id][0]
    check("2 unique tickets generated for booking", len(my_bk["tickets"]) == 2)
    tk1 = my_bk["tickets"][0]
    tk2 = my_bk["tickets"][1]
    check("Each ticket has unique qrPayload", tk1["qrPayload"] != tk2["qrPayload"] and tk1["qrPayload"].startswith("VVQR|"))
    check("QR payload contains no customer email or payment info", "testcust" not in tk1["qrPayload"] and "INR" not in tk1["qrPayload"])

    # Verify DB stores SHA-256 hash, not plaintext token
    conn = db_bridge.get_conn()
    db_tk = conn.execute("SELECT qr_token, qr_token_hash FROM Tickets WHERE ticket_code = ?", (tk1["ticketCode"],)).fetchone()
    conn.close()
    raw_tok = tk1["qrPayload"].split("|", 2)[2]
    check("DB stores SHA-256 hash of token (not plaintext)", db_tk["qr_token_hash"] == db_bridge.hash_qr_token(raw_tok) and db_tk["qr_token"] != raw_tok)

    # 6. QR Verification tests
    # 6a. Wrong event rejected
    v_wrong_ev = call("verify_ticket", {"sessionToken": org1_tok, "qrPayload": tk1["qrPayload"], "eventId": ev2_id})
    check("Wrong-event QR rejected", not v_wrong_ev["ok"] and v_wrong_ev.get("code") == "WRONG_EVENT")

    # 6b. Unauthorized organizer rejected
    v_unauth_org = call("verify_ticket", {"sessionToken": org2_tok, "qrPayload": tk1["qrPayload"]})
    check("Unauthorized organizer cannot scan ticket", not v_unauth_org["ok"] and v_unauth_org.get("status") == 403)

    # 6c. Invalid QR rejected
    v_invalid = call("verify_ticket", {"sessionToken": org1_tok, "qrPayload": "VVQR|VV-T-999-9|badtoken"})
    check("Invalid QR rejected", not v_invalid["ok"] and v_invalid.get("code") == "INVALID_TICKET")

    # 6d. Simultaneous duplicate scan: only 1 can succeed!
    scan_results = []
    barrier = threading.Barrier(2)

    def scan_worker():
        barrier.wait()
        r = call("verify_ticket", {"sessionToken": org1_tok, "qrPayload": tk1["qrPayload"], "eventId": ev1_id})
        scan_results.append(r)

    t_a = threading.Thread(target=scan_worker)
    t_b = threading.Thread(target=scan_worker)
    t_a.start(); t_b.start()
    t_a.join(); t_b.join()
    ok_cnt = sum(1 for r in scan_results if r["ok"])
    fail_cnt = sum(1 for r in scan_results if not r["ok"])
    check("Simultaneous duplicate scans: exactly 1 succeeds, 1 rejected", ok_cnt == 1 and fail_cnt == 1, f"ok={ok_cnt}, fail={fail_cnt}")

    # 6e. Already-used ticket rejected
    v_reuse = call("verify_ticket", {"sessionToken": org1_tok, "qrPayload": tk1["qrPayload"], "eventId": ev1_id})
    check("Already-used ticket rejected", not v_reuse["ok"] and v_reuse.get("code") == "ALREADY_USED")

    # 6f. Manual ticket-ID verification backup works on tk2
    v_manual = call("verify_ticket", {"sessionToken": org1_tok, "ticketCode": tk2["ticketCode"], "eventId": ev1_id, "method": "manual"})
    check("Manual ticket-ID verification succeeds", v_manual["ok"] and v_manual["verification"]["status"] == "Used")

    # 7. Cancelled ticket rejected + waitlist regression
    bk2 = call("book_ticket", {"sessionToken": cust_tok, "eventId": ev1_id, "category": "Premium", "qty": 2})
    check("Customer books 2 Premium seats (fills Premium)", bk2["ok"])
    cust_state2 = call("get_state", {"sessionToken": cust_tok, "eventId": ev1_id})
    prem_bk = [b for b in cust_state2["state"]["bookings"] if b["id"] == bk2["bookingId"]][0]
    prem_qr = prem_bk["tickets"][0]["qrPayload"]

    # Join waitlist for Premium
    w_res = call("join_queue", {"sessionToken": cust_tok, "eventId": ev1_id, "category": "Premium", "qty": 1})
    check("Customer joins Premium waitlist", w_res["ok"])

    # Cancel bk2 -> cancels tickets & auto-promotes waitlist!
    c_res = call("cancel_booking", {"sessionToken": cust_tok, "id": bk2["bookingId"]})
    check("Booking cancellation + waitlist auto-promotion", c_res["ok"] and len(c_res.get("promoted", [])) == 1)

    v_cancelled = call("verify_ticket", {"sessionToken": org1_tok, "qrPayload": prem_qr, "eventId": ev1_id})
    check("Cancelled ticket rejected at scanner", not v_cancelled["ok"] and v_cancelled.get("code") == "CANCELLED")

    # 8. Organizer analytics & bookings match DB
    org_bk = call("organizer_bookings", {"sessionToken": org1_tok, "eventId": ev1_id})
    check("Organizer views bookings", org_bk["ok"] and len(org_bk["bookings"]) >= 2)

    org_an = call("organizer_event_analytics", {"sessionToken": org1_tok, "eventId": ev1_id})
    check("Organizer analytics matches DB (2 check-ins)", org_an["ok"] and org_an["analytics"]["checkinCount"] == 2)

    # 9. Admin dashboard, users, events
    adm_dash = call("admin_dashboard", {"sessionToken": adm_tok})
    check("Admin dashboard overview & reports", adm_dash["ok"] and adm_dash["overview"]["totalCheckins"] >= 2)

    adm_users = call("admin_users", {"sessionToken": adm_tok})
    check("Admin lists users", adm_users["ok"] and len(adm_users["users"]) >= 4)

    adm_ev = call("admin_update_event_status", {"sessionToken": adm_tok, "eventId": ev2_id, "decision": "suspended", "reason": "Test suspension"})
    check("Admin suspends event", adm_ev["ok"])

    # Suspended event cannot be booked
    bk_susp = call("book_ticket", {"sessionToken": cust_tok, "eventId": ev2_id, "category": "General", "qty": 1})
    check("Suspended event blocked from booking", not bk_susp["ok"])

    for name, ok, detail in results:
        print(f"PASS: {name}")
    print(f"\nALL {len(results)} TESTS PASSED!")


if __name__ == "__main__":
    try:
        run_tests()
    finally:
        shutil.rmtree(TMP_DIR, ignore_errors=True)
