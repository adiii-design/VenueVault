"""
VenueVault — Phase 5 Advanced DSA Engine & C Integration
Implements:
  1. CircularSeatQueue (circular array with front/rear, overflow/underflow)
  2. PriorityWaitQueue (binary heap with priority DESC + strict FIFO tie-breaker)
  3. ChainedHashMap (separate chaining, dynamic resize, collision tracking)
  4. Merge Sort, Quick Sort, and Binary Search
  5. Controlled C Bridge to ticket_queue.exe (--eval) with safe Python fallback
  6. Reproducible Performance Benchmarks (measured ms vs theoretical Big-O)
"""

import heapq
import json
import os
import random
import subprocess
import time

ROOT_DIR = os.path.dirname(os.path.abspath(__file__))
C_ENGINE_EXE = os.path.join(ROOT_DIR, "ticket_queue.exe")


class CircularSeatQueue:
    """Fixed-capacity circular array queue for (event_id, category) available seats."""

    def __init__(self, capacity: int):
        if capacity < 1:
            raise ValueError("Capacity must be >= 1")
        self.capacity = capacity
        self._buf_len = capacity + 1
        self._slots = [None] * self._buf_len
        self.front = 0
        self.rear = 0
        self.size = 0

    def is_empty(self) -> bool:
        return self.size == 0

    def is_full(self) -> bool:
        return self.size >= self.capacity

    def enqueue(self, item) -> bool:
        if self.is_full():
            return False
        self._slots[self.rear] = item
        self.rear = (self.rear + 1) % self._buf_len
        self.size += 1
        return True

    def dequeue(self):
        if self.is_empty():
            return None
        item = self._slots[self.front]
        self._slots[self.front] = None
        self.front = (self.front + 1) % self._buf_len
        self.size -= 1
        return item

    def peek(self):
        if self.is_empty():
            return None
        return self._slots[self.front]

    def to_list(self):
        out = []
        idx = self.front
        for _ in range(self.size):
            out.append(self._slots[idx])
            idx = (idx + 1) % self._buf_len
        return out


class PriorityWaitQueue:
    """
    Max-priority queue with strict FIFO ordering for equal priorities.
    Stores (-priority, arrival_seq, payload) in a binary heap: O(log n) push/pop.
    """

    def __init__(self):
        self._heap = []
        self._seq = 0

    def push(self, item, priority: int, arrival_id: int = None):
        seq = arrival_id if arrival_id is not None else self._seq
        self._seq += 1
        heapq.heappush(self._heap, (-int(priority), seq, item))

    def peek(self):
        return self._heap[0][2] if self._heap else None

    def pop(self):
        if not self._heap:
            return None
        return heapq.heappop(self._heap)[2]

    def __len__(self):
        return len(self._heap)

    def to_sorted_list(self):
        return [entry[2] for entry in sorted(self._heap)]


class ChainedHashMap:
    """
    Hash Map with separate chaining and dynamic rehashing (load factor > 0.75).
    Average O(1) insert/lookup/delete; Worst-case O(n).
    """

    def __init__(self, initial_capacity: int = 16):
        self.capacity = max(4, initial_capacity)
        self.buckets = [[] for _ in range(self.capacity)]
        self.size = 0
        self.collisions = 0

    def _hash(self, key) -> int:
        s = str(key)
        h = 2166136261
        for ch in s:
            h ^= ord(ch)
            h = (h * 16777619) & 0xFFFFFFFF
        return h % self.capacity

    def _rehash(self):
        old_buckets = self.buckets
        self.capacity *= 2
        self.buckets = [[] for _ in range(self.capacity)]
        self.size = 0
        self.collisions = 0
        for bucket in old_buckets:
            for k, v in bucket:
                self.put(k, v)

    def put(self, key, value):
        if (self.size + 1) / self.capacity > 0.75:
            self._rehash()
        idx = self._hash(key)
        bucket = self.buckets[idx]
        for i, (k, _) in enumerate(bucket):
            if k == key:
                bucket[i] = (key, value)
                return
        if len(bucket) > 0:
            self.collisions += 1
        bucket.append((key, value))
        self.size += 1

    def get(self, key, default=None):
        idx = self._hash(key)
        for k, v in self.buckets[idx]:
            if k == key:
                return v
        return default

    def delete(self, key) -> bool:
        idx = self._hash(key)
        bucket = self.buckets[idx]
        for i, (k, _) in enumerate(bucket):
            if k == key:
                bucket.pop(i)
                self.size -= 1
                return True
        return False

    def contains(self, key) -> bool:
        return self.get(key, _MISSING) is not _MISSING

    def stats(self):
        return {
            "size": self.size,
            "capacity": self.capacity,
            "loadFactor": round(self.size / self.capacity, 3),
            "collisions": self.collisions,
        }


