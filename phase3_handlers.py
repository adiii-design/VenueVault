"""
VenueVault — Phase 3 Backend Handlers
QR Ticket Verification, Organizer Dashboard & Analytics, Admin Dashboard & RBAC.
Imported and invoked by db_bridge.py.
"""

from datetime import datetime, timezone
import secrets


def _utc_now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def _require_role(user, roles):
    if not user or user.get("role") not in roles:
        return {"ok": False, "status": 403, "error": "Access denied: insufficient permissions."}
    return None


def _can_manage_event(user, organizer_id):
    if user["role"] == "Admin":
        return True
    return user["role"] == "Organizer" and user.get("organizer_id") == organizer_id


def _provision_custom_venue_and_event_seats(conn, venue_name, city, gen_seats, vip_seats, pre_seats, gen_price, vip_price, pre_price):
    total_cap = gen_seats + vip_seats + pre_seats
    existing = conn.execute("SELECT id, capacity FROM Venues WHERE lower(name) = lower(?)", (venue_name,)).fetchone()
    if existing and existing["capacity"] == total_cap:
        venue_id = existing["id"]
    else:
        unique_name = venue_name if not existing else f"{venue_name} ({total_cap} Cap)"
        idx = 2
        while conn.execute("SELECT id FROM Venues WHERE lower(name) = lower(?)", (unique_name,)).fetchone():
            unique_name = f"{venue_name} ({total_cap} Cap #{idx})"
            idx += 1
        cols = 10
        rows = max(1, (total_cap + cols - 1) // cols)
        cur = conn.execute(
            "INSERT INTO Venues (name, city, address, capacity, layout_rows, layout_cols) VALUES (?, ?, ?, ?, ?, ?)",
            (unique_name, city, f"{unique_name}, {city}", total_cap, rows, cols),
        )
        venue_id = cur.lastrowid

    existing_seats = conn.execute("SELECT COUNT(*) FROM Seats WHERE venue_id = ?", (venue_id,)).fetchone()[0]
    if existing_seats == 0:
        seat_num = 1
        for cat, count in (("Premium", pre_seats), ("VIP", vip_seats), ("General", gen_seats)):
            for _ in range(count):
                r_idx = (seat_num - 1) // 10
                c_idx = ((seat_num - 1) % 10) + 1
                row_lbl = chr(65 + (r_idx % 26))
                seat_lbl = f"{row_lbl}{c_idx}"
                conn.execute(
                    """
                    INSERT INTO Seats (venue_id, seat_number, seat_label, row_label, col_number, default_category)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (venue_id, seat_num, seat_lbl, row_lbl, c_idx, cat),
                )
                seat_num += 1

    return venue_id, total_cap


def handle_phase3_action(action, data, conn, user, helpers):
    CATEGORIES = helpers["CATEGORIES"]
    EVENT_CATEGORIES = helpers["EVENT_CATEGORIES"]
    hash_qr_token = helpers["hash_qr_token"]
    parse_qr_payload = helpers["parse_qr_payload"]
    compute_ticket_display_status = helpers["compute_ticket_display_status"]
    _get_events_with_inventory = helpers["_get_events_with_inventory"]
    build_state_for_user = helpers["build_state_for_user"]

    # ── MODULE 2: QR TICKET VERIFICATION ────────────────────────────────────
    if action == "verify_ticket":
        err = _require_role(user, ("Organizer", "Admin"))
        if err:
            return err

        raw_qr = (data.get("qrPayload") or data.get("qrToken") or "").strip()
        manual_code = (data.get("ticketCode") or "").strip()
        expected_event_id = int(data.get("eventId") or 0)
        gate_label = (data.get("gateLabel") or "Main Gate").strip()[:60] or "Main Gate"
        method = "manual" if (manual_code and not raw_qr) or data.get("method") == "manual" else "qr"

        parsed_code, parsed_token = parse_qr_payload(raw_qr)
        if not parsed_token and not manual_code:
            return {"ok": False, "status": 400, "error": "Please scan a QR code or enter a Ticket ID."}

        conn.execute("BEGIN IMMEDIATE")
        try:
            if parsed_token:
                t_hash = hash_qr_token(parsed_token)
                row = conn.execute(
                    """
                    SELECT t.*, b.booking_code, b.status AS booking_status, b.qty AS booking_qty,
                           e.title AS event_title, e.event_date, e.event_time, e.location,
                           e.organizer_id, COALESCE(e.event_status, 'active') AS event_status,
                           v.name AS venue_name,
                           u.first_name, u.last_name, u.email AS customer_email
                    FROM Tickets t
                    JOIN Bookings b ON b.id = t.booking_id
                    JOIN Events e ON e.id = t.event_id
                    JOIN Venues v ON v.id = e.venue_id
                    JOIN Users u ON u.id = t.user_id
                    WHERE t.qr_token_hash = ? OR t.qr_token = ?
                    """,
                    (t_hash, parsed_token),
                ).fetchone()
                if row and parsed_code and row["ticket_code"].upper() != parsed_code.upper():
                    row = None
            else:
                row = conn.execute(
                    """
                    SELECT t.*, b.booking_code, b.status AS booking_status, b.qty AS booking_qty,
                           e.title AS event_title, e.event_date, e.event_time, e.location,
                           e.organizer_id, COALESCE(e.event_status, 'active') AS event_status,
                           v.name AS venue_name,
                           u.first_name, u.last_name, u.email AS customer_email
                    FROM Tickets t
                    JOIN Bookings b ON b.id = t.booking_id
                    JOIN Events e ON e.id = t.event_id
                    JOIN Venues v ON v.id = e.venue_id
                    JOIN Users u ON u.id = t.user_id
                    WHERE upper(t.ticket_code) = upper(?)
                    """,
                    (manual_code,),
                ).fetchone()

            if not row:
                conn.execute("ROLLBACK")
                return {"ok": False, "status": 404, "code": "INVALID_TICKET", "error": "Invalid ticket: No matching ticket found."}

            if not _can_manage_event(user, row["organizer_id"]):
                conn.execute("ROLLBACK")
                return {"ok": False, "status": 403, "code": "FORBIDDEN", "error": "Access denied: You are not authorized to verify tickets for this event."}

            if expected_event_id and row["event_id"] != expected_event_id:
                conn.execute("ROLLBACK")
                return {
                    "ok": False,
                    "status": 400,
                    "code": "WRONG_EVENT",
                    "error": f"Wrong event: This ticket belongs to '{row['event_title']}', not the selected event.",
                }

            if row["booking_status"] == "Cancelled" or row["status"] == "Cancelled":
                conn.execute("ROLLBACK")
                return {"ok": False, "status": 409, "code": "CANCELLED", "error": f"Ticket rejected: {row['ticket_code']} has been cancelled."}

            if row["event_status"] in ("cancelled", "suspended"):
                conn.execute("ROLLBACK")
                return {"ok": False, "status": 409, "code": "EVENT_INACTIVE", "error": f"Ticket rejected: Event is currently {row['event_status']}."}

            if row["status"] in ("Checked-In", "Used"):
                ck = conn.execute("SELECT checkin_time, gate_label FROM Checkins WHERE ticket_id = ?", (row["id"],)).fetchone()
                when = ck["checkin_time"] if ck else (row["checked_in_at"] or "earlier")
                gate = ck["gate_label"] if ck else gate_label
                conn.execute("ROLLBACK")
                return {
                    "ok": False,
                    "status": 409,
                    "code": "ALREADY_USED",
                    "error": f"Already used: Ticket {row['ticket_code']} was already checked in at {when} ({gate}).",
                }

            today_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")
            if row["event_date"] < today_str:
                conn.execute("ROLLBACK")
                return {"ok": False, "status": 409, "code": "EXPIRED", "error": f"Ticket expired: Event date ({row['event_date']}) has passed."}

            now_s = _utc_now()
            upd = conn.execute(
                """
                UPDATE Tickets
                SET status = 'Checked-In', checked_in_at = ?
                WHERE id = ? AND status IN ('Active', 'Valid')
                """,
                (now_s, row["id"]),
            )
            if upd.rowcount != 1:
                conn.execute("ROLLBACK")
                return {"ok": False, "status": 409, "code": "ALREADY_USED", "error": "Already used: Concurrent check-in blocked."}

            conn.execute(
                """
                INSERT INTO Checkins (ticket_id, event_id, checked_in_by, checkin_time, gate_label, verification_method, status)
                VALUES (?, ?, ?, ?, ?, ?, 'checked_in')
                """,
                (row["id"], row["event_id"], user["id"], now_s, gate_label, method),
            )
            staff_name = f"{user['first_name']} {user['last_name']}".strip()
            conn.execute(
                """
                INSERT INTO Activity_Logs (user_id, event_id, action, actor_name, role, details, created_at)
                VALUES (?, ?, 'Checked-In', ?, ?, ?, ?)
                """,
                (
                    user["id"],
                    row["event_id"],
                    staff_name,
                    user["role"],
                    f"{row['ticket_code']} · {row['event_title']} · Seat #{row['seat_number']} ({gate_label})",
                    now_s,
                ),
            )
            conn.execute("COMMIT")
        except Exception:
            conn.execute("ROLLBACK")
            raise

        customer_name = f"{row['first_name']} {row['last_name']}".strip()
        return {
            "ok": True,
            "message": f"Check-in successful for {customer_name} (Seat #{row['seat_number']}).",
            "verification": {
                "ticketId": row["id"],
                "ticketCode": row["ticket_code"],
                "bookingCode": row["booking_code"],
                "eventId": row["event_id"],
                "eventTitle": row["event_title"],
                "eventDate": row["event_date"],
                "eventTime": row["event_time"],
                "venue": row["venue_name"],
                "location": row["location"],
                "customerName": customer_name,
                "customerEmail": row["customer_email"],
                "category": row["category"],
                "seatNumber": row["seat_number"],
                "bookingQty": row["booking_qty"],
                "status": "Used",
                "checkinTime": now_s,
                "gateLabel": gate_label,
                "method": method,
            },
        }

    if action == "organizer_checkins":
        err = _require_role(user, ("Organizer", "Admin"))
        if err:
            return err
        event_id = int(data.get("eventId") or 0)
        if event_id:
            ev = conn.execute("SELECT organizer_id FROM Events WHERE id = ?", (event_id,)).fetchone()
            if not ev:
                return {"ok": False, "status": 404, "error": "Event not found."}
            if not _can_manage_event(user, ev["organizer_id"]):
                return {"ok": False, "status": 403, "error": "Access denied."}
            rows = conn.execute(
                """
                SELECT c.id, c.checkin_time, c.gate_label, COALESCE(c.verification_method, 'qr') AS method,
                       t.ticket_code, t.seat_number, t.category,
                       b.booking_code, e.id AS event_id, e.title AS event_title,
                       u.first_name, u.last_name, u.email AS customer_email,
                       s.first_name AS staff_first, s.last_name AS staff_last
                FROM Checkins c
                JOIN Tickets t ON t.id = c.ticket_id
                JOIN Bookings b ON b.id = t.booking_id
                JOIN Events e ON e.id = c.event_id
                JOIN Users u ON u.id = t.user_id
                JOIN Users s ON s.id = c.checked_in_by
                WHERE c.event_id = ?
                ORDER BY c.id DESC LIMIT 50
                """,
                (event_id,),
            ).fetchall()
        elif user["role"] == "Admin":
            rows = conn.execute(
                """
                SELECT c.id, c.checkin_time, c.gate_label, COALESCE(c.verification_method, 'qr') AS method,
                       t.ticket_code, t.seat_number, t.category,
                       b.booking_code, e.id AS event_id, e.title AS event_title,
                       u.first_name, u.last_name, u.email AS customer_email,
                       s.first_name AS staff_first, s.last_name AS staff_last
                FROM Checkins c
                JOIN Tickets t ON t.id = c.ticket_id
                JOIN Bookings b ON b.id = t.booking_id
                JOIN Events e ON e.id = c.event_id
                JOIN Users u ON u.id = t.user_id
                JOIN Users s ON s.id = c.checked_in_by
                ORDER BY c.id DESC LIMIT 50
                """
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT c.id, c.checkin_time, c.gate_label, COALESCE(c.verification_method, 'qr') AS method,
                       t.ticket_code, t.seat_number, t.category,
                       b.booking_code, e.id AS event_id, e.title AS event_title,
                       u.first_name, u.last_name, u.email AS customer_email,
                       s.first_name AS staff_first, s.last_name AS staff_last
                FROM Checkins c
                JOIN Tickets t ON t.id = c.ticket_id
                JOIN Bookings b ON b.id = t.booking_id
                JOIN Events e ON e.id = c.event_id
                JOIN Users u ON u.id = t.user_id
                JOIN Users s ON s.id = c.checked_in_by
                WHERE e.organizer_id = ?
                ORDER BY c.id DESC LIMIT 50
                """,
                (user.get("organizer_id") or -1,),
            ).fetchall()

        return {
            "ok": True,
            "checkins": [
                {
                    "id": r["id"],
                    "ticketCode": r["ticket_code"],
                    "bookingCode": r["booking_code"],
                    "eventId": r["event_id"],
                    "eventTitle": r["event_title"],
                    "seatNumber": r["seat_number"],
                    "category": r["category"],
                    "customerName": f"{r['first_name']} {r['last_name']}".strip(),
                    "customerEmail": r["customer_email"],
                    "checkedInBy": f"{r['staff_first']} {r['staff_last']}".strip(),
                    "checkinTime": r["checkin_time"],
                    "gateLabel": r["gate_label"],
                    "method": r["method"],
                }
                for r in rows
            ],
        }

    # ── MODULE 3: ORGANIZER DASHBOARD & EVENT MANAGEMENT ────────────────────
    if action == "organizer_dashboard":
        err = _require_role(user, ("Organizer", "Admin"))
        if err:
            return err

        all_events = _get_events_with_inventory(conn, approved_only=False, viewer_user=user)
        if user["role"] == "Admin":
            my_events = all_events
            scope_where = "1=1"
            scope_params = ()
        else:
            org_id = user.get("organizer_id") or -1
            my_events = [e for e in all_events if e["organizerId"] == org_id]
            scope_where = "e.organizer_id = ?"
            scope_params = (org_id,)

        today_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        upcoming_events = sum(1 for e in my_events if e["date"] >= today_str and e.get("lifecycleStatus") == "active")
        available_seats = sum(e["availableSeatsCount"] for e in my_events if e.get("lifecycleStatus") == "active")

        b_row = conn.execute(
            f"""
            SELECT COUNT(*) AS confirmed_bookings, COALESCE(SUM(b.qty), 0) AS tickets_sold
            FROM Bookings b
            JOIN Events e ON e.id = b.event_id
            WHERE b.status = 'Confirmed' AND {scope_where}
            """,
            scope_params,
        ).fetchone()

        ck_count = conn.execute(
            f"""
            SELECT COUNT(*) FROM Checkins c
            JOIN Events e ON e.id = c.event_id
            WHERE {scope_where}
            """,
            scope_params,
        ).fetchone()[0]

        wait_count = conn.execute(
            f"""
            SELECT COUNT(*) FROM Waitlist w
            JOIN Events e ON e.id = w.event_id
            WHERE w.status = 'waiting' AND {scope_where}
            """,
            scope_params,
        ).fetchone()[0]

        rev_row = conn.execute(
            f"""
            SELECT COALESCE(SUM(p.amount), 0) AS revenue, COUNT(p.id) AS paid_count
            FROM Payments p
            JOIN Bookings b ON b.id = p.booking_id
            JOIN Events e ON e.id = b.event_id
            WHERE p.payment_status = 'paid' AND {scope_where}
            """,
            scope_params,
        ).fetchone()

        # Enrich each event with checkins & revenue
        ev_ck = {
            r["event_id"]: r["cnt"]
            for r in conn.execute(
                f"SELECT c.event_id, COUNT(*) AS cnt FROM Checkins c JOIN Events e ON e.id = c.event_id WHERE {scope_where} GROUP BY c.event_id",
                scope_params,
            ).fetchall()
        }
        ev_wait = {
            r["event_id"]: r["cnt"]
            for r in conn.execute(
                f"SELECT w.event_id, COUNT(*) AS cnt FROM Waitlist w JOIN Events e ON e.id = w.event_id WHERE w.status = 'waiting' AND {scope_where} GROUP BY w.event_id",
                scope_params,
            ).fetchall()
        }
        for e in my_events:
            e["checkinsCount"] = ev_ck.get(e["id"], 0)
            e["waitlistCount"] = ev_wait.get(e["id"], 0)

        return {
            "ok": True,
            "stats": {
                "totalEvents": len(my_events),
                "upcomingEvents": upcoming_events,
                "ticketsSold": b_row["tickets_sold"] or 0,
                "availableSeats": available_seats,
                "confirmedBookings": b_row["confirmed_bookings"] or 0,
                "totalCheckins": ck_count,
                "waitlistCount": wait_count,
                "simulatedRevenue": rev_row["revenue"] or 0,
                "hasPaymentRecords": (rev_row["paid_count"] or 0) > 0,
            },
            "events": my_events,
        }

    if action == "organizer_create_event":
        err = _require_role(user, ("Organizer", "Admin"))
        if err:
            return err

        org_id = user.get("organizer_id")
        if user["role"] == "Organizer":
            org_row = conn.execute("SELECT id, verified_status FROM Organizers WHERE id = ?", (org_id,)).fetchone()
            if not org_row:
                return {"ok": False, "status": 403, "error": "Organizer profile not found."}
            if org_row["verified_status"] == "suspended":
                return {"ok": False, "status": 403, "error": "Your organizer account is suspended."}
        elif not org_id:
            first_org = conn.execute("SELECT id FROM Organizers ORDER BY id ASC LIMIT 1").fetchone()
            org_id = first_org["id"] if first_org else None
            if not org_id:
                return {"ok": False, "status": 400, "error": "No organizer profile exists."}

        title = (data.get("title") or "").strip()[:140]
        category = (data.get("category") or "Technology").strip()
        event_date = (data.get("date") or data.get("eventDate") or "").strip()
        event_time = (data.get("time") or data.get("eventTime") or "10:00 AM").strip()
        venue_name = (data.get("venue") or data.get("venueName") or "").strip()[:100]
        location = (data.get("location") or "").strip()[:80]
        description = (data.get("description") or "").strip()[:1500]
        poster_url = (data.get("posterUrl") or "").strip()[:300]
        gen_price = max(0, int(data.get("generalPrice") or 500))
        vip_price = max(0, int(data.get("vipPrice") or 1500))
        pre_price = max(0, int(data.get("premiumPrice") or 2500))
        gen_seats = max(0, int(data.get("generalSeats") if data.get("generalSeats") is not None else 25))
        vip_seats = max(0, int(data.get("vipSeats") if data.get("vipSeats") is not None else 15))
        pre_seats = max(0, int(data.get("premiumSeats") if data.get("premiumSeats") is not None else 10))
        rule_mode = (data.get("priorityRuleMode") or "organizer_tiers").strip()
        if rule_mode not in ("organizer_tiers", "strict_fifo", "loyalty_first"):
            rule_mode = "organizer_tiers"

        if not title or not event_date or not venue_name or not location:
            return {"ok": False, "status": 400, "error": "Title, date, venue name, and location are required."}
        if category not in EVENT_CATEGORIES:
            return {"ok": False, "status": 400, "error": "Invalid event category."}
        total_seats = gen_seats + vip_seats + pre_seats
        if total_seats < 5 or total_seats > 500:
            return {"ok": False, "status": 400, "error": "Total capacity must be between 5 and 500 seats."}

        conn.execute("BEGIN IMMEDIATE")
        try:
            dup = conn.execute("SELECT id FROM Events WHERE lower(title) = lower(?)", (title,)).fetchone()
            if dup:
                conn.execute("ROLLBACK")
                return {"ok": False, "status": 409, "error": "An event with this title already exists."}

            venue_id, total_cap = _provision_custom_venue_and_event_seats(
                conn, venue_name, location, gen_seats, vip_seats, pre_seats, gen_price, vip_price, pre_price
            )
            cur = conn.execute(
                """
                INSERT INTO Events (
                  organizer_id, venue_id, title, category, event_date, event_time,
                  location, description, poster_url, general_price, vip_price, premium_price,
                  total_capacity, general_seats, vip_seats, premium_seats,
                  priority_rule_mode, featured, approval_status, event_status
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'approved', 'active')
                """,
                (
                    org_id, venue_id, title, category, event_date, event_time,
                    location, description, poster_url, gen_price, vip_price, pre_price,
                    total_cap, gen_seats, vip_seats, pre_seats,
                    rule_mode, 1 if data.get("featured") else 0,
                ),
            )
            ev_id = cur.lastrowid

            # Provision Event_Seats from venue Seats
            seat_rows = conn.execute("SELECT id, seat_number, default_category FROM Seats WHERE venue_id = ? ORDER BY seat_number ASC", (venue_id,)).fetchall()
            price_map = {"General": gen_price, "VIP": vip_price, "Premium": pre_price}
            for s in seat_rows:
                conn.execute(
                    """
                    INSERT INTO Event_Seats (event_id, seat_id, seat_number, category, price, status)
                    VALUES (?, ?, ?, ?, ?, 'available')
                    """,
                    (ev_id, s["id"], s["seat_number"], s["default_category"], price_map[s["default_category"]]),
                )

            actor = f"{user['first_name']} {user['last_name']}".strip()
            conn.execute(
                """
                INSERT INTO Activity_Logs (user_id, event_id, action, actor_name, role, details, created_at)
                VALUES (?, ?, 'Event Created', ?, ?, ?, ?)
                """,
                (user["id"], ev_id, actor, user["role"], f"{title} ({total_cap} seats)", _utc_now()),
            )
            conn.execute("COMMIT")
        except Exception:
            conn.execute("ROLLBACK")
            raise

        return {"ok": True, "eventId": ev_id, "state": build_state_for_user(conn, user, ev_id)}

    if action == "organizer_update_event":
        err = _require_role(user, ("Organizer", "Admin"))
        if err:
            return err
        event_id = int(data.get("eventId") or data.get("id") or 0)
        if not event_id:
            return {"ok": False, "status": 400, "error": "eventId is required."}

        conn.execute("BEGIN IMMEDIATE")
        try:
            ev = conn.execute("SELECT * FROM Events WHERE id = ?", (event_id,)).fetchone()
            if not ev:
                conn.execute("ROLLBACK")
                return {"ok": False, "status": 404, "error": "Event not found."}
            if not _can_manage_event(user, ev["organizer_id"]):
                conn.execute("ROLLBACK")
                return {"ok": False, "status": 403, "error": "Access denied: You can edit only your own events."}

            title = (data.get("title") or ev["title"]).strip()[:140]
            category = (data.get("category") or ev["category"]).strip()
            event_date = (data.get("date") or data.get("eventDate") or ev["event_date"]).strip()
            event_time = (data.get("time") or data.get("eventTime") or ev["event_time"]).strip()
            location = (data.get("location") or ev["location"]).strip()[:80]
            description = (data.get("description") if data.get("description") is not None else ev["description"]).strip()[:1500]
            poster_url = (data.get("posterUrl") if data.get("posterUrl") is not None else ev["poster_url"]).strip()[:300]
            gen_price = max(0, int(data.get("generalPrice") if data.get("generalPrice") is not None else ev["general_price"]))
            vip_price = max(0, int(data.get("vipPrice") if data.get("vipPrice") is not None else ev["vip_price"]))
            pre_price = max(0, int(data.get("premiumPrice") if data.get("premiumPrice") is not None else ev["premium_price"]))
            rule_mode = (data.get("priorityRuleMode") or ev["priority_rule_mode"]).strip()
            if rule_mode not in ("organizer_tiers", "strict_fifo", "loyalty_first"):
                rule_mode = ev["priority_rule_mode"]

            if category not in EVENT_CATEGORIES:
                conn.execute("ROLLBACK")
                return {"ok": False, "status": 400, "error": "Invalid event category."}

            conn.execute(
                """
                UPDATE Events
                SET title = ?, category = ?, event_date = ?, event_time = ?, location = ?,
                    description = ?, poster_url = ?, general_price = ?, vip_price = ?, premium_price = ?,
                    priority_rule_mode = ?
                WHERE id = ?
                """,
                (title, category, event_date, event_time, location, description, poster_url, gen_price, vip_price, pre_price, rule_mode, event_id),
            )
            conn.execute("UPDATE Event_Seats SET price = ? WHERE event_id = ? AND category = 'General' AND status = 'available'", (gen_price, event_id))
            conn.execute("UPDATE Event_Seats SET price = ? WHERE event_id = ? AND category = 'VIP' AND status = 'available'", (vip_price, event_id))
            conn.execute("UPDATE Event_Seats SET price = ? WHERE event_id = ? AND category = 'Premium' AND status = 'available'", (pre_price, event_id))

            actor = f"{user['first_name']} {user['last_name']}".strip()
            conn.execute(
                """
                INSERT INTO Activity_Logs (user_id, event_id, action, actor_name, role, details, created_at)
                VALUES (?, ?, 'Event Updated', ?, ?, ?, ?)
                """,
                (user["id"], event_id, actor, user["role"], title, _utc_now()),
            )
            conn.execute("COMMIT")
        except Exception:
            conn.execute("ROLLBACK")
            raise

        return {"ok": True, "eventId": event_id, "state": build_state_for_user(conn, user, event_id)}

    if action == "organizer_cancel_or_delete_event":
        err = _require_role(user, ("Organizer", "Admin"))
        if err:
            return err
        event_id = int(data.get("eventId") or data.get("id") or 0)
        mode = (data.get("mode") or "cancel").strip().lower()

        conn.execute("BEGIN IMMEDIATE")
        try:
            ev = conn.execute("SELECT * FROM Events WHERE id = ?", (event_id,)).fetchone()
            if not ev:
                conn.execute("ROLLBACK")
                return {"ok": False, "status": 404, "error": "Event not found."}
            if not _can_manage_event(user, ev["organizer_id"]):
                conn.execute("ROLLBACK")
                return {"ok": False, "status": 403, "error": "Access denied: You can manage only your own events."}

            confirmed_cnt = conn.execute("SELECT COUNT(*) FROM Bookings WHERE event_id = ? AND status = 'Confirmed'", (event_id,)).fetchone()[0]
            if mode == "delete":
                if confirmed_cnt > 0:
                    conn.execute("ROLLBACK")
                    return {
                        "ok": False,
                        "status": 409,
                        "error": f"Cannot delete '{ev['title']}' because {confirmed_cnt} confirmed booking(s) exist. Cancel the event instead.",
                    }
                conn.execute("DELETE FROM Events WHERE id = ?", (event_id,))
                actor = f"{user['first_name']} {user['last_name']}".strip()
                conn.execute(
                    "INSERT INTO Activity_Logs (user_id, action, actor_name, role, details, created_at) VALUES (?, 'Event Deleted', ?, ?, ?, ?)",
                    (user["id"], actor, user["role"], ev["title"], _utc_now()),
                )
                conn.execute("COMMIT")
                return {"ok": True, "deleted": True, "state": build_state_for_user(conn, user)}

            # Cancel event + notify attendees
            now_s = _utc_now()
            conn.execute("UPDATE Events SET event_status = 'cancelled' WHERE id = ?", (event_id,))
            affected_users = conn.execute(
                "SELECT DISTINCT user_id FROM Bookings WHERE event_id = ? AND status = 'Confirmed'",
                (event_id,),
            ).fetchall()
            conn.execute("UPDATE Bookings SET status = 'Cancelled', cancelled_at = ? WHERE event_id = ? AND status = 'Confirmed'", (now_s, event_id))
            conn.execute("UPDATE Tickets SET status = 'Cancelled' WHERE event_id = ? AND status IN ('Active', 'Valid')", (event_id,))
            conn.execute(
                "UPDATE Payments SET payment_status = 'refunded' WHERE booking_id IN (SELECT id FROM Bookings WHERE event_id = ?) AND payment_status = 'paid'",
                (event_id,),
            )
            conn.execute("UPDATE Event_Seats SET status = 'available', booking_id = NULL WHERE event_id = ?", (event_id,))
            conn.execute("UPDATE Waitlist SET status = 'cancelled' WHERE event_id = ? AND status = 'waiting'", (event_id,))
            for u_row in affected_users:
                conn.execute(
                    "INSERT INTO Notifications (user_id, event_id, title, message, type, unread, created_at) VALUES (?, ?, 'Event Cancelled', ?, 'warning', 1, ?)",
                    (u_row["user_id"], event_id, f"{ev['title']} has been cancelled by the organizer. Your simulated payment has been refunded.", now_s),
                )
            actor = f"{user['first_name']} {user['last_name']}".strip()
            conn.execute(
                "INSERT INTO Activity_Logs (user_id, event_id, action, actor_name, role, details, created_at) VALUES (?, ?, 'Event Cancelled', ?, ?, ?, ?)",
                (user["id"], event_id, actor, user["role"], f"{ev['title']} ({confirmed_cnt} bookings cancelled)", now_s),
            )
            conn.execute("COMMIT")
        except Exception:
            conn.execute("ROLLBACK")
            raise

        return {"ok": True, "cancelled": True, "state": build_state_for_user(conn, user)}

    if action == "organizer_bookings":
        err = _require_role(user, ("Organizer", "Admin"))
        if err:
            return err
        event_id = int(data.get("eventId") or 0)
        category = (data.get("category") or "all").strip()
        status_f = (data.get("status") or "all").strip()
        date_f = (data.get("date") or "").strip()
        q = (data.get("q") or "").strip().lower()

        where = ["1=1"]
        params = []
        if user["role"] == "Organizer":
            where.append("e.organizer_id = ?")
            params.append(user.get("organizer_id") or -1)
        if event_id:
            where.append("b.event_id = ?")
            params.append(event_id)
        if category and category != "all":
            where.append("b.category = ?")
            params.append(category)
        if status_f and status_f != "all":
            where.append("b.status = ?")
            params.append(status_f)
        if date_f:
            where.append("substr(b.created_at, 1, 10) = ?")
            params.append(date_f)

        rows = conn.execute(
            f"""
            SELECT b.*, e.title AS event_title, e.event_date, e.event_time,
                   u.first_name, u.last_name, u.email AS customer_email, u.phone AS customer_phone,
                   p.payment_status, p.payment_method
            FROM Bookings b
            JOIN Events e ON e.id = b.event_id
            JOIN Users u ON u.id = b.user_id
            LEFT JOIN Payments p ON p.booking_id = b.id
            WHERE {' AND '.join(where)}
            ORDER BY b.id DESC LIMIT 200
            """,
            params,
        ).fetchall()

        booking_ids = [r["id"] for r in rows]
        tickets_map = {}
        if booking_ids:
            ph = ",".join("?" for _ in booking_ids)
            for t in conn.execute(f"SELECT id, booking_id, ticket_code, seat_number, status, checked_in_at FROM Tickets WHERE booking_id IN ({ph}) ORDER BY seat_number ASC", booking_ids).fetchall():
                tickets_map.setdefault(t["booking_id"], []).append(dict(t))

        out = []
        for r in rows:
            cust_name = f"{r['first_name']} {r['last_name']}".strip()
            if q and not (
                q in cust_name.lower()
                or q in r["customer_email"].lower()
                or q in r["booking_code"].lower()
                or q in r["event_title"].lower()
            ):
                continue
            t_list = tickets_map.get(r["id"], [])
            t_statuses = [compute_ticket_display_status(t["status"], r["event_date"], r["status"]) for t in t_list]
            summary_ticket_status = "Used" if t_statuses and all(s == "Used" for s in t_statuses) else ("Cancelled" if r["status"] == "Cancelled" else (t_statuses[0] if t_statuses else "Valid"))
            out.append(
                {
                    "id": r["id"],
                    "bookingCode": r["booking_code"],
                    "customerName": cust_name,
                    "customerEmail": r["customer_email"],
                    "customerPhone": r["customer_phone"],
                    "eventId": r["event_id"],
                    "eventTitle": r["event_title"],
                    "eventDate": r["event_date"],
                    "category": r["category"],
                    "qty": r["qty"],
                    "seatNumbers": ", ".join(str(t["seat_number"]) for t in t_list),
                    "totalAmount": r["total_amount"],
                    "bookingStatus": r["status"],
                    "ticketStatus": summary_ticket_status,
                    "paymentStatus": r["payment_status"] or "pending",
                    "bookedAt": r["created_at"],
                    "tickets": [
                        {
                            "ticketCode": t["ticket_code"],
                            "seatNumber": t["seat_number"],
                            "displayStatus": compute_ticket_display_status(t["status"], r["event_date"], r["status"]),
                            "checkedInAt": t["checked_in_at"],
                        }
                        for t in t_list
                    ],
                }
            )
        return {"ok": True, "bookings": out}

    if action == "organizer_event_analytics":
        err = _require_role(user, ("Organizer", "Admin"))
        if err:
            return err
        event_id = int(data.get("eventId") or 0)
        ev = conn.execute(
            "SELECT e.*, v.name AS venue_name FROM Events e JOIN Venues v ON v.id = e.venue_id WHERE e.id = ?",
            (event_id,),
        ).fetchone()
        if not ev:
            return {"ok": False, "status": 404, "error": "Event not found."}
        if not _can_manage_event(user, ev["organizer_id"]):
            return {"ok": False, "status": 403, "error": "Access denied: You can view analytics only for your own events."}

        seat_counts = conn.execute(
            """
            SELECT category,
                   COUNT(*) AS total,
                   SUM(CASE WHEN status = 'available' THEN 1 ELSE 0 END) AS remaining,
                   SUM(CASE WHEN status = 'booked' THEN 1 ELSE 0 END) AS sold
            FROM Event_Seats WHERE event_id = ? GROUP BY category
            """,
            (event_id,),
        ).fetchall()

        cat_rev = {
            r["category"]: r["rev"] or 0
            for r in conn.execute(
                """
                SELECT b.category, COALESCE(SUM(p.amount), 0) AS rev
                FROM Bookings b
                JOIN Payments p ON p.booking_id = b.id
                WHERE b.event_id = ? AND b.status = 'Confirmed' AND p.payment_status = 'paid'
                GROUP BY b.category
                """,
                (event_id,),
            ).fetchall()
        }

        cat_ck = {
            r["category"]: r["cnt"] or 0
            for r in conn.execute(
                "SELECT category, COUNT(*) AS cnt FROM Tickets WHERE event_id = ? AND status IN ('Checked-In', 'Used') GROUP BY category",
                (event_id,),
            ).fetchall()
        }

        category_breakdown = []
        total_sold = 0
        total_rem = 0
        total_cap = 0
        total_ck = 0
        total_rev = 0
        for sc in seat_counts:
            sold = sc["sold"] or 0
            rem = sc["remaining"] or 0
            tot = sc["total"] or 0
            ck = cat_ck.get(sc["category"], 0)
            rev = cat_rev.get(sc["category"], 0)
            total_sold += sold
            total_rem += rem
            total_cap += tot
            total_ck += ck
            total_rev += rev
            category_breakdown.append(
                {
                    "category": sc["category"],
                    "sold": sold,
                    "remaining": rem,
                    "total": tot,
                    "checkins": ck,
                    "revenue": rev,
                }
            )

        trends = [
            {"date": r["d"], "bookings": r["cnt"], "tickets": r["qty_sum"] or 0}
            for r in conn.execute(
                """
                SELECT substr(created_at, 1, 10) AS d, COUNT(*) AS cnt, SUM(qty) AS qty_sum
                FROM Bookings
                WHERE event_id = ? AND status = 'Confirmed'
                GROUP BY substr(created_at, 1, 10)
                ORDER BY d ASC
                """,
                (event_id,),
            ).fetchall()
        ]

        attendees = [
            {
                "ticketCode": r["ticket_code"],
                "bookingCode": r["booking_code"],
                "customerName": f"{r['first_name']} {r['last_name']}".strip(),
                "customerEmail": r["customer_email"],
                "category": r["category"],
                "seatNumber": r["seat_number"],
                "status": compute_ticket_display_status(r["status"], ev["event_date"], r["booking_status"]),
                "checkedInAt": r["checked_in_at"],
            }
            for r in conn.execute(
                """
                SELECT t.ticket_code, t.category, t.seat_number, t.status, t.checked_in_at,
                       b.booking_code, b.status AS booking_status,
                       u.first_name, u.last_name, u.email AS customer_email
                FROM Tickets t
                JOIN Bookings b ON b.id = t.booking_id
                JOIN Users u ON u.id = t.user_id
                WHERE t.event_id = ? AND b.status = 'Confirmed'
                ORDER BY t.seat_number ASC
                """,
                (event_id,),
            ).fetchall()
        ]

        waitlist_rows = [
            {
                "id": w["id"],
                "name": f"{w['first_name']} {w['last_name']}".strip(),
                "email": w["email"],
                "category": w["seat_category"],
                "qty": w["qty"],
                "priorityReason": w["priority_reason"],
                "joinedAt": w["joined_at"],
            }
            for w in conn.execute(
                """
                SELECT w.*, u.first_name, u.last_name, u.email
                FROM Waitlist w JOIN Users u ON u.id = w.user_id
                WHERE w.event_id = ? AND w.status = 'waiting'
                ORDER BY w.priority DESC, w.id ASC
                """,
                (event_id,),
            ).fetchall()
        ]

        attendance_pct = round((total_ck / total_sold) * 100, 1) if total_sold > 0 else 0.0
        return {
            "ok": True,
            "analytics": {
                "eventId": ev["id"],
                "eventTitle": ev["title"],
                "eventDate": ev["event_date"],
                "venue": ev["venue_name"],
                "ticketsSold": total_sold,
                "remainingSeats": total_rem,
                "totalCapacity": total_cap,
                "checkinCount": total_ck,
                "attendancePct": attendance_pct,
                "simulatedRevenue": total_rev,
                "categoryBreakdown": category_breakdown,
                "bookingTrends": trends,
                "attendees": attendees,
                "waitlist": waitlist_rows,
            },
        }

    # ── MODULE 4: ADMIN DASHBOARD ───────────────────────────────────────────
    if action == "admin_dashboard":
        err = _require_role(user, ("Admin",))
        if err:
            return err

        total_users = conn.execute("SELECT COUNT(*) FROM Users").fetchone()[0]
        active_users = conn.execute("SELECT COUNT(*) FROM Users WHERE is_active = 1").fetchone()[0]
        total_organizers = conn.execute("SELECT COUNT(*) FROM Organizers").fetchone()[0]
        total_events = conn.execute("SELECT COUNT(*) FROM Events").fetchone()[0]
        total_bookings = conn.execute("SELECT COUNT(*) FROM Bookings WHERE status = 'Confirmed'").fetchone()[0]
        total_tickets = conn.execute("SELECT COUNT(*) FROM Tickets WHERE status != 'Cancelled'").fetchone()[0]
        total_checkins = conn.execute("SELECT COUNT(*) FROM Checkins").fetchone()[0]
        sim_rev = conn.execute("SELECT COALESCE(SUM(amount), 0) FROM Payments WHERE payment_status = 'paid'").fetchone()[0]

        events_by_cat = [
            {"category": r["category"], "count": r["cnt"]}
            for r in conn.execute("SELECT category, COUNT(*) AS cnt FROM Events GROUP BY category ORDER BY cnt DESC").fetchall()
        ]
        monthly_bookings = [
            {"month": r["m"], "bookings": r["cnt"], "tickets": r["qty_sum"] or 0}
            for r in conn.execute(
                "SELECT substr(created_at, 1, 7) AS m, COUNT(*) AS cnt, SUM(qty) AS qty_sum FROM Bookings WHERE status = 'Confirmed' GROUP BY m ORDER BY m ASC"
            ).fetchall()
        ]
        ticket_sales = [
            {"category": r["category"], "sold": r["cnt"], "checkins": r["ck"] or 0}
            for r in conn.execute(
                """
                SELECT category,
                       COUNT(*) AS cnt,
                       SUM(CASE WHEN status IN ('Checked-In', 'Used') THEN 1 ELSE 0 END) AS ck
                FROM Tickets WHERE status != 'Cancelled' GROUP BY category
                """
            ).fetchall()
        ]
        organizer_activity = [
            {
                "organizerId": r["id"],
                "organizationName": r["organization_name"],
                "verifiedStatus": r["verified_status"],
                "eventsCount": r["ev_cnt"] or 0,
                "bookingsCount": r["bk_cnt"] or 0,
                "checkinsCount": r["ck_cnt"] or 0,
            }
            for r in conn.execute(
                """
                SELECT o.id, o.organization_name, o.verified_status,
                       COUNT(DISTINCT e.id) AS ev_cnt,
                       COUNT(DISTINCT CASE WHEN b.status = 'Confirmed' THEN b.id END) AS bk_cnt,
                       COUNT(DISTINCT c.id) AS ck_cnt
                FROM Organizers o
                LEFT JOIN Events e ON e.organizer_id = o.id
                LEFT JOIN Bookings b ON b.event_id = e.id
                LEFT JOIN Checkins c ON c.event_id = e.id
                GROUP BY o.id
                ORDER BY ev_cnt DESC, o.id ASC
                """
            ).fetchall()
        ]
        platform_activity = [
            {
                "id": r["id"],
                "action": r["action"],
                "actor": r["actor_name"],
                "role": r["role"],
                "details": r["details"],
                "time": r["created_at"],
            }
            for r in conn.execute("SELECT * FROM Activity_Logs ORDER BY id DESC LIMIT 25").fetchall()
        ]

        attendance_pct = round((total_checkins / total_tickets) * 100, 1) if total_tickets > 0 else 0.0
        return {
            "ok": True,
            "overview": {
                "totalUsers": total_users,
                "activeUsers": active_users,
                "totalOrganizers": total_organizers,
                "totalEvents": total_events,
                "totalBookings": total_bookings,
                "totalTicketsIssued": total_tickets,
                "totalCheckins": total_checkins,
                "attendancePct": attendance_pct,
                "simulatedRevenue": sim_rev,
            },
            "reports": {
                "eventsByCategory": events_by_cat,
                "monthlyBookings": monthly_bookings,
                "ticketSales": ticket_sales,
                "organizerActivity": organizer_activity,
                "platformActivity": platform_activity,
            },
        }

    if action == "admin_users":
        err = _require_role(user, ("Admin",))
        if err:
            return err
        role_f = (data.get("role") or "all").strip()
        status_f = (data.get("status") or "all").strip()
        q = (data.get("q") or "").strip().lower()

        rows = conn.execute(
            """
            SELECT u.id, u.first_name, u.last_name, u.email, u.role, u.phone, u.city, u.is_active, u.is_verified, u.created_at,
                   o.id AS organizer_id, o.organization_name, o.verified_status
            FROM Users u
            LEFT JOIN Organizers o ON o.user_id = u.id
            ORDER BY u.id ASC
            """
        ).fetchall()

        users_out = []
        for r in rows:
            full_name = f"{r['first_name']} {r['last_name']}".strip()
            if role_f != "all" and r["role"] != role_f:
                continue
            if status_f == "active" and not r["is_active"]:
                continue
            if status_f == "inactive" and r["is_active"]:
                continue
            if q and not (q in full_name.lower() or q in r["email"].lower() or q in (r["organization_name"] or "").lower()):
                continue
            users_out.append(
                {
                    "id": r["id"],
                    "name": full_name,
                    "email": r["email"],
                    "role": r["role"],
                    "phone": r["phone"],
                    "city": r["city"],
                    "isActive": bool(r["is_active"]),
                    "isVerified": bool(r["is_verified"]),
                    "organizerId": r["organizer_id"],
                    "organizationName": r["organization_name"],
                    "organizerStatus": r["verified_status"],
                    "createdAt": r["created_at"],
                }
            )
        return {"ok": True, "users": users_out}

    if action == "admin_update_user_status":
        err = _require_role(user, ("Admin",))
        if err:
            return err
        target_id = int(data.get("userId") or 0)
        is_active = 1 if data.get("isActive") else 0
        if target_id == user["id"] and not is_active:
            return {"ok": False, "status": 400, "error": "You cannot deactivate your own admin account."}
        target = conn.execute("SELECT id, first_name, last_name, email FROM Users WHERE id = ?", (target_id,)).fetchone()
        if not target:
            return {"ok": False, "status": 404, "error": "User not found."}
        conn.execute("BEGIN IMMEDIATE")
        try:
            conn.execute("UPDATE Users SET is_active = ?, updated_at = ? WHERE id = ?", (is_active, _utc_now(), target_id))
            if not is_active:
                conn.execute("DELETE FROM Sessions WHERE user_id = ?", (target_id,))
            actor = f"{user['first_name']} {user['last_name']}".strip()
            conn.execute(
                "INSERT INTO Activity_Logs (user_id, action, actor_name, role, details, created_at) VALUES (?, ?, ?, 'Admin', ?, ?)",
                (user["id"], "User Activated" if is_active else "User Deactivated", actor, target["email"], _utc_now()),
            )
            conn.execute("COMMIT")
        except Exception:
            conn.execute("ROLLBACK")
            raise
        return {"ok": True, "userId": target_id, "isActive": bool(is_active)}

    if action == "admin_update_organizer":
        err = _require_role(user, ("Admin",))
        if err:
            return err
        target_user_id = int(data.get("userId") or 0)
        verified_status = (data.get("verifiedStatus") or "verified").strip()
        if verified_status not in ("pending", "verified", "suspended"):
            return {"ok": False, "status": 400, "error": "Invalid organizer status."}
        org = conn.execute("SELECT id, organization_name FROM Organizers WHERE user_id = ?", (target_user_id,)).fetchone()
        if not org:
            return {"ok": False, "status": 404, "error": "Organizer profile not found for this user."}
        conn.execute("BEGIN IMMEDIATE")
        try:
            conn.execute("UPDATE Organizers SET verified_status = ? WHERE id = ?", (verified_status, org["id"]))
            actor = f"{user['first_name']} {user['last_name']}".strip()
            conn.execute(
                "INSERT INTO Activity_Logs (user_id, action, actor_name, role, details, created_at) VALUES (?, 'Organizer Updated', ?, 'Admin', ?, ?)",
                (user["id"], actor, f"{org['organization_name']} -> {verified_status}", _utc_now()),
            )
            conn.execute("COMMIT")
        except Exception:
            conn.execute("ROLLBACK")
            raise
        return {"ok": True, "userId": target_user_id, "verifiedStatus": verified_status}

    if action == "admin_events":
        err = _require_role(user, ("Admin",))
        if err:
            return err
        events = _get_events_with_inventory(conn, approved_only=False, viewer_user=user)
        ck_map = {r["event_id"]: r["cnt"] for r in conn.execute("SELECT event_id, COUNT(*) AS cnt FROM Checkins GROUP BY event_id").fetchall()}
        for e in events:
            e["checkinsCount"] = ck_map.get(e["id"], 0)
        return {"ok": True, "events": events}

    if action == "admin_update_event_status":
        err = _require_role(user, ("Admin",))
        if err:
            return err
        event_id = int(data.get("eventId") or 0)
        decision = (data.get("decision") or "").strip().lower()
        reason = (data.get("reason") or "").strip()[:300]
        if decision not in ("approved", "rejected", "suspended", "reactivated"):
            return {"ok": False, "status": 400, "error": "Decision must be approved, rejected, suspended, or reactivated."}
        ev = conn.execute("SELECT id, title FROM Events WHERE id = ?", (event_id,)).fetchone()
        if not ev:
            return {"ok": False, "status": 404, "error": "Event not found."}

        conn.execute("BEGIN IMMEDIATE")
        try:
            if decision == "approved":
                conn.execute("UPDATE Events SET approval_status = 'approved', event_status = 'active' WHERE id = ?", (event_id,))
            elif decision == "rejected":
                conn.execute("UPDATE Events SET approval_status = 'rejected' WHERE id = ?", (event_id,))
            elif decision == "suspended":
                conn.execute("UPDATE Events SET event_status = 'suspended' WHERE id = ?", (event_id,))
            elif decision == "reactivated":
                conn.execute("UPDATE Events SET approval_status = 'approved', event_status = 'active' WHERE id = ?", (event_id,))

            now_s = _utc_now()
            conn.execute(
                "INSERT INTO Event_Approvals (event_id, admin_user_id, decision, reason, created_at) VALUES (?, ?, ?, ?, ?)",
                (event_id, user["id"], decision, reason, now_s),
            )
            actor = f"{user['first_name']} {user['last_name']}".strip()
            conn.execute(
                "INSERT INTO Activity_Logs (user_id, event_id, action, actor_name, role, details, created_at) VALUES (?, ?, ?, ?, 'Admin', ?, ?)",
                (user["id"], event_id, f"Event {decision.title()}", actor, f"{ev['title']} {('· ' + reason) if reason else ''}".strip(), now_s),
            )
            conn.execute("COMMIT")
        except Exception:
            conn.execute("ROLLBACK")
            raise

        return {"ok": True, "eventId": event_id, "decision": decision}

    return None
