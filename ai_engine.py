"""
VenueVault — Phase 4 AI Engine
Provides:
  1. Personalized & Similar Event Recommendations (explainable, excludes cancelled/expired/sold-out)
  2. Natural-Language Smart Event Search (intent -> structured filters -> real DB)
  3. Grounded AI Event Assistant (RBAC-aware, zero hallucinated data, confirmation-gated actions)
  4. Booking Demand Prediction (historical velocity + category fill rate + shortage risk)
  5. Organizer AI Insights (strictly scoped to organizer's own events)

All outputs are derived from actual SQLite records. Predictions are explicitly marked as estimates.
"""

from datetime import datetime, timedelta, timezone
import re


RELATED_CATEGORY_CLUSTERS = {
    "Technology": ("Coding and Hackathons", "AI and Machine Learning", "Workshops"),
    "AI and Machine Learning": ("Technology", "Coding and Hackathons", "Workshops"),
    "Coding and Hackathons": ("Technology", "AI and Machine Learning", "Workshops", "Education"),
    "Workshops": ("Technology", "Coding and Hackathons", "Education"),
    "Education": ("Workshops", "Technology", "Coding and Hackathons"),
    "Business and Entrepreneurship": ("Technology", "Workshops"),
    "Music and Concerts": ("Cultural Events",),
    "Cultural Events": ("Music and Concerts", "Education"),
    "Sports": ("Cultural Events",),
}

CATEGORY_KEYWORDS = {
    "Technology": ("tech", "technology", "software", "cloud", "systems", "conference", "developer"),
    "AI and Machine Learning": ("ai", "artificial intelligence", "ml", "machine learning", "neural", "llm", "robotics"),
    "Coding and Hackathons": ("coding", "hackathon", "codesprint", "programming", "competitive"),
    "Music and Concerts": ("music", "concert", "festival", "synth", "band", "live music", "dj"),
    "Sports": ("sports", "stadium", "championship", "match", "athletic", "gala"),
    "Workshops": ("workshop", "hands-on", "bootcamp", "training", "lab"),
    "Business and Entrepreneurship": ("business", "startup", "founder", "venture", "pitch", "entrepreneur"),
    "Cultural Events": ("cultural", "art", "exhibition", "gallery", "heritage", "food"),
    "Education": ("education", "university", "academic", "conclave", "curriculum", "student", "students"),
}

STUDENT_CATEGORIES = ("Workshops", "Coding and Hackathons", "Education", "Technology", "AI and Machine Learning")


def _today_utc_str():
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def _is_eligible_for_rec(ev, today_str):
    if ev.get("lifecycleStatus") in ("cancelled", "suspended"):
        return False
    if ev.get("approvalStatus") != "approved":
        return False
    if ev.get("date", "") < today_str:
        return False
    if (ev.get("availableSeatsCount") or 0) <= 0:
        return False
    return True