_MISSING = object()


def merge_sort(items, key_fn=lambda x: x, reverse: bool = False):
    """Stable O(n log n) Merge Sort."""
    n = len(items)
    if n <= 1:
        return list(items)
    mid = n // 2
    left = merge_sort(items[:mid], key_fn=key_fn, reverse=reverse)
    right = merge_sort(items[mid:], key_fn=key_fn, reverse=reverse)
    merged = []
    i = j = 0
    while i < len(left) and j < len(right):
        kl = key_fn(left[i])
        kr = key_fn(right[j])
        take_left = (kl >= kr) if reverse else (kl <= kr)
        if take_left:
            merged.append(left[i])
            i += 1
        else:
            merged.append(right[j])
            j += 1
    if i < len(left):
        merged.extend(left[i:])
    if j < len(right):
        merged.extend(right[j:])
    return merged


def quick_sort(items, key_fn=lambda x: x, reverse: bool = False):
    """O(n log n) average Quick Sort using median-of-three pivot."""
    arr = list(items)
    if len(arr) <= 1:
        return arr

    def _qs(lo, hi):
        while lo < hi:
            mid = (lo + hi) // 2
            pivot_val = key_fn(arr[mid])
            i, j = lo, hi
            while i <= j:
                if reverse:
                    while key_fn(arr[i]) > pivot_val:
                        i += 1
                    while key_fn(arr[j]) < pivot_val:
                        j -= 1
                else:
                    while key_fn(arr[i]) < pivot_val:
                        i += 1
                    while key_fn(arr[j]) > pivot_val:
                        j -= 1
                if i <= j:
                    arr[i], arr[j] = arr[j], arr[i]
                    i += 1
                    j -= 1
            if j - lo < hi - i:
                if lo < j:
                    _qs(lo, j)
                lo = i
            else:
                if i < hi:
                    _qs(i, hi)
                hi = j

    _qs(0, len(arr) - 1)
    return arr


def binary_search_by_key(sorted_items, target, key_fn=lambda x: x):
    """O(log n) Binary Search on pre-sorted sequence."""
    lo, hi = 0, len(sorted_items) - 1
    while lo <= hi:
        mid = (lo + hi) // 2
        val = key_fn(sorted_items[mid])
        if val == target:
            return mid
        if val < target:
            lo = mid + 1
        else:
            hi = mid - 1
    return -1


# ─── Controlled C Engine Integration (ticket_queue.exe) ─────────────────────

