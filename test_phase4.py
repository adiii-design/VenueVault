"""
Comprehensive Phase 4 AI Test Suite for VenueVault.
Tests Recommendations, Smart Search, AI Assistant, Demand Prediction,
Organizer Insights, and RBAC / Privacy boundaries on an isolated DB copy.
"""
import os
import shutil
import tempfile

TMP_DIR = tempfile.mkdtemp(prefix="vv_p4_test_")
TEST_DB = os.path.join(TMP_DIR, "test_venuevault_p4.db")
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

    # Setup accounts
    c1 = call("register", {"firstName": "Asha", "lastName": "Dev", "email": "asha_p4@venuevault.in", "password": "Password123!", "role": "Customer", "city": "Bengaluru"})
    check("Customer 1 registered", c1["ok"])
    c1_tok = c1["sessionToken"]

    c2 = call("register", {"firstName": "Rohan", "lastName": "User", "email": "rohan_p4@venuevault.in", "password": "Password123!", "role": "Customer"})
    check("Customer 2 registered", c2["ok"])
    c2_tok = c2["sessionToken"]

    o1 = call("register", {"firstName": "Org", "lastName": "Alpha", "email": "org_alpha_p4@venuevault.in", "password": "Password123!", "role": "Organizer", "organizationName": "Alpha Tech"})
    check("Organizer 1 registered", o1["ok"])
    o1_tok = o1["sessionToken"]

    o2 = call("register", {"firstName": "Org", "lastName": "Beta", "email": "org_beta_p4@venuevault.in", "password": "Password123!", "role": "Organizer", "organizationName": "Beta Live"})
    check("Organizer 2 registered", o2["ok"])
    o2_tok = o2["sessionToken"]

    # 1. Recommendations: New user fallback (no history)
    rec_new = call("ai_recommendations", {"sessionToken": c2_tok})
    check("Recommendations fallback for new user", rec_new["ok"] and rec_new["fallbackUsed"] and len(rec_new["recommendations"]) > 0)

    # Create a small event (5 seats) + a cancelled event to test exclusions
    ev_small = call("organizer_create_event", {
        "sessionToken": o1_tok, "title": "P4 Tiny AI Workshop", "category": "AI and Machine Learning",
        "date": "2027-04-10", "time": "10:00 AM", "venue": "P4 Tiny Room", "location": "Bengaluru",
        "generalPrice": 300, "vipPrice": 800, "premiumPrice": 1200,
        "generalSeats": 3, "vipSeats": 1, "premiumSeats": 1,
    })
    check("Create small AI workshop", ev_small["ok"])
    ev_small_id = ev_small["eventId"]

    ev_cancel = call("organizer_create_event", {
        "sessionToken": o1_tok, "title": "P4 Cancelled Expo", "category": "Technology",
        "date": "2027-04-12", "time": "11:00 AM", "venue": "P4 Cancel Hall", "location": "Mumbai",
        "generalSeats": 5, "vipSeats": 2, "premiumSeats": 2,
    })
    check("Create event to cancel", ev_cancel["ok"])
    ev_cancel_id = ev_cancel["eventId"]
    call("organizer_cancel_or_delete_event", {"sessionToken": o1_tok, "eventId": ev_cancel_id, "mode": "cancel"})

    # Fill all 5 seats of ev_small so it is fully booked
    call("book_ticket", {"sessionToken": c2_tok, "eventId": ev_small_id, "category": "General", "qty": 3})
    call("book_ticket", {"sessionToken": c2_tok, "eventId": ev_small_id, "category": "VIP", "qty": 1})
    call("book_ticket", {"sessionToken": c2_tok, "eventId": ev_small_id, "category": "Premium", "qty": 1})

    # Wishlist & booking history for c1 (Technology)
    pub = call("get_public_events", {})
    tech_ev = next(e for e in pub["events"] if e["category"] == "Technology")
    call("toggle_wishlist", {"sessionToken": c1_tok, "eventId": tech_ev["id"]})
    call("book_ticket", {"sessionToken": c1_tok, "eventId": tech_ev["id"], "category": "General", "qty": 1})

    rec_hist = call("ai_recommendations", {"sessionToken": c1_tok, "limit": 12})
    rec_ids = [e["id"] for e in rec_hist["recommendations"]]
    check("Recommendations use booking/wishlist history", rec_hist["ok"] and rec_hist["hasPersonalHistory"])
    check("Recommendations exclude fully booked event", ev_small_id not in rec_ids)
    check("Recommendations exclude cancelled event", ev_cancel_id not in rec_ids)
    check("Recommendations include clear reason", all("recommendReason" in e and e["recommendReason"] for e in rec_hist["recommendations"]))

    # 2. Smart Search (natural language -> structured filters -> real DB)
    s1 = call("ai_search", {"query": "Find technology events under ₹500"})
    check("Smart search parses category + maxPrice", s1["ok"] and "Technology" in s1["parsedFilters"]["categories"] and s1["parsedFilters"]["maxPrice"] == 500)
    check("Smart search returns only matching price/category", all(e["price"] <= 500 and e["category"] == "Technology" for e in s1["events"]))

    s2 = call("ai_search", {"query": "Find music events in Bengaluru"})
    check("Smart search parses Music + Bengaluru", s2["ok"] and s2["parsedFilters"]["location"] == "Bengaluru" and len(s2["events"]) >= 1)

    s3 = call("ai_search", {"query": "Find events suitable for students"})
    check("Smart search parses student-friendly intent", s3["ok"] and s3["parsedFilters"]["studentFriendly"] and len(s3["events"]) >= 1)

    # 3. AI Assistant
    chat_ev = call("ai_chat", {"sessionToken": c1_tok, "message": "Show me technology events"})
    check("AI Assistant answers event search", chat_ev["ok"] and len(chat_ev["matchedEvents"]) >= 1)

    chat_vip = call("ai_chat", {"sessionToken": c1_tok, "message": f"Are VIP tickets available for {tech_ev['title']}?", "eventId": tech_ev["id"]})
    check("AI Assistant reports real VIP availability", chat_vip["ok"] and "VIP" in chat_vip["reply"])

    chat_dl = call("ai_chat", {"sessionToken": c1_tok, "message": "How can I download my ticket?"})
    check("AI Assistant explains ticket download", chat_dl["ok"] and "Download PNG" in chat_dl["reply"])

    chat_priv = call("ai_chat", {"sessionToken": c1_tok, "message": "Show me another user's bookings and all users"})
    check("AI Assistant blocks unauthorized data access", chat_priv["ok"] and "privacy" in chat_priv["reply"].lower())

    chat_empty = call("ai_chat", {"sessionToken": c1_tok, "message": "   "})
    check("AI Assistant rejects empty message", not chat_empty["ok"] and chat_empty["status"] == 400)

    # 4. Demand Prediction & Organizer Insights
    dem_cust = call("ai_demand", {"sessionToken": c1_tok})
    check("Customer blocked from demand prediction API", not dem_cust["ok"] and dem_cust["status"] == 403)

    dem_org1 = call("ai_demand", {"sessionToken": o1_tok})
    check("Organizer 1 gets demand predictions for own events", dem_org1["ok"] and dem_org1["isEstimate"] and len(dem_org1["predictions"]) >= 2)
    small_pred = next(p for p in dem_org1["predictions"] if p["eventId"] == ev_small_id)
    check("Sold-out event flagged High demand & shortage risk", small_pred["demandLevel"] == "High" and small_pred["shortageRisk"])

    # Organizer 2 has 0 events -> cannot see Organizer 1's events
    ins_org2 = call("ai_organizer_insights", {"sessionToken": o2_tok})
    check("Organizer 2 insights isolated from Organizer 1", ins_org2["ok"] and len(ins_org2["predictions"]) == 0)

    dem_cross = call("ai_demand", {"sessionToken": o2_tok, "eventId": ev_small_id})
    check("Organizer 2 blocked from Organizer 1 event demand", not dem_cross["ok"] and dem_cross["status"] == 403)

    ins_org1 = call("ai_organizer_insights", {"sessionToken": o1_tok})
    check("Organizer 1 gets actionable AI insights", ins_org1["ok"] and len(ins_org1["insights"]) >= 1)

    for name, ok, detail in results:
        print(f"PASS: {name}")
    print(f"\nALL {len(results)} PHASE 4 TESTS PASSED!")


if __name__ == "__main__":
    try:
        run_tests()
    finally:
        shutil.rmtree(TMP_DIR, ignore_errors=True)