def ai_recommend_events(conn, all_events, viewer_user=None, similar_to_id=None, limit=6):
    today_str = _today_utc_str()
    eligible = [ev for ev in all_events if _is_eligible_for_rec(ev, today_str)]
    if not eligible:
        return {"ok": True, "recommendations": [], "hasPersonalHistory": False, "fallbackUsed": True}

    affinity = {}
    booked_ids = set()
    wish_ids = set()
    user_city = ""

    if viewer_user:
        user_city = (viewer_user.get("city") or "").strip().lower()
        for r in conn.execute(
            """
            SELECT e.category, b.event_id FROM Bookings b
            JOIN Events e ON e.id = b.event_id
            WHERE b.user_id = ? AND b.status = 'Confirmed'
            """,
            (viewer_user["id"],),
        ).fetchall():
            affinity[r["category"]] = affinity.get(r["category"], 0) + 4
            booked_ids.add(r["event_id"])
            for rel in RELATED_CATEGORY_CLUSTERS.get(r["category"], ()):
                affinity[rel] = affinity.get(rel, 0) + 1.5

        for w in conn.execute(
            """
            SELECT e.category, w.event_id FROM Wishlists w
            JOIN Events e ON e.id = w.event_id
            WHERE w.user_id = ?
            """,
            (viewer_user["id"],),
        ).fetchall():
            affinity[w["category"]] = affinity.get(w["category"], 0) + 3
            wish_ids.add(w["event_id"])
            for rel in RELATED_CATEGORY_CLUSTERS.get(w["category"], ()):
                affinity[rel] = affinity.get(rel, 0) + 1.0

    anchor_ev = None
    if similar_to_id:
        anchor_ev = next((e for e in all_events if e["id"] == int(similar_to_id)), None)

    has_history = bool(affinity)
    scored = []
    for ev in eligible:
        if anchor_ev and ev["id"] == anchor_ev["id"]:
            continue

        score = 0.0
        reasons = []

        if anchor_ev:
            if ev["category"] == anchor_ev["category"]:
                score += 18
                reasons.append(f"Same category as {anchor_ev['title']}")
            elif ev["category"] in RELATED_CATEGORY_CLUSTERS.get(anchor_ev["category"], ()):
                score += 10
                reasons.append(f"Similar topic to {anchor_ev['title']}")
            if ev["location"].lower() == anchor_ev["location"].lower():
                score += 5
                reasons.append(f"Same city ({ev['location']})")

        cat_aff = affinity.get(ev["category"], 0)
        if cat_aff > 0:
            score += cat_aff * 4
            if ev["id"] in wish_ids:
                reasons.append("On your saved wishlist")
            else:
                reasons.append(f"Matches your interest in {ev['category']}")

        if user_city and ev["location"].lower() == user_city:
            score += 4
            reasons.append(f"Happening in your city ({ev['location']})")

        pop_bonus = min(12, ev.get("popularityScore", 0))
        score += pop_bonus
        if ev.get("bookingsCount", 0) > 0 and not reasons:
            reasons.append(f"Trending ({ev['bookingsCount']} seats booked)")

        if ev.get("featured"):
            score += 2
            if not reasons:
                reasons.append("Featured upcoming event")

        if ev["id"] in booked_ids:
            score -= 6  # Prefer recommending new events user hasn't booked yet

        if not reasons:
            reasons.append(f"Upcoming in {ev['location']} · {ev['availableSeatsCount']} seats open")

        scored.append((score, -ev["id"], {
            **ev,
            "recommendReason": reasons[0],
            "recommendReasons": reasons[:3],
            "matchScore": round(max(1, score), 1),
        }))

    scored.sort(reverse=True)
    return {
        "ok": True,
        "hasPersonalHistory": has_history,
        "fallbackUsed": not has_history and not anchor_ev,
        "recommendations": [item[2] for item in scored[:limit]],
    }


def parse_natural_language_query(query: str, known_cities=None):
    q_raw = (query or "").strip()
    q = q_raw.lower()
    filters = {
        "categories": [],
        "location": None,
        "maxPrice": None,
        "minPrice": None,
        "tier": None,
        "datePreset": None,
        "studentFriendly": False,
        "keywords": [],
    }

    # Price extraction: "under 500", "below ₹1000", "within 800", "between 300 and 700"
    m_between = re.search(r"between\s*(?:₹|rs\.?|inr)?\s*(\d+)\s*(?:and|to|-)\s*(?:₹|rs\.?|inr)?\s*(\d+)", q)
    if m_between:
        filters["minPrice"] = int(m_between.group(1))
        filters["maxPrice"] = int(m_between.group(2))
    else:
        m_max = re.search(r"(?:under|below|less than|within|max|budget|cheaper than|up to)\s*(?:₹|rs\.?|inr)?\s*(\d+)", q)
        if m_max:
            filters["maxPrice"] = int(m_max.group(1))
        elif "free" in q:
            filters["maxPrice"] = 0

    # Tier extraction
    if re.search(r"\bvip\b", q):
        filters["tier"] = "VIP"
    elif re.search(r"\bpremium\b", q):
        filters["tier"] = "Premium"
    elif re.search(r"\bgeneral\b", q):
        filters["tier"] = "General"

    # Date intent
    if "this weekend" in q or "weekend" in q:
        filters["datePreset"] = "weekend"
    elif "this month" in q:
        filters["datePreset"] = "this_month"
    elif "next month" in q:
        filters["datePreset"] = "next_month"
    elif "today" in q:
        filters["datePreset"] = "today"
    elif "tomorrow" in q:
        filters["datePreset"] = "tomorrow"

    # City aliases
    city_aliases = {"bangalore": "Bengaluru", "blr": "Bengaluru", "bombay": "Mumbai", "new delhi": "Delhi"}
    for alias, canon in city_aliases.items():
        if re.search(r"\b" + re.escape(alias) + r"\b", q):
            filters["location"] = canon
            break
    if not filters["location"] and known_cities:
        for city in known_cities:
            if city and re.search(r"\b" + re.escape(city.lower()) + r"\b", q):
                filters["location"] = city
                break

    # Student intent
    if "student" in q or "college" in q or "campus" in q:
        filters["studentFriendly"] = True
        filters["categories"] = list(STUDENT_CATEGORIES)

    # Category keywords
    matched_cats = []
    for cat, kws in CATEGORY_KEYWORDS.items():
        if any(re.search(r"\b" + re.escape(kw) + r"\b", q) for kw in kws):
            matched_cats.append(cat)
    if matched_cats:
        filters["categories"] = matched_cats

    # Remaining meaningful keywords
    stop_words = {
        "find", "show", "me", "events", "event", "happening", "available", "with", "tickets",
        "ticket", "seats", "seat", "under", "below", "within", "budget", "in", "this", "next",
        "month", "weekend", "today", "tomorrow", "for", "are", "what", "which", "is", "the", "a",
        "an", "to", "rs", "inr", "vip", "premium", "general", "and", "or", "good", "best", "suitable",
    }
    words = [w for w in re.findall(r"[a-z0-9]+", q) if w not in stop_words and not w.isdigit()]
    if not matched_cats and not filters["location"] and not filters["studentFriendly"]:
        filters["keywords"] = words

    return filters