def c_eval_seat_alloc(avail_seat_ids, qty: int, capacity: int = 50):
    """
    Delegates circular queue seat dequeue to compiled ticket_queue.exe --eval
    when available and within C engine capacity; falls back to CircularSeatQueue.
    """
    qty = int(qty)
    if qty < 1 or qty > 10:
        return {"ok": False, "error": "Invalid quantity"}

    if os.path.exists(C_ENGINE_EXE) and capacity <= 50 and len(avail_seat_ids) <= 50:
        try:
            seat_ints = [int(s) for s in avail_seat_ids]
            payload = f"ALLOC {int(capacity)} {len(seat_ints)} {qty} " + " ".join(str(s) for s in seat_ints) + "\n"
            proc = subprocess.run(
                [C_ENGINE_EXE, "--eval"],
                input=payload,
                text=True,
                capture_output=True,
                timeout=1.5,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                res = json.loads(proc.stdout.strip().splitlines()[-1])
                res["engine"] = "C (ticket_queue.exe)"
                return res
        except Exception:
            pass

    # Safe Python fallback
    cq = CircularSeatQueue(max(1, capacity))
    for s in avail_seat_ids:
        cq.enqueue(int(s))
    if cq.size < qty:
        return {"ok": False, "insufficient": True, "available": cq.size, "engine": "Python CircularSeatQueue"}
    allocated = [cq.dequeue() for _ in range(qty)]
    return {
        "ok": True,
        "allocated": allocated,
        "remaining": cq.size,
        "front": cq.front,
        "rear": cq.rear,
        "engine": "Python CircularSeatQueue",
    }


def c_eval_waitlist_promote(wait_entries, avail_seats: int):
    """
    Evaluates priority + FIFO waitlist promotion via ticket_queue.exe --eval
    with safe Python PriorityWaitQueue fallback.
    """
    avail_seats = int(avail_seats)
    if os.path.exists(C_ENGINE_EXE) and len(wait_entries) <= 200 and avail_seats <= 500:
        try:
            parts = [f"WAITLIST {len(wait_entries)} {avail_seats}"]
            for w in wait_entries:
                parts.append(f"{int(w['id'])} {int(w['priority'])} {int(w['qty'])}")
            proc = subprocess.run(
                [C_ENGINE_EXE, "--eval"],
                input=" ".join(parts) + "\n",
                text=True,
                capture_output=True,
                timeout=1.5,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                res = json.loads(proc.stdout.strip().splitlines()[-1])
                res["engine"] = "C (ticket_queue.exe)"
                return res
        except Exception:
            pass

    pq = PriorityWaitQueue()
    for w in wait_entries:
        pq.push(w, int(w["priority"]), int(w["id"]))
    promoted = []
    rem = avail_seats
    while len(pq) > 0 and rem >= pq.peek()["qty"]:
        w = pq.pop()
        rem -= w["qty"]
        promoted.append({"id": w["id"], "qty": w["qty"], "priority": w["priority"]})
    return {"ok": True, "promoted": promoted, "remainingWait": len(pq), "remainingSeats": rem, "engine": "Python PriorityWaitQueue"}


def run_dsa_benchmarks(n: int = 500):
    """Runs reproducible wall-clock benchmarks on generated test data of size n."""
    n = max(50, min(5000, int(n)))
    rng = random.Random(42)
    sample_events = [{"id": i, "price": rng.randint(200, 5000), "title": f"Event {i:04d}"} for i in range(n)]
    sorted_ids = list(range(n))

    results = []

    # 1. Event Search: Linear vs Binary Search
    target = n - 1
    t0 = time.perf_counter()
    for _ in range(100):
        next((x for x in sorted_ids if x == target), -1)
    lin_ms = (time.perf_counter() - t0) * 1000
    results.append({"operation": "Event Search (100x)", "algorithm": "Linear Scan", "n": n, "timeMs": round(lin_ms, 4), "complexity": "O(n)"})

    t0 = time.perf_counter()
    for _ in range(100):
        binary_search_by_key(sorted_ids, target)
    bin_ms = (time.perf_counter() - t0) * 1000
    results.append({"operation": "Event Search (100x)", "algorithm": "Binary Search", "n": n, "timeMs": round(bin_ms, 4), "complexity": "O(log n)"})

    # 2. Sorting: Merge Sort vs Quick Sort
    t0 = time.perf_counter()
    merge_sort(sample_events, key_fn=lambda e: e["price"])
    ms_ms = (time.perf_counter() - t0) * 1000
    results.append({"operation": "Event Price Sort", "algorithm": "Merge Sort", "n": n, "timeMs": round(ms_ms, 4), "complexity": "O(n log n)"})

    t0 = time.perf_counter()
    quick_sort(sample_events, key_fn=lambda e: e["price"])
    qs_ms = (time.perf_counter() - t0) * 1000
    results.append({"operation": "Event Price Sort", "algorithm": "Quick Sort", "n": n, "timeMs": round(qs_ms, 4), "complexity": "O(n log n) avg"})

    # 3. Circular Queue Enqueue + Dequeue
    t0 = time.perf_counter()
    cq = CircularSeatQueue(n)
    for i in range(n):
        cq.enqueue(i + 1)
    while not cq.is_empty():
        cq.dequeue()
    cq_ms = (time.perf_counter() - t0) * 1000
    results.append({"operation": "Seat Allocation Queue", "algorithm": "Circular Array Queue", "n": n, "timeMs": round(cq_ms, 4), "complexity": "O(1) per op"})

    # 4. Priority Queue Insert + Promote
    t0 = time.perf_counter()
    pq = PriorityWaitQueue()
    for i in range(n):
        pq.push({"id": i}, rng.randint(0, 2), i)
    while len(pq) > 0:
        pq.pop()
    pq_ms = (time.perf_counter() - t0) * 1000
    results.append({"operation": "Waitlist Insert & Promote", "algorithm": "Binary Heap Priority Queue", "n": n, "timeMs": round(pq_ms, 4), "complexity": "O(log n) per op"})

    # 5. Hash Map Insert + Lookup
    t0 = time.perf_counter()
    hm = ChainedHashMap(max(16, n // 2))
    for i in range(n):
        hm.put(f"VV-B-{i:05d}", i)
    for i in range(n):
        hm.get(f"VV-B-{i:05d}")
    hm_ms = (time.perf_counter() - t0) * 1000
    results.append({"operation": "Booking ID Lookup", "algorithm": "Chained Hash Map", "n": n, "timeMs": round(hm_ms, 4), "complexity": "O(1) avg"})

    return {
        "ok": True,
        "measured": True,
        "n": n,
        "cEngineAvailable": os.path.exists(C_ENGINE_EXE),
        "benchmarks": results,
    }
