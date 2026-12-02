"""
Comprehensive Phase 5 DSA, C Integration, and Application Test Suite.
"""
import os
import shutil
import tempfile
import threading

TMP_DIR = tempfile.mkdtemp(prefix="vv_p5_test_")
TEST_DB = os.path.join(TMP_DIR, "test_venuevault_p5.db")
shutil.copy2("venuevault.db", TEST_DB)
os.environ["VENUEVAULT_DB_PATH"] = TEST_DB

import db_bridge  # noqa: E402
import dsa_engine  # noqa: E402

db_bridge.init_database()


def call(action, data=None):
    return db_bridge.handle_action(action, data or {})


def run_tests():
    results = []

    def check(name, cond, detail=""):
        results.append((name, bool(cond), detail))
        if not cond:
            raise AssertionError(f"FAILED: {name} -> {detail}")

    # 1. Circular Queue unit tests (empty, full, wraparound, overflow, underflow)
    cq = dsa_engine.CircularSeatQueue(3)
    check("CQ empty on init", cq.is_empty() and cq.dequeue() is None)
    check("CQ enqueue 3 items", cq.enqueue(10) and cq.enqueue(20) and cq.enqueue(30) and cq.is_full())
    check("CQ overflow blocked", not cq.enqueue(40))
    check("CQ dequeue FIFO", cq.dequeue() == 10 and cq.dequeue() == 20)
    check("CQ wraparound enqueue", cq.enqueue(40) and cq.enqueue(50) and cq.is_full())
    check("CQ wraparound order", cq.to_list() == [30, 40, 50])
    cq.dequeue(); cq.dequeue(); cq.dequeue()
    check("CQ underflow after drain", cq.is_empty() and cq.dequeue() is None)

    # 2. Priority Queue unit tests (different priorities + FIFO on equal priorities)
    pq = dsa_engine.PriorityWaitQueue()
    pq.push("Alice", 0, arrival_id=1)
    pq.push("Bob", 2, arrival_id=2)
    pq.push("Carol", 0, arrival_id=3)
    pq.push("Dave", 1, arrival_id=4)
    order = [pq.pop(), pq.pop(), pq.pop(), pq.pop()]
    check("PQ priority DESC + FIFO tie-break", order == ["Bob", "Dave", "Alice", "Carol"], f"got={order}")

    # 3. Hash Map unit tests (insert, search, delete, collision, missing key)
    hm = dsa_engine.ChainedHashMap(initial_capacity=4)
    for i in range(10):
        hm.put(f"K-{i}", i * 100)
    check("HM insert & lookup", hm.get("K-5") == 500)
    check("HM missing key returns None", hm.get("MISSING") is None)
    check("HM delete existing key", hm.delete("K-5") and hm.get("K-5") is None)
    # Force collision in a 4-bucket map (no rehash test on fixed small map)
    hm_col = dsa_engine.ChainedHashMap(initial_capacity=4)
    hm_col.put("A", 1); hm_col.put("E", 2); hm_col.put("I", 3); hm_col.put("M", 4)
    check("HM handles collisions cleanly", hm_col.get("A") == 1 and hm_col.get("E") == 2 and hm_col.get("I") == 3)

    # 4. Sorting & Binary Search
    arr = [50, 10, 40, 20, 30]
    ms = dsa_engine.merge_sort(arr)
    qs = dsa_engine.quick_sort(arr)
    check("Merge Sort & Quick Sort", ms == [10, 20, 30, 40, 50] and qs == [10, 20, 30, 40, 50])
    check("Binary Search found", dsa_engine.binary_search_by_key(ms, 40) == 3)
    check("Binary Search missing", dsa_engine.binary_search_by_key(ms, 99) == -1)

    # 5. C Engine integration (ticket_queue.exe --eval)
    c_alloc = dsa_engine.c_eval_seat_alloc([11, 12, 13, 14], 2, capacity=50)
    check("C ticket_queue.exe ALLOC", c_alloc["ok"] and c_alloc["allocated"] == [11, 12] and "C" in c_alloc.get("engine", ""), str(c_alloc))
    c_wait = dsa_engine.c_eval_waitlist_promote([{"id": 1, "priority": 0, "qty": 2}, {"id": 2, "priority": 2, "qty": 2}], 2)
    check("C ticket_queue.exe WAITLIST", c_wait["ok"] and c_wait["promoted"][0]["id"] == 2, str(c_wait))

    # 6. End-to-End DB Integration: Seat Allocation, Greedy Recommendation, Waitlist & Concurrency
    u1 = call("register", {"firstName": "DSA", "lastName": "One", "email": "dsa1@venuevault.in", "password": "Password123!", "role": "Customer"})
    u2 = call("register", {"firstName": "DSA", "lastName": "Two", "email": "dsa2@venuevault.in", "password": "Password123!", "role": "Customer"})
    org = call("register", {"firstName": "DSA", "lastName": "Org", "email": "dsaorg@venuevault.in", "password": "Password123!", "role": "Organizer", "organizationName": "DSA Org"})
    u1_tok, u2_tok, org_tok = u1["sessionToken"], u2["sessionToken"], org["sessionToken"]

    ev = call("organizer_create_event", {
        "sessionToken": org_tok, "title": "DSA Concurrency Summit", "category": "Technology",
        "date": "2027-05-01", "time": "10:00 AM", "venue": "DSA Hall", "location": "Pune",
        "generalSeats": 4, "vipSeats": 2, "premiumSeats": 2,
    })
    ev_id = ev["eventId"]

    # Greedy recommendation: 3 adjacent General seats
    rec3 = call("recommend_seats", {"sessionToken": u1_tok, "eventId": ev_id, "category": "General", "qty": 3, "preferAdjacent": True})
    check("Greedy recommends 3 adjacent seats", rec3["ok"] and rec3["found"] and len(rec3["recommendedSeats"]) == 3)

    # Concurrent booking attempts for the last 2 VIP seats
    vip_res = []
    barrier = threading.Barrier(2)

    def book_vip(tok):
        barrier.wait()
        vip_res.append(call("book_ticket", {"sessionToken": tok, "eventId": ev_id, "category": "VIP", "qty": 2, "autoWaitlist": False}))

    t1 = threading.Thread(target=book_vip, args=(u1_tok,))
    t2 = threading.Thread(target=book_vip, args=(u2_tok,))
    t1.start(); t2.start(); t1.join(); t2.join()
    ok_vip = sum(1 for r in vip_res if r["ok"])
    check("Concurrent VIP booking: exactly 1 succeeds", ok_vip == 1, str(vip_res))

    # 7. Measured Performance Benchmarks
    bench = call("dsa_benchmark", {"n": 200})
    check("DSA benchmark returns measured timings", bench["ok"] and bench["measured"] and len(bench["benchmarks"]) >= 6)

    for name, ok, _ in results:
        print(f"PASS: {name}")
    print("\nMeasured Benchmark Sample (n=200):")
    for b in bench["benchmarks"]:
        print(f"  - {b['operation']} | {b['algorithm']} | {b['timeMs']} ms | {b['complexity']}")
    print(f"\nALL {len(results)} PHASE 5 TESTS PASSED!")


if __name__ == "__main__":
    try:
        run_tests()
    finally:
        shutil.rmtree(TMP_DIR, ignore_errors=True)