def ai_smart_search(all_events, query: str):
    today_str = _today_utc_str()
    active_events = [e for e in all_events if _is_eligible_for_rec(e, today_str) or e.get("availableSeatsCount") == 0 and e.get("approvalStatus") == "approved" and e.get("lifecycleStatus") == "active"]
    known_cities = sorted({e["location"] for e in active_events if e.get("location")})
    parsed = parse_natural_language_query(query, known_cities)

    now_dt = datetime.now(timezone.utc)
    cur_ym = now_dt.strftime("%Y-%m")
    next_month_dt = (now_dt.replace(day=28) + timedelta(days=4))
    next_ym = next_month_dt.strftime("%Y-%m")

    matches = []
    for ev in active_events:
        if ev.get("date", "") < today_str:
            continue
        if parsed["categories"] and ev["category"] not in parsed["categories"]:
            continue
        if parsed["location"] and ev["location"].lower() != parsed["location"].lower():
            continue
        if parsed["tier"]:
            tier_info = ev.get("categories", {}).get(parsed["tier"], {})
            if (tier_info.get("available") or 0) <= 0:
                continue
            tier_price = tier_info.get("price", ev["price"])
            if parsed["maxPrice"] is not None and tier_price > parsed["maxPrice"]:
                continue
            if parsed["minPrice"] is not None and tier_price < parsed["minPrice"]:
                continue
        else:
            if parsed["maxPrice"] is not None and ev["price"] > parsed["maxPrice"]:
                continue
            if parsed["minPrice"] is not None and ev["price"] < parsed["minPrice"]:
                continue

        if parsed["datePreset"] == "today" and ev["date"] != today_str:
            continue
        if parsed["datePreset"] == "tomorrow":
            tmr = (now_dt + timedelta(days=1)).strftime("%Y-%m-%d")
            if ev["date"] != tmr:
                continue
        if parsed["datePreset"] == "weekend":
            try:
                ev_dt = datetime.strptime(ev["date"], "%Y-%m-%d").replace(tzinfo=timezone.utc)
                days_ahead = (ev_dt.date() - now_dt.date()).days
                # Upcoming Sat(5)/Sun(6) within next 14 days
                if not (0 <= days_ahead <= 14 and ev_dt.weekday() in (4, 5, 6)):
                    continue
            except Exception:
                pass
        if parsed["datePreset"] == "this_month" and not ev["date"].startswith(cur_ym):
            continue
        if parsed["datePreset"] == "next_month" and not ev["date"].startswith(next_ym):
            continue

        if parsed["keywords"]:
            hay = f"{ev['title']} {ev['category']} {ev['venue']} {ev['location']} {ev.get('description', '')}".lower()
            if not any(kw in hay for kw in parsed["keywords"]):
                continue

        matches.append(ev)

    suggestions = []
    if not matches:
        # Helpful real-DB fallback suggestions
        if parsed["maxPrice"] is not None:
            cheaper = sorted([e for e in active_events if e["availableSeatsCount"] > 0], key=lambda x: x["price"])[:3]
            if cheaper:
                suggestions.append(f"Lowest priced available events start at INR {cheaper[0]['price']} ({cheaper[0]['title']}).")
        if parsed["location"]:
            suggestions.append(f"No matching events in {parsed['location']}; available cities include {', '.join(known_cities[:5])}.")
        if not suggestions:
            suggestions.append("Try broadening your price range, date window, or category filter.")

    return {
        "ok": True,
        "query": query,
        "parsedFilters": parsed,
        "events": matches,
        "suggestions": suggestions,
    }


