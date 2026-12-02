"""
Phase 6 Final End-to-End Quality Check (Module 21 + 1-Seat Race Condition).
Tests the complete lifecycle:
  REGISTER/LOGIN -> DISCOVER -> SEARCH/FILTER -> VIEW -> RECOMMEND SEATS ->
  BOOK -> QR TICKET -> ORGANIZER SCAN -> CHECK-IN -> ANALYTICS ->
  WAITLIST PROMOTION -> ADMIN MONITORING + 1-SEAT RACE TEST.
"""
import os
import shutil
import tempfile
import threading

TMP_DIR = tempfile.mkdtemp(prefix="vv_p6_e2e_")
TEST_DB = os.path.join(TMP_DIR, "test_venuevault_p6.db")
shutil.copy2("venuevault.db", TEST_DB)
os.environ["VENUEVAULT_DB_PATH"] = TEST_DB

import db_bridge  # noqa: E402

db_bridge.init_database()


def call(action, data=None):
    return db_bridge.handle_action(action, data or {})


def run_e2e():
    steps = []

    def check(name, cond, detail=""):
        steps.append((name, bool(cond), detail))
        if not cond:
            raise AssertionError(f"FAILED: {name} -> {detail}")

    # 1. Register Customer, Organizer, and Admin
    cust = call("register", {"firstName": "E2E", "lastName": "Buyer", "email": "e2e_buyer@venuevault.in", "password": "Password123!", "role": "Customer"})
    cust2 = call("register", {"firstName": "E2E", "lastName": "Waiter", "email": "e2e_waiter@venuevault.in", "password": "Password123!", "role": "Customer"})
    org = call("register", {"firstName": "E2E", "lastName": "Org", "email": "e2e_org@venuevault.in", "password": "Password123!", "role": "Organizer", "organizationName": "E2E Live"})
    check("1. Register Customer & Organizer", cust["ok"] and cust2["ok"] and org["ok"])
    c1_tok, c2_tok, org_tok = cust["sessionToken"], cust2["sessionToken"], org["sessionToken"]

    conn = db_bridge.get_conn()
    conn.execute(
        "INSERT OR IGNORE INTO Users (first_name, last_name, email, password_hash, role, is_active, is_verified) VALUES ('E2E','Admin','e2e_admin@venuevault.in',?,'Admin',1,1)",
        (db_bridge.hash_password("AdminPass123!"),),
    )
    conn.commit()
    conn.close()
    adm = call("login", {"email": "e2e_admin@venuevault.in", "password": "AdminPass123!"})
    check("2. Admin Login", adm["ok"])
    adm_tok = adm["sessionToken"]

    # 2. Organizer creates event
    ev = call("organizer_create_event", {
        "sessionToken": org_tok, "title": "E2E Hackathon Finale", "category": "Coding and Hackathons",
        "date": "2027-06-01", "time": "09:00 AM", "venue": "E2E Dome", "location": "Bengaluru",
        "generalPrice": 350, "vipPrice": 900, "premiumPrice": 1500,
        "generalSeats": 4, "vipSeats": 1, "premiumSeats": 1,
    })
    check("3. Organizer Creates Event", ev["ok"])
    ev_id = ev["eventId"]

    # 3. Discover, Search/Filter, View Event
    pub = call("get_public_events", {"filters": {"category": "Coding and Hackathons", "location": "Bengaluru"}})
    check("4. Discover & Filter Event", pub["ok"] and any(e["id"] == ev_id for e in pub["events"]))
    det = call("get_event_detail", {"eventId": ev_id, "sessionToken": c1_tok})
    check("5. View Event Details", det["ok"] and det["event"]["id"] == ev_id)

    # 4. Recommend Seats (2 adjacent General) & Book
    rec = call("recommend_seats", {"sessionToken": c1_tok, "eventId": ev_id, "category": "General", "qty": 2, "preferAdjacent": True})
    check("6. Greedy Seat Recommendation", rec["ok"] and rec["found"] and len(rec["recommendedSeats"]) == 2)

    bk = call("book_ticket", {"sessionToken": c1_tok, "eventId": ev_id, "category": "General", "manualSeats": rec["recommendedSeats"]})
    check("7. Book Recommended Seats", bk["ok"] and not bk.get("waitlisted"))
    bk_id = bk["bookingId"]

    # 5. View QR Ticket Payload
    st = call("get_state", {"sessionToken": c1_tok, "eventId": ev_id})
    my_bk = [b for b in st["state"]["bookings"] if b["id"] == bk_id][0]
    qr_payload = my_bk["tickets"][0]["qrPayload"]
    check("8. QR Ticket Generated", qr_payload.startswith("VVQR|"))

    # 6. Organizer Scans QR -> Check-In -> Duplicate Rejected
    scan1 = call("verify_ticket", {"sessionToken": org_tok, "qrPayload": qr_payload, "eventId": ev_id})
    scan2 = call("verify_ticket", {"sessionToken": org_tok, "qrPayload": qr_payload, "eventId": ev_id})
    check("9. QR Scan Check-In & Duplicate Rejected", scan1["ok"] and not scan2["ok"] and scan2.get("code") == "ALREADY_USED")

    # 7. Organizer Analytics Updated
    an = call("organizer_event_analytics", {"sessionToken": org_tok, "eventId": ev_id})
    check("10. Organizer Analytics Updated", an["ok"] and an["analytics"]["checkinCount"] == 1 and an["analytics"]["ticketsSold"] == 2)

    # 8. Last-Seat Race Condition Test (1 VIP seat remaining, 2 users book simultaneously)
    race_res = []
    barrier = threading.Barrier(2)

    def race_worker(tok):
        barrier.wait()
        race_res.append(call("book_ticket", {"sessionToken": tok, "eventId": ev_id, "category": "VIP", "qty": 1, "autoWaitlist": True}))

    t1 = threading.Thread(target=race_worker, args=(c1_tok,))
    t2 = threading.Thread(target=race_worker, args=(c2_tok,))
    t1.start(); t2.start(); t1.join(); t2.join()
    confirmed_race = [r for r in race_res if r["ok"] and not r.get("waitlisted")]
    waitlisted_race = [r for r in race_res if r["ok"] and r.get("waitlisted")]
    check("11. 1-Seat Simultaneous Race: 1 Confirmed, 1 Waitlisted", len(confirmed_race) == 1 and len(waitlisted_race) == 1, str(race_res))

    # 9. Cancel Confirmed VIP Booking -> Auto-Promotes Waitlisted User
    vip_bk_id = confirmed_race[0]["bookingId"]
    canc = call("cancel_booking", {"sessionToken": c1_tok if confirmed_race[0] else c2_tok, "id": vip_bk_id})
    if not canc["ok"]:
        canc = call("cancel_booking", {"sessionToken": c2_tok, "id": vip_bk_id})
    check("12. Cancel VIP Booking -> Waitlist Auto-Promoted", canc["ok"] and len(canc.get("promoted", [])) == 1)

    # 10. Admin Monitoring
    adm_dash = call("admin_dashboard", {"sessionToken": adm_tok})
    check("13. Admin Platform Monitoring", adm_dash["ok"] and adm_dash["overview"]["totalCheckins"] >= 1)

    for name, ok, _ in steps:
        print(f"PASS: {name}")
    print(f"\nALL {len(steps)} PHASE 6 E2E CHECKS PASSED!")


if __name__ == "__main__":
    try:
        run_e2e()
    finally:
        shutil.rmtree(TMP_DIR, ignore_errors=True)