def ai_assistant_reply(conn, all_events, user, message: str, context_event_id=None):
    msg_raw = (message or "").strip()
    if not msg_raw:
        return {"ok": False, "status": 400, "error": "Message cannot be empty."}
    if len(msg_raw) > 500:
        return {"ok": False, "status": 400, "error": "Message is too long (max 500 characters)."}

    q = msg_raw.lower()
    today_str = _today_utc_str()
    active_events = [e for e in all_events if e.get("approvalStatus") == "approved" and e.get("lifecycleStatus") == "active" and e.get("date", "") >= today_str]
    target_ev = next((e for e in active_events if context_event_id and e["id"] == int(context_event_id)), None)

    # Try matching an event by title in the user's message if no context_event_id
    if not target_ev:
        for e in active_events:
            if e["title"].lower() in q:
                target_ev = e
                break

    # 1. Privacy / unauthorized access guard: block attempts to inspect other users' bookings
    if re.search(r"\b(other user|another user|everyone|all users|someone else|admin password|database dump)\b", q) and (not user or user["role"] == "Customer"):
        return {
            "ok": True,
            "reply": "For privacy and security, I can only share public event information and your own personal bookings or tickets.",
            "matchedEvents": [],
            "provider": "grounded-rule-engine",
        }

    # 2. Ticket download / QR pass help
    if "download" in q or ("qr" in q and ("ticket" in q or "pass" in q)):
        return {
            "ok": True,
            "reply": (
                "To download or print your digital QR ticket:\n"
                "1. Open **Workspace → My Tickets**.\n"
                "2. Click **View Pass** on your confirmed booking.\n"
                "3. Use **Download PNG** for an offline ticket image or **Print Ticket** for a printable pass."
            ),
            "matchedEvents": [],
            "suggestedAction": {"type": "navigate", "page": "mytickets", "label": "Open My Tickets"} if user else None,
            "provider": "grounded-rule-engine",
        }

    # 3. Cancellation policy
    if "cancel" in q or "refund" in q or "policy" in q:
        if target_ev:
            return {
                "ok": True,
                "reply": f"**{target_ev['title']}** cancellation policy: {target_ev.get('cancellationPolicy') or 'Eligible confirmed bookings can be cancelled from My Tickets before check-in; checked-in tickets cannot be cancelled.'}",
                "matchedEvents": [target_ev],
                "provider": "grounded-rule-engine",
            }
        return {
            "ok": True,
            "reply": "You can cancel eligible confirmed bookings from **Workspace → My Tickets** (up to 24 hours before event start; checked-in tickets cannot be cancelled). Cancelled seats are released and simulated payments are marked refunded.",
            "matchedEvents": [],
            "provider": "grounded-rule-engine",
        }

    # 4. Personal bookings / tickets inquiry (strictly scoped to authenticated user)
    if re.search(r"\b(my booking|my bookings|my ticket|my tickets|my waitlist)\b", q):
        if not user:
            return {
                "ok": True,
                "reply": "Please sign in first so I can safely look up your personal bookings and tickets.",
                "matchedEvents": [],
                "provider": "grounded-rule-engine",
            }
        b_rows = conn.execute(
            """
            SELECT b.booking_code, b.category, b.qty, b.status, e.title, e.event_date
            FROM Bookings b JOIN Events e ON e.id = b.event_id
            WHERE b.user_id = ? ORDER BY b.id DESC LIMIT 5
            """,
            (user["id"],),
        ).fetchall()
        if not b_rows:
            return {
                "ok": True,
                "reply": "You do not have any bookings yet. Would you like me to recommend upcoming events?",
                "matchedEvents": active_events[:3],
                "provider": "grounded-rule-engine",
            }
        lines = [f"- **{r['booking_code']}**: {r['title']} ({r['event_date']}) · {r['category']} × {r['qty']} — **{r['status']}**" for r in b_rows]
        return {
            "ok": True,
            "reply": "Here are your most recent bookings:\n" + "\n".join(lines),
            "matchedEvents": [],
            "suggestedAction": {"type": "navigate", "page": "mytickets", "label": "View My Tickets"},
            "provider": "grounded-rule-engine",
        }

    # 5. Booking intent (requires explicit confirmation in normal UI, never bypasses validation)
    if re.search(r"\b(book|reserve|buy)\b", q) and target_ev:
        return {
            "ok": True,
            "reply": f"**{target_ev['title']}** has **{target_ev['availableSeatsCount']}** seat(s) available (General from ₹{target_ev['price']}). To protect seat locks and payment confirmation, please confirm your seats in the booking checkout.",
            "matchedEvents": [target_ev],
            "suggestedAction": {"type": "book_event", "eventId": target_ev["id"], "label": f"Book {target_ev['title']}"},
            "provider": "grounded-rule-engine",
        }

    # 6. Similar events query
    if "similar" in q:
        anchor = target_ev or (active_events[0] if active_events else None)
        if not anchor:
            return {"ok": True, "reply": "There are no upcoming events available right now.", "matchedEvents": [], "provider": "grounded-rule-engine"}
        rec = ai_recommend_events(conn, all_events, user, similar_to_id=anchor["id"], limit=3)
        sims = rec["recommendations"]
        if not sims:
            return {"ok": True, "reply": f"I couldn't find other available events similar to **{anchor['title']}** right now.", "matchedEvents": [], "provider": "grounded-rule-engine"}
        lines = [f"- **{e['title']}** ({e['category']}, {e['date']} in {e['location']}) — {e['availableSeatsCount']} seats left, from ₹{e['price']}" for e in sims]
        return {
            "ok": True,
            "reply": f"Events similar to **{anchor['title']}**:\n" + "\n".join(lines),
            "matchedEvents": sims,
            "provider": "grounded-rule-engine",
        }

    # 7. Seat availability / VIP availability for a specific event or across events
    if "seat" in q or "vip" in q or "premium" in q or "available" in q or "how many" in q:
        if target_ev:
            cats = target_ev.get("categories", {})
            g = cats.get("General", {})
            v = cats.get("VIP", {})
            p = cats.get("Premium", {})
            return {
                "ok": True,
                "reply": (
                    f"**{target_ev['title']}** ({target_ev['date']} at {target_ev['venue']}, {target_ev['location']}) currently has **{target_ev['availableSeatsCount']}** total seats available:\n"
                    f"- **General**: {g.get('available', 0)}/{g.get('total', 0)} open (₹{g.get('price', target_ev['price'])})\n"
                    f"- **VIP**: {v.get('available', 0)}/{v.get('total', 0)} open (₹{v.get('price', 0)})\n"
                    f"- **Premium**: {p.get('available', 0)}/{p.get('total', 0)} open (₹{p.get('price', 0)})"
                ),
                "matchedEvents": [target_ev],
                "provider": "grounded-rule-engine",
            }

    # 8. Natural-language search fallback for event discovery questions
    search_res = ai_smart_search(all_events, msg_raw)
    found = search_res["events"]
    if found:
        top = found[:4]
        lines = [f"- **{e['title']}** ({e['category']}) · {e['date']} in {e['location']} · {e['availableSeatsCount']} seats open · from ₹{e['price']}" for e in top]
        return {
            "ok": True,
            "reply": f"I found **{len(found)}** matching event(s) in our live catalog:\n" + "\n".join(lines),
            "matchedEvents": top,
            "provider": "grounded-rule-engine",
        }

    if search_res["suggestions"]:
        return {
            "ok": True,
            "reply": "I couldn't find an exact match for that query in our live catalog. " + " ".join(search_res["suggestions"]),
            "matchedEvents": [],
            "provider": "grounded-rule-engine",
        }

    return {
        "ok": True,
        "reply": "I can help you find events by category, city, budget, or date, check VIP/General seat availability, explain cancellation policies, or help you download your QR ticket.",
        "matchedEvents": active_events[:3],
        "provider": "grounded-rule-engine",
    }


def ai_demand_prediction(conn, all_events, user, event_id=None):
    """
    Estimates future ticket demand from actual SQLite booking velocity,
    days remaining, category fill rates, and waitlist pressure.
    """
    if user["role"] == "Admin":
        scoped_events = list(all_events)
    else:
        org_id = user.get("organizer_id") or -1
        scoped_events = [e for e in all_events if e["organizerId"] == org_id]

    if event_id:
        scoped_events = [e for e in scoped_events if e["id"] == int(event_id)]
        if not scoped_events:
            return {"ok": False, "status": 403, "error": "Event not found or access denied."}

    now_dt = datetime.now(timezone.utc)
    today_date = now_dt.date()

    # Category-level historical averages across DB
    cat_stats = {}
    for r in conn.execute(
        """
        SELECT e.category,
               COUNT(DISTINCT e.id) AS ev_cnt,
               COALESCE(SUM(CASE WHEN b.status = 'Confirmed' THEN b.qty ELSE 0 END), 0) AS sold_qty,
               COALESCE(SUM(e.total_capacity), 0) AS cap_sum
        FROM Events e
        LEFT JOIN Bookings b ON b.event_id = e.id
        GROUP BY e.category
        """
    ).fetchall():
        cap = r["cap_sum"] or 1
        cat_stats[r["category"]] = {
            "eventsCount": r["ev_cnt"],
            "soldQty": r["sold_qty"],
            "avgFillRate": min(1.0, (r["sold_qty"] or 0) / cap),
        }

    total_db_bookings = conn.execute("SELECT COUNT(*) FROM Bookings WHERE status = 'Confirmed'").fetchone()[0]

    predictions = []
    for ev in scoped_events:
        cap = ev.get("totalCapacity") or 50
        avail = ev.get("availableSeatsCount") or 0
        actual_sold = max(0, cap - avail)

        b_rows = conn.execute(
            """
            SELECT qty, created_at FROM Bookings
            WHERE event_id = ? AND status = 'Confirmed'
            ORDER BY created_at ASC
            """,
            (ev["id"],),
        ).fetchall()

        wait_qty = conn.execute(
            "SELECT COALESCE(SUM(qty), 0) FROM Waitlist WHERE event_id = ? AND status = 'waiting'",
            (ev["id"],),
        ).fetchone()[0]

        recent_7d = 0
        prev_7d = 0
        daily_series = {}
        for br in b_rows:
            d_str = br["created_at"][:10]
            daily_series[d_str] = daily_series.get(d_str, 0) + br["qty"]
            try:
                b_dt = datetime.strptime(d_str, "%Y-%m-%d").date()
                age = (today_date - b_dt).days
                if age <= 7:
                    recent_7d += br["qty"]
                elif age <= 14:
                    prev_7d += br["qty"]
            except Exception:
                pass

        try:
            ev_date = datetime.strptime(ev["date"], "%Y-%m-%d").date()
            days_remaining = max(0, (ev_date - today_date).days)
        except Exception:
            days_remaining = 14

        insufficient_data = len(b_rows) < 2 and total_db_bookings < 3
        cat_fill = cat_stats.get(ev["category"], {}).get("avgFillRate", 0.15)

        if len(b_rows) >= 1:
            # Velocity-based projection: daily rate damped over remaining window
            span_days = max(1, (today_date - datetime.strptime(b_rows[0]["created_at"][:10], "%Y-%m-%d").date()).days + 1)
            daily_rate = actual_sold / span_days
            horizon = min(days_remaining, 21)
            est_additional = round(daily_rate * horizon * 0.65) + wait_qty
        else:
            # Category-baseline fallback when event has 0 bookings yet
            est_additional = round(cap * max(0.05, cat_fill) * 0.4) + wait_qty

        est_additional = max(0, min(avail, est_additional))
        projected_total = min(cap, actual_sold + est_additional)
        projected_fill = projected_total / cap if cap else 0

        if avail == 0 or wait_qty > 0 or projected_fill >= 0.70:
            demand_level = "High"
        elif projected_fill >= 0.35 or recent_7d >= 2:
            demand_level = "Medium"
        else:
            demand_level = "Low"

        if avail == 0:
            trend = "Sold Out / Waitlist Active"
        elif recent_7d > prev_7d:
            trend = "Rising"
        elif recent_7d > 0:
            trend = "Steady"
        else:
            trend = "Slow"

        shortage_risk = (avail <= 10 or projected_total >= round(cap * 0.85) or wait_qty > 0) and ev.get("lifecycleStatus") == "active"

        predictions.append({
            "eventId": ev["id"],
            "eventTitle": ev["title"],
            "category": ev["category"],
            "eventDate": ev["date"],
            "daysRemaining": days_remaining,
            "totalCapacity": cap,
            "actualSold": actual_sold,
            "availableSeats": avail,
            "waitlistSeats": wait_qty,
            "estimatedAdditionalDemand": est_additional,
            "projectedTotalDemand": projected_total,
            "demandLevel": demand_level,
            "expectedTrend": trend,
            "shortageRisk": shortage_risk,
            "insufficientData": insufficient_data,
            "dailyBookings": [{"date": k, "tickets": v} for k, v in sorted(daily_series.items())],
        })

    category_comparison = [
        {
            "category": cat,
            "actualSold": info["soldQty"],
            "estimatedDemand": sum(p["projectedTotalDemand"] for p in predictions if p["category"] == cat),
        }
        for cat, info in cat_stats.items()
    ]

    return {
        "ok": True,
        "isEstimate": True,
        "disclaimer": "AI demand predictions are statistical estimates based on historical booking velocity and category fill rates, not guaranteed sales.",
        "insufficientPlatformData": total_db_bookings < 3,
        "predictions": predictions,
        "categoryComparison": category_comparison,
    }


def ai_organizer_insights(conn, all_events, user):
    pred_res = ai_demand_prediction(conn, all_events, user)
    if not pred_res.get("ok"):
        return pred_res

    insights = []
    for p in pred_res["predictions"]:
        ev_id = p["eventId"]
        title = p["eventTitle"]
        if p["expectedTrend"] == "Rising":
            insights.append({
                "type": "growth",
                "eventId": ev_id,
                "eventTitle": title,
                "title": "Rising Booking Momentum",
                "message": f"{title} has increasing booking activity ({p['actualSold']}/{p['totalCapacity']} seats sold). Consider promoting remaining tiers to capture momentum.",
            })
        if p["shortageRisk"]:
            insights.append({
                "type": "shortage",
                "eventId": ev_id,
                "eventTitle": title,
                "title": "Inventory Shortage Alert",
                "message": f"{title} has only {p['availableSeats']} seat(s) left and {p['waitlistSeats']} waiting-list seat request(s).",
            })
        if p["demandLevel"] == "Low" and p["daysRemaining"] > 0 and p["actualSold"] < max(2, round(p["totalCapacity"] * 0.2)):
            insights.append({
                "type": "low_activity",
                "eventId": ev_id,
                "eventTitle": title,
                "title": "Low Booking Activity",
                "message": f"{title} currently has {p['actualSold']}/{p['totalCapacity']} seats booked with {p['daysRemaining']} day(s) remaining. Highlight key speakers or early-bird tiers to boost visibility.",
            })

    # Category demand insight across organizer's own events
    org_id = user.get("organizer_id")
    if user["role"] == "Admin":
        cat_rows = conn.execute(
            "SELECT category, COUNT(*) AS cnt FROM Bookings WHERE status = 'Confirmed' GROUP BY category ORDER BY cnt DESC"
        ).fetchall()
    else:
        cat_rows = conn.execute(
            """
            SELECT b.category, COUNT(*) AS cnt
            FROM Bookings b JOIN Events e ON e.id = b.event_id
            WHERE b.status = 'Confirmed' AND e.organizer_id = ?
            GROUP BY b.category ORDER BY cnt DESC
            """,
            (org_id or -1,),
        ).fetchall()
    if cat_rows:
        top_tier = cat_rows[0]
        insights.append({
            "type": "tier_demand",
            "eventId": None,
            "eventTitle": "All Your Events",
            "title": "Top Performing Seat Tier",
            "message": f"{top_tier['category']} is your highest-demanded ticket tier ({top_tier['cnt']} confirmed booking(s)).",
        })

    if not insights:
        insights.append({
            "type": "info",
            "eventId": None,
            "eventTitle": "Portfolio",
            "title": "Insufficient Booking Activity",
            "message": "Create events and record bookings to unlock velocity, tier-demand, and shortage insights.",
        })

    return {
        "ok": True,
        "insights": insights,
        "predictions": pred_res["predictions"],
        "disclaimer": pred_res["disclaimer"],
    }
