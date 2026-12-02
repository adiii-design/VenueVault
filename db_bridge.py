"""
VenueVault — Persistent Python SQLite Bridge (Phase 1+)
Reads JSON commands from stdin, writes JSON responses to stdout.
Implements 14-table normalized schema, safe migration, scrypt auth,
RBAC, independent per-event/category seat allocation, and atomic
event+category-scoped priority waitlist promotion.
"""

import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import shutil
import sqlite3
import sys
from datetime import datetime, timedelta, timezone
from phase3_handlers import handle_phase3_action
from ai_engine import (
    ai_recommend_events,
    ai_smart_search,
    ai_assistant_reply,
    ai_demand_prediction,
    ai_organizer_insights,
)
from dsa_engine import (
    CircularSeatQueue,
    PriorityWaitQueue,
    ChainedHashMap,
    merge_sort,
    c_eval_seat_alloc,
    run_dsa_benchmarks,
)

ROOT_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.environ.get("VENUEVAULT_DB_PATH") or os.path.join(ROOT_DIR, "venuevault.db")
SCHEMA_PATH = os.path.join(ROOT_DIR, "database.sql")
_env_qr_secret = os.environ.get("VENUEVAULT_QR_SECRET")
if not _env_qr_secret and os.environ.get("NODE_ENV") == "production":
    raise RuntimeError("VENUEVAULT_QR_SECRET environment variable must be set in production.")
QR_SECRET = _env_qr_secret or secrets.token_hex(32)

CATEGORIES = ("General", "VIP", "Premium")
EVENT_CATEGORIES = (
    "Technology",
    "AI and Machine Learning",
    "Coding and Hackathons",
    "Music and Concerts",
    "Sports",
    "Workshops",
    "Business and Entrepreneurship",
    "Cultural Events",
    "Education",
)
HOLD_TTL_MINUTES = 5

DEFAULT_EVENTS = [
    {
        "id": 1,
        "title": "Tech Conference 2026",
        "category": "Technology",
        "event_date": "2026-12-12",
        "event_time": "10:00 AM",
        "venue_name": "Main Hall A",
        "location": "Mumbai",
        "general_price": 500,
        "vip_price": 1500,
        "premium_price": 2500,
        "featured": 1,
        "priority_rule_mode": "organizer_tiers",
        "description": "Keynotes on distributed systems, cloud architecture, and live engineering demos with industry leaders.",
    },
    {
        "id": 2,
        "title": "Midnight Synth Music Festival",
        "category": "Music and Concerts",
        "event_date": "2026-12-18",
        "event_time": "07:00 PM",
        "venue_name": "Open Sky Arena",
        "location": "Bengaluru",
        "general_price": 750,
        "vip_price": 1800,
        "premium_price": 3000,
        "featured": 1,
        "priority_rule_mode": "organizer_tiers",
        "description": "An immersive electronic and indie-rock concert night with 360-degree stage lighting and spatial audio.",
    },
    {
        "id": 3,
        "title": "National Champions Sports Gala",
        "category": "Sports",
        "event_date": "2026-12-22",
        "event_time": "05:30 PM",
        "venue_name": "Center Court Stadium",
        "location": "Delhi",
        "general_price": 600,
        "vip_price": 1600,
        "premium_price": 2800,
        "featured": 1,
        "priority_rule_mode": "loyalty_first",
        "description": "Championship finals, athlete showcases, and courtside VIP hospitality across the main arena.",
    },
    {
        "id": 4,
        "title": "Digital Canvas Cultural Exhibition",
        "category": "Cultural Events",
        "event_date": "2026-12-27",
        "event_time": "11:00 AM",
        "venue_name": "Atrium West Gallery",
        "location": "Pune",
        "general_price": 450,
        "vip_price": 1200,
        "premium_price": 2200,
        "featured": 0,
        "priority_rule_mode": "strict_fifo",
        "description": "Interactive projection mapping, generative art installations, and live regional heritage showcases.",
    },
    {
        "id": 5,
        "title": "Founders & Venture Business Summit",
        "category": "Business and Entrepreneurship",
        "event_date": "2026-12-30",
        "event_time": "09:30 AM",
        "venue_name": "Pavilion Plaza",
        "location": "Hyderabad",
        "general_price": 550,
        "vip_price": 1450,
        "premium_price": 2600,
        "featured": 1,
        "priority_rule_mode": "organizer_tiers",
        "description": "Startup pitch finals, venture partner fireside chats, and founder networking roundtables.",
    },
    {
        "id": 6,
        "title": "Data Structures & Systems Workshop",
        "category": "Workshops",
        "event_date": "2027-01-09",
        "event_time": "09:30 AM",
        "venue_name": "Innovation Lab 3",
        "location": "Chennai",
        "general_price": 350,
        "vip_price": 950,
        "premium_price": 1750,
        "featured": 0,
        "priority_rule_mode": "strict_fifo",
        "description": "Hands-on C & JavaScript workshop covering circular queues, priority linked lists, and real-time systems.",
    },
    {
        "id": 7,
        "title": "Applied AI & Neural Engineering Summit",
        "category": "AI and Machine Learning",
        "event_date": "2027-01-16",
        "event_time": "10:00 AM",
        "venue_name": "Quantum Auditorium",
        "location": "Bengaluru",
        "general_price": 650,
        "vip_price": 1700,
        "premium_price": 2900,
        "featured": 1,
        "priority_rule_mode": "organizer_tiers",
        "description": "Deep dives into LLM inference optimization, retrieval architectures, and applied robotics sessions.",
    },
    {
        "id": 8,
        "title": "National CodeSprint Hackathon Finals",
        "category": "Coding and Hackathons",
        "event_date": "2027-01-23",
        "event_time": "08:30 AM",
        "venue_name": "Cyber Dome Arena",
        "location": "Pune",
        "general_price": 300,
        "vip_price": 850,
        "premium_price": 1600,
        "featured": 0,
        "priority_rule_mode": "strict_fifo",
        "description": "24-hour national collegiate coding finals, hardware showcases, and live judge evaluations.",
    },
    {
        "id": 9,
        "title": "NextGen Computing & Education Conclave",
        "category": "Education",
        "event_date": "2027-02-02",
        "event_time": "10:30 AM",
        "venue_name": "Academic Convention Hall",
        "location": "Delhi",
        "general_price": 400,
        "vip_price": 1100,
        "premium_price": 1950,
        "featured": 0,
        "priority_rule_mode": "loyalty_first",
        "description": "University curriculum innovation talks, research poster sessions, and engineering mentorship clinics.",
    },
]


def utc_now_str():
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def utc_future_str(days=7):
    return (datetime.now(timezone.utc) + timedelta(days=days)).strftime("%Y-%m-%d %H:%M:%S")


def utc_future_minutes_str(minutes=HOLD_TTL_MINUTES):
    return (datetime.now(timezone.utc) + timedelta(minutes=minutes)).strftime("%Y-%m-%d %H:%M:%S")


def compute_checkout_totals(subtotal: int):
    subtotal = max(0, int(subtotal))
    platform_fee = round(subtotal * 0.02)
    tax_amount = round(platform_fee * 0.18)
    return {
        "subtotal": subtotal,
        "platformFee": platform_fee,
        "taxAmount": tax_amount,
        "totalAmount": subtotal + platform_fee + tax_amount,
    }


def _cleanup_expired_holds(conn):
    conn.execute("DELETE FROM Seat_Holds WHERE expires_at <= datetime('now')")


def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    dk = hashlib.scrypt(
        password.encode("utf-8"),
        salt=bytes.fromhex(salt),
        n=16384,
        r=8,
        p=1,
        dklen=32,
    )
    return f"scrypt${salt}${dk.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    if not stored_hash or not stored_hash.startswith("scrypt$"):
        return False
    parts = stored_hash.split("$")
    if len(parts) != 3:
        return False
    _, salt_hex, expected_hex = parts
    try:
        dk = hashlib.scrypt(
            password.encode("utf-8"),
            salt=bytes.fromhex(salt_hex),
            n=16384,
            r=8,
            p=1,
            dklen=32,
        )
        return hmac.compare_digest(dk.hex(), expected_hex)
    except Exception:
        return False


def validate_email(email: str) -> bool:
    return bool(re.match(r"^[^\s@]+@[^\s@]+\.[^\s@]{2,}$", email or ""))


def validate_password_strength(password: str):
    if not isinstance(password, str) or len(password) < 8:
        return "Password must be at least 8 characters long."
    if not re.search(r"[A-Z]", password):
        return "Password must include at least one uppercase letter."
    if not re.search(r"[a-z]", password):
        return "Password must include at least one lowercase letter."
    if not re.search(r"[0-9]", password):
        return "Password must include at least one digit."
    return None


def hash_session_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def sign_qr_token(qr_token: str, ticket_code: str, event_id: int) -> str:
    msg = f"{qr_token}|{ticket_code}|{event_id}".encode("utf-8")
    return hmac.new(QR_SECRET.encode("utf-8"), msg, hashlib.sha256).hexdigest()


def hash_qr_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def _qr_keystream(ticket_code: str, length: int) -> bytes:
    out = bytearray()
    counter = 0
    while len(out) < length:
        block = hmac.new(
            QR_SECRET.encode("utf-8"),
            f"{ticket_code}:{counter}".encode("utf-8"),
            hashlib.sha256,
        ).digest()
        out.extend(block)
        counter += 1
    return bytes(out[:length])


def encrypt_qr_token(raw_token: str, ticket_code: str) -> str:
    pt = raw_token.encode("utf-8")
    ks = _qr_keystream(ticket_code, len(pt))
    ct = bytes(a ^ b for a, b in zip(pt, ks))
    return base64.urlsafe_b64encode(ct).decode("ascii")


def decrypt_qr_token(enc_token: str, ticket_code: str) -> str:
    if not enc_token:
        return ""
    try:
        ct = base64.urlsafe_b64decode(enc_token.encode("ascii"))
        ks = _qr_keystream(ticket_code, len(ct))
        return bytes(a ^ b for a, b in zip(ct, ks)).decode("utf-8")
    except Exception:
        return ""


def format_qr_payload(raw_token: str, ticket_code: str) -> str:
    return f"VVQR|{ticket_code}|{raw_token}"


def parse_qr_payload(payload: str):
    raw = (payload or "").strip()
    if not raw:
        return "", ""
    if raw.startswith("VVQR|"):
        parts = raw.split("|", 2)
        if len(parts) == 3:
            return parts[1].strip(), parts[2].strip()
    if raw.startswith("{"):
        try:
            obj = json.loads(raw)
            return str(obj.get("c") or obj.get("ticketCode") or "").strip(), str(obj.get("t") or obj.get("qrToken") or "").strip()
        except Exception:
            pass
    return "", raw


def compute_ticket_display_status(db_status: str, event_date: str, booking_status: str = "Confirmed") -> str:
    if booking_status == "Cancelled" or db_status == "Cancelled":
        return "Cancelled"
    if db_status in ("Checked-In", "Used"):
        return "Used"
    if event_date:
        today_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        if event_date < today_str and db_status in ("Active", "Valid"):
            return "Expired"
    return "Valid"


def _issue_ticket_record(conn, booking_id: int, user_id: int, event_id: int, event_seat_id: int, seat_number: int, category: str, now_s: str):
    ticket_code = f"VV-T-{booking_id}-{seat_number}"
    raw_token = secrets.token_urlsafe(24)
    token_hash = hash_qr_token(raw_token)
    token_enc = encrypt_qr_token(raw_token, ticket_code)
    qr_sig = sign_qr_token(raw_token, ticket_code, event_id)
    conn.execute(
        """
        INSERT INTO Tickets (
          ticket_code, booking_id, user_id, event_id, event_seat_id,
          seat_number, category, qr_token, qr_token_hash, qr_token_enc, qr_signature, status, issued_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'Active', ?)
        """,
        (ticket_code, booking_id, user_id, event_id, event_seat_id, seat_number, category, token_hash, token_hash, token_enc, qr_sig, now_s),
    )
    return ticket_code, raw_token


def default_category_for_seat(seat_number: int, capacity: int = 50) -> str:
    if capacity == 50:
        if seat_number <= 10:
            return "Premium"
        if seat_number <= 25:
            return "VIP"
        return "General"
    premium_cut = max(1, round(capacity * 0.20))
    vip_cut = max(premium_cut + 1, round(capacity * 0.50))
    if seat_number <= premium_cut:
        return "Premium"
    if seat_number <= vip_cut:
        return "VIP"
    return "General"


def get_conn():
    conn = sqlite3.connect(DB_PATH, isolation_level=None, timeout=15.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute("PRAGMA journal_mode = WAL;")
    return conn


def _table_exists(cur, name: str) -> bool:
    row = cur.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND lower(name)=lower(?)",
        (name,),
    ).fetchone()
    return row is not None


def _table_columns(cur, name: str):
    return {r[1] for r in cur.execute(f"PRAGMA table_info([{name}])").fetchall()}


def _provision_venue_and_seats(cur, venue_name: str, city: str, capacity: int = 50):
    row = cur.execute("SELECT id, capacity FROM Venues WHERE name = ?", (venue_name,)).fetchone()
    if row:
        venue_id = row["id"]
    else:
        cols = 10
        rows = max(1, (capacity + cols - 1) // cols)
        cur.execute(
            "INSERT INTO Venues (name, city, address, capacity, layout_rows, layout_cols) VALUES (?, ?, ?, ?, ?, ?)",
            (venue_name, city, f"{venue_name}, {city}", capacity, rows, cols),
        )
        venue_id = cur.lastrowid

    existing_seats = cur.execute("SELECT COUNT(*) FROM Seats WHERE venue_id = ?", (venue_id,)).fetchone()[0]
    if existing_seats == 0:
        cols = 10
        seat_rows = []
        for s in range(1, capacity + 1):
            r_idx = (s - 1) // cols
            c_idx = ((s - 1) % cols) + 1
            row_label = chr(65 + (r_idx % 26))
            cat = default_category_for_seat(s, capacity)
            seat_rows.append((venue_id, s, f"{row_label}{c_idx}", row_label, c_idx, cat))
        cur.executemany(
            """
            INSERT INTO Seats (venue_id, seat_number, seat_label, row_label, col_number, default_category)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            seat_rows,
        )
    return venue_id


def _provision_event_seats(cur, event_id: int):
    ev = cur.execute(
        "SELECT id, venue_id, general_price, vip_price, premium_price FROM Events WHERE id = ?",
        (event_id,),
    ).fetchone()
    if not ev:
        return
    existing = cur.execute("SELECT COUNT(*) FROM Event_Seats WHERE event_id = ?", (event_id,)).fetchone()[0]
    if existing > 0:
        return
    price_map = {
        "General": ev["general_price"],
        "VIP": ev["vip_price"],
        "Premium": ev["premium_price"],
    }
    seats = cur.execute(
        "SELECT id, seat_number, default_category FROM Seats WHERE venue_id = ? ORDER BY seat_number ASC",
        (ev["venue_id"],),
    ).fetchall()
    cur.executemany(
        """
        INSERT INTO Event_Seats (event_id, seat_id, seat_number, category, price, status)
        VALUES (?, ?, ?, ?, ?, 'available')
        """,
        [(event_id, s["id"], s["seat_number"], s["default_category"], price_map[s["default_category"]]) for s in seats],
    )


def _ensure_system_accounts(cur, legacy_profile=None):
    is_prod = os.environ.get("NODE_ENV") == "production"
    admin_pass = os.environ.get("VV_ADMIN_PASS") or ("" if is_prod else secrets.token_urlsafe(16))
    org_pass = os.environ.get("VV_ORG_PASS") or ("" if is_prod else secrets.token_urlsafe(16))
    cust_pass = os.environ.get("VV_MIGRATED_PASS") or ("" if is_prod else secrets.token_urlsafe(16))

    admin_row = cur.execute("SELECT id FROM Users WHERE lower(email) = 'admin@venuevault.in'").fetchone()
    if not admin_row and admin_pass:
        cur.execute(
            """
            INSERT INTO Users (first_name, last_name, email, password_hash, role, city, bio, is_verified, is_active)
            VALUES ('Platform', 'Admin', 'admin@venuevault.in', ?, 'Admin', 'Mumbai', 'VenueVault Platform Administrator', 1, 1)
            """,
            (hash_password(admin_pass),),
        )

    org_user = cur.execute("SELECT id FROM Users WHERE lower(email) = 'organizer@venuevault.in'").fetchone()
    if not org_user:
        if not org_pass:
            return None
        cur.execute(
            """
            INSERT INTO Users (first_name, last_name, email, password_hash, role, city, bio, is_verified, is_active)
            VALUES ('VenueVault', 'Events', 'organizer@venuevault.in', ?, 'Organizer', 'Bengaluru', 'Official VenueVault Event Production Team', 1, 1)
            """,
            (hash_password(org_pass),),
        )
        org_user_id = cur.lastrowid
    else:
        org_user_id = org_user["id"]

    org_row = cur.execute("SELECT id FROM Organizers WHERE user_id = ?", (org_user_id,)).fetchone()
    if not org_row:
        cur.execute(
            """
            INSERT INTO Organizers (user_id, organization_name, contact_email, bio, verified_status)
            VALUES (?, 'VenueVault Live Productions', 'organizer@venuevault.in', 'National live events & summit organizer.', 'verified')
            """,
            (org_user_id,),
        )
        org_id = cur.lastrowid
    else:
        org_id = org_row["id"]

    # Preserve non-demo migrated legacy customer profile if present
    if legacy_profile:
        lp_email = (legacy_profile.get("email") or "").strip().lower()
        if lp_email and not lp_email.endswith(".demo") and validate_email(lp_email):
            exists = cur.execute("SELECT id FROM Users WHERE lower(email) = ?", (lp_email,)).fetchone()
            if not exists:
                cur.execute(
                    """
                    INSERT INTO Users (
                      first_name, last_name, email, password_hash, role,
                      phone, city, bio, avatar_theme, light_mode, is_verified, is_active
                    ) VALUES (?, ?, ?, ?, 'Customer', ?, ?, ?, ?, ?, 1, 1)
                    """,
                    (
                        legacy_profile.get("first_name") or "User",
                        legacy_profile.get("last_name") or "",
                        lp_email,
                        hash_password(cust_pass),
                        legacy_profile.get("phone") or "",
                        legacy_profile.get("city") or "",
                        legacy_profile.get("bio") or "",
                        legacy_profile.get("avatar_theme") or "",
                        1 if legacy_profile.get("light_mode") else 0,
                    ),
                )
    return org_id


def init_database():
    conn = get_conn()
    cur = conn.cursor()

    # Detect legacy lowercase schema vs Phase 1 normalized 14-table schema
    needs_legacy_migration = False
    legacy_events = []
    legacy_profile = None

    if _table_exists(cur, "Events"):
        cols = _table_columns(cur, "Events")
        if "organizer_id" not in cols or not _table_exists(cur, "Users"):
            needs_legacy_migration = True

    if needs_legacy_migration:
        bak_path = DB_PATH + ".pre_phase1.bak"
        if os.path.exists(DB_PATH) and not os.path.exists(bak_path):
            conn.close()
            shutil.copy2(DB_PATH, bak_path)
            conn = get_conn()
            cur = conn.cursor()

        try:
            if _table_exists(cur, "events"):
                legacy_events = [dict(r) for r in cur.execute("SELECT * FROM events ORDER BY id ASC").fetchall()]
            if _table_exists(cur, "user_profile"):
                row = cur.execute("SELECT * FROM user_profile WHERE id = 1").fetchone()
                if row:
                    legacy_profile = dict(row)
        except Exception:
            pass

        cur.execute("PRAGMA foreign_keys = OFF;")
        for old_tbl in ("events", "seats", "tickets", "wait_queue", "wishlist", "notifications", "activity_log", "user_profile"):
            if _table_exists(cur, old_tbl):
                cur.execute(f"DROP TABLE IF EXISTS [_legacy_{old_tbl}]")
                cur.execute(f"ALTER TABLE [{old_tbl}] RENAME TO [_legacy_{old_tbl}]")
        cur.execute("PRAGMA foreign_keys = ON;")

    # Pre-add Phase 3 columns on existing non-legacy tables before database.sql creates indexes
    if not needs_legacy_migration:
        if _table_exists(cur, "Events"):
            ev_cols_pre = _table_columns(cur, "Events")
            if "event_status" not in ev_cols_pre:
                cur.execute("ALTER TABLE Events ADD COLUMN event_status TEXT NOT NULL DEFAULT 'active'")
            if "general_seats" not in ev_cols_pre:
                cur.execute("ALTER TABLE Events ADD COLUMN general_seats INTEGER NOT NULL DEFAULT 25")
            if "vip_seats" not in ev_cols_pre:
                cur.execute("ALTER TABLE Events ADD COLUMN vip_seats INTEGER NOT NULL DEFAULT 15")
            if "premium_seats" not in ev_cols_pre:
                cur.execute("ALTER TABLE Events ADD COLUMN premium_seats INTEGER NOT NULL DEFAULT 10")
        if _table_exists(cur, "Tickets"):
            tk_cols_pre = _table_columns(cur, "Tickets")
            if "qr_token_hash" not in tk_cols_pre:
                cur.execute("ALTER TABLE Tickets ADD COLUMN qr_token_hash TEXT NOT NULL DEFAULT ''")
            if "qr_token_enc" not in tk_cols_pre:
                cur.execute("ALTER TABLE Tickets ADD COLUMN qr_token_enc TEXT NOT NULL DEFAULT ''")
            if "checked_in_at" not in tk_cols_pre:
                cur.execute("ALTER TABLE Tickets ADD COLUMN checked_in_at TEXT DEFAULT NULL")
        if _table_exists(cur, "Checkins"):
            ck_cols_pre = _table_columns(cur, "Checkins")
            if "verification_method" not in ck_cols_pre:
                cur.execute("ALTER TABLE Checkins ADD COLUMN verification_method TEXT NOT NULL DEFAULT 'qr'")
            if "notes" not in ck_cols_pre:
                cur.execute("ALTER TABLE Checkins ADD COLUMN notes TEXT NOT NULL DEFAULT ''")

    # Apply 14-table schema + Sessions + Phase 3 tables/indexes
    with open(SCHEMA_PATH, "r", encoding="utf-8") as f:
        schema_sql = f.read()
    cur.executescript(schema_sql)

    cur.execute("BEGIN IMMEDIATE")
    try:
        default_org_id = _ensure_system_accounts(cur, legacy_profile=legacy_profile)

        existing_events_cnt = cur.execute("SELECT COUNT(*) FROM Events").fetchone()[0]
        if existing_events_cnt == 0:
            source_events = legacy_events if legacy_events else DEFAULT_EVENTS
            for ev in source_events:
                title = ev.get("title") or ev.get("name")
                venue_name = ev.get("venue_name") or ev.get("venue") or "Main Hall A"
                location = ev.get("location") or "Mumbai"
                venue_id = _provision_venue_and_seats(cur, venue_name, location, 50)
                gen_p = int(ev.get("general_price") or ev.get("price") or 500)
                vip_p = int(ev.get("vip_price") or max(1000, gen_p * 3))
                pre_p = int(ev.get("premium_price") or max(1800, gen_p * 5))
                rule_mode = ev.get("priority_rule_mode") or "organizer_tiers"
                cur.execute(
                    """
                    INSERT INTO Events (
                      id, organizer_id, venue_id, title, category, event_date, event_time,
                      location, description, poster_url, general_price, vip_price, premium_price,
                      total_capacity, priority_rule_mode, featured, approval_status
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, '', ?, ?, ?, 50, ?, ?, 'approved')
                    """,
                    (
                        ev["id"],
                        default_org_id,
                        venue_id,
                        title,
                        ev.get("category") or "Technology",
                        ev.get("event_date") or "2026-12-12",
                        ev.get("event_time") or "10:00 AM",
                        location,
                        ev.get("description") or "",
                        gen_p,
                        vip_p,
                        pre_p,
                        rule_mode,
                        1 if ev.get("featured") else 0,
                    ),
                )
                _provision_event_seats(cur, ev["id"])
        else:
            # Ensure Phase 2 policy & fee columns exist on migrated DBs safely
            ev_cols = _table_columns(cur, "Events")
            if "rules_text" not in ev_cols:
                cur.execute("ALTER TABLE Events ADD COLUMN rules_text TEXT NOT NULL DEFAULT 'Valid government ID and QR pass required at venue entry. Gates open 45 minutes before start time.'")
            if "cancellation_policy" not in ev_cols:
                cur.execute("ALTER TABLE Events ADD COLUMN cancellation_policy TEXT NOT NULL DEFAULT 'Free seat cancellation & simulated refund up to 24 hours before event start. Checked-in tickets cannot be cancelled.'")
            if "booking_instructions" not in ev_cols:
                cur.execute("ALTER TABLE Events ADD COLUMN booking_instructions TEXT NOT NULL DEFAULT 'Select a single seat category (General, VIP, or Premium), pick up to 10 seats on the map or use Smart Seat Recommendation, then confirm checkout.'")

            bk_cols = _table_columns(cur, "Bookings")
            if "subtotal_amount" not in bk_cols:
                cur.execute("ALTER TABLE Bookings ADD COLUMN subtotal_amount INTEGER NOT NULL DEFAULT 0")
            if "fee_amount" not in bk_cols:
                cur.execute("ALTER TABLE Bookings ADD COLUMN fee_amount INTEGER NOT NULL DEFAULT 0")
            if "tax_amount" not in bk_cols:
                cur.execute("ALTER TABLE Bookings ADD COLUMN tax_amount INTEGER NOT NULL DEFAULT 0")

            # Harmonize legacy category labels without modifying user bookings
            cur.execute("UPDATE Events SET category = 'Music and Concerts' WHERE category = 'Music'")
            cur.execute("UPDATE Events SET category = 'Cultural Events' WHERE category IN ('Art & Exhibition', 'Food & Festivals')")
            cur.execute("UPDATE Events SET category = 'Workshops' WHERE category = 'Education & Workshops'")

            # Add missing showcase events so all 9 discovery categories are represented
            for ev in DEFAULT_EVENTS:
                has_cat = cur.execute("SELECT id FROM Events WHERE category = ?", (ev["category"],)).fetchone()
                has_title = cur.execute("SELECT id FROM Events WHERE title = ?", (ev["title"],)).fetchone()
                if not has_cat and not has_title:
                    venue_id = _provision_venue_and_seats(cur, ev["venue_name"], ev["location"], 50)
                    cur.execute(
                        """
                        INSERT INTO Events (
                          organizer_id, venue_id, title, category, event_date, event_time,
                          location, description, poster_url, general_price, vip_price, premium_price,
                          total_capacity, priority_rule_mode, featured, approval_status
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, '', ?, ?, ?, 50, ?, ?, 'approved')
                        """,
                        (
                            default_org_id, venue_id, ev["title"], ev["category"],
                            ev["event_date"], ev["event_time"], ev["location"], ev["description"],
                            ev["general_price"], ev["vip_price"], ev["premium_price"],
                            ev["priority_rule_mode"], 1 if ev["featured"] else 0,
                        ),
                    )
                    _provision_event_seats(cur, cur.lastrowid)

            # Ensure every event has Event_Seats provisioned
            ev_ids = [r["id"] for r in cur.execute("SELECT id FROM Events").fetchall()]
            for eid in ev_ids:
                _provision_event_seats(cur, eid)

        if needs_legacy_migration:
            for old_tbl in ("events", "seats", "tickets", "wait_queue", "wishlist", "notifications", "activity_log", "user_profile"):
                cur.execute(f"DROP TABLE IF EXISTS [_legacy_{old_tbl}]")

        # Backfill secure QR hashes & encrypted payloads for any legacy ticket rows
        legacy_tk = cur.execute(
            "SELECT id, ticket_code, qr_token, qr_token_hash, qr_token_enc FROM Tickets WHERE qr_token_hash = '' OR qr_token_enc = ''"
        ).fetchall()
        for tk in legacy_tk:
            raw_tok = tk["qr_token"]
            t_hash = tk["qr_token_hash"] or hash_qr_token(raw_tok)
            t_enc = tk["qr_token_enc"] or encrypt_qr_token(raw_tok, tk["ticket_code"])
            cur.execute(
                "UPDATE Tickets SET qr_token = ?, qr_token_hash = ?, qr_token_enc = ? WHERE id = ?",
                (t_hash, t_hash, t_enc, tk["id"]),
            )

        cur.execute("COMMIT")
    except Exception:
        cur.execute("ROLLBACK")
        raise
    finally:
        conn.close()


def _safe_user_dict(u_row):
    if not u_row:
        return None
    u = dict(u_row)
    u.pop("password_hash", None)
    return {
        "id": u["id"],
        "firstName": u["first_name"],
        "lastName": u["last_name"],
        "name": f"{u['first_name']} {u['last_name']}".strip(),
        "email": u["email"],
        "role": u["role"],
        "phone": u["phone"],
        "city": u["city"],
        "bio": u["bio"],
        "avatarTheme": u["avatar_theme"],
        "lightMode": bool(u["light_mode"]),
        "isVerified": bool(u["is_verified"]),
        "organizerId": u.get("organizer_id"),
        "organizationName": u.get("organization_name"),
    }


def _resolve_session_user(conn, session_token: str):
    if not session_token:
        return None
    t_hash = hash_session_token(session_token)
    row = conn.execute(
        """
        SELECT u.*, o.id AS organizer_id, o.organization_name
        FROM Sessions s
        JOIN Users u ON u.id = s.user_id
        LEFT JOIN Organizers o ON o.user_id = u.id
        WHERE s.token_hash = ? AND s.expires_at > datetime('now') AND u.is_active = 1
        """,
        (t_hash,),
    ).fetchone()
    return dict(row) if row else None


def _get_events_with_inventory(conn, approved_only=True, viewer_user=None, filters=None):
    _cleanup_expired_holds(conn)
    filters = filters or {}
    where_clause = "WHERE e.approval_status = 'approved' AND COALESCE(e.event_status, 'active') = 'active'" if approved_only else ""
    if viewer_user and viewer_user["role"] == "Organizer" and not approved_only:
        where_clause = "WHERE ((e.approval_status = 'approved' AND COALESCE(e.event_status, 'active') = 'active') OR e.organizer_id = ?)"
        params = (viewer_user.get("organizer_id") or -1,)
    else:
        params = ()

    events = conn.execute(
        f"""
        SELECT e.*, v.name AS venue_name, v.city AS venue_city, v.address AS venue_address,
               o.organization_name, o.contact_email AS org_email, o.bio AS org_bio, o.verified_status AS org_verified
        FROM Events e
        JOIN Venues v ON v.id = e.venue_id
        JOIN Organizers o ON o.id = e.organizer_id
        {where_clause}
        ORDER BY e.event_date ASC, e.id ASC
        """,
        params,
    ).fetchall()

    seat_stats_rows = conn.execute(
        """
        SELECT event_id, category,
               SUM(CASE WHEN status = 'available' THEN 1 ELSE 0 END) AS avail_cnt,
               COUNT(*) AS total_cnt,
               MIN(price) AS unit_price
        FROM Event_Seats
        GROUP BY event_id, category
        """
    ).fetchall()

    wait_stats_rows = conn.execute(
        """
        SELECT event_id, seat_category, COUNT(*) AS wait_cnt
        FROM Waitlist
        WHERE status = 'waiting'
        GROUP BY event_id, seat_category
        """
    ).fetchall()

    pop_rows = conn.execute(
        """
        SELECT event_id, COALESCE(SUM(qty), 0) AS booked_qty, COUNT(*) AS bookings_cnt
        FROM Bookings
        WHERE status = 'Confirmed'
        GROUP BY event_id
        """
    ).fetchall()
    wish_rows = conn.execute(
        "SELECT event_id, COUNT(*) AS wish_cnt FROM Wishlists GROUP BY event_id"
    ).fetchall()

    stats_by_ev = {}
    for r in seat_stats_rows:
        stats_by_ev.setdefault(r["event_id"], {})[r["category"]] = {
            "available": r["avail_cnt"] or 0,
            "total": r["total_cnt"] or 0,
            "price": r["unit_price"] or 0,
        }

    wait_by_ev = {}
    for w in wait_stats_rows:
        wait_by_ev.setdefault(w["event_id"], {})[w["seat_category"]] = w["wait_cnt"] or 0

    booked_by_ev = {r["event_id"]: {"qty": r["booked_qty"] or 0, "cnt": r["bookings_cnt"] or 0} for r in pop_rows}
    wish_by_ev = {r["event_id"]: r["wish_cnt"] or 0 for r in wish_rows}
    today_str = utc_now_str()[:10]

    q_str = (filters.get("q") or "").strip().lower()
    cat_f = (filters.get("category") or "all").strip()
    loc_f = (filters.get("location") or "all").strip().lower()
    date_f = (filters.get("datePreset") or filters.get("date") or "all").strip()
    avail_f = (filters.get("availability") or "all").strip()
    max_price = int(filters["maxPrice"]) if str(filters.get("maxPrice") or "").isdigit() else None
    min_price = int(filters["minPrice"]) if str(filters.get("minPrice") or "").isdigit() else None
    sort_mode = (filters.get("sort") or "upcoming").strip()

    out = []
    for e in events:
        cats = {}
        total_avail = 0
        total_cap = 0
        price_defaults = {
            "General": e["general_price"],
            "VIP": e["vip_price"],
            "Premium": e["premium_price"],
        }
        for c in CATEGORIES:
            info = stats_by_ev.get(e["id"], {}).get(c, {"available": 0, "total": 0, "price": price_defaults[c]})
            cats[c] = {
                "available": info["available"],
                "total": info["total"],
                "price": price_defaults[c],
                "waiting": wait_by_ev.get(e["id"], {}).get(c, 0),
            }
            total_avail += info["available"]
            total_cap += info["total"]

        b_stats = booked_by_ev.get(e["id"], {"qty": 0, "cnt": 0})
        w_cnt = wish_by_ev.get(e["id"], 0)
        pop_score = (b_stats["qty"] * 3) + w_cnt

        lifecycle = e["event_status"] if "event_status" in e.keys() else "active"
        if lifecycle == "cancelled":
            ev_status = "Cancelled"
        elif lifecycle == "suspended":
            ev_status = "Suspended"
        elif e["event_date"] < today_str:
            ev_status = "Completed"
        elif total_avail == 0:
            ev_status = "Sold Out"
        elif total_avail <= 10:
            ev_status = "Filling Fast"
        else:
            ev_status = "Available"

        ev_obj = {
            "id": e["id"],
            "name": e["title"],
            "title": e["title"],
            "organizerId": e["organizer_id"],
            "organizerName": e["organization_name"],
            "organizerEmail": e["org_email"],
            "organizerBio": e["org_bio"],
            "organizerVerified": e["org_verified"] == "verified",
            "venueId": e["venue_id"],
            "venue": e["venue_name"],
            "venueAddress": e["venue_address"] or f"{e['venue_name']}, {e['location']}",
            "location": e["location"],
            "category": e["category"],
            "date": e["event_date"],
            "time": e["event_time"],
            "description": e["description"],
            "posterUrl": e["poster_url"],
            "price": e["general_price"],
            "prices": price_defaults,
            "featured": bool(e["featured"]),
            "approvalStatus": e["approval_status"],
            "lifecycleStatus": lifecycle,
            "priorityRuleMode": e["priority_rule_mode"],
            "rulesText": e["rules_text"] if "rules_text" in e.keys() else "",
            "cancellationPolicy": e["cancellation_policy"] if "cancellation_policy" in e.keys() else "",
            "bookingInstructions": e["booking_instructions"] if "booking_instructions" in e.keys() else "",
            "availableSeatsCount": total_avail,
            "totalCapacity": total_cap or e["total_capacity"],
            "bookingsCount": b_stats["qty"],
            "wishlistCount": w_cnt,
            "popularityScore": pop_score,
            "eventStatus": ev_status,
            "categories": cats,
        }

        if q_str and not (
            q_str in ev_obj["title"].lower()
            or q_str in ev_obj["category"].lower()
            or q_str in ev_obj["venue"].lower()
            or q_str in ev_obj["location"].lower()
            or q_str in ev_obj["description"].lower()
        ):
            continue
        if cat_f and cat_f != "all" and ev_obj["category"] != cat_f:
            continue
        if loc_f and loc_f != "all" and ev_obj["location"].lower() != loc_f:
            continue
        if date_f == "this-month" and not ev_obj["date"].startswith("2026-12"):
            continue
        if date_f == "next-month" and not ev_obj["date"].startswith("2027-01"):
            continue
        if date_f == "later" and ev_obj["date"] < "2027-02":
            continue
        if min_price is not None and ev_obj["price"] < min_price:
            continue
        if max_price is not None and ev_obj["price"] > max_price:
            continue
        if avail_f == "available" and ev_obj["availableSeatsCount"] <= 0:
            continue
        if avail_f == "low" and not (1 <= ev_obj["availableSeatsCount"] <= 15):
            continue
        if avail_f == "soldout" and ev_obj["availableSeatsCount"] != 0:
            continue

        out.append(ev_obj)

    if sort_mode == "price_asc":
        out = merge_sort(out, key_fn=lambda x: (x["price"], x["date"], x["id"]))
    elif sort_mode == "price_desc":
        out = merge_sort(out, key_fn=lambda x: (-x["price"], x["date"], x["id"]))
    elif sort_mode == "popularity":
        out = merge_sort(out, key_fn=lambda x: (-x["popularityScore"], -int(x["featured"]), x["date"], x["id"]))
    elif sort_mode == "name":
        out = merge_sort(out, key_fn=lambda x: x["title"].lower())
    else:
        out = merge_sort(out, key_fn=lambda x: (x["date"], x["id"]))

    return out


def _get_recommended_events(conn, all_events, viewer_user=None):
    """Explainable recommendation ranking from user's real bookings + wishlist affinity."""
    res = ai_recommend_events(conn, all_events, viewer_user=viewer_user, limit=6)
    return res.get("recommendations", [])


def _get_event_seats_payload(conn, event_id: int, viewer_user=None):
    _cleanup_expired_holds(conn)
    seats = conn.execute(
        """
        SELECT es.id, es.event_id, es.seat_number, es.category, es.price, es.status, es.booking_id,
               s.seat_label, s.row_label, s.col_number,
               b.user_id AS owner_user_id,
               sh.user_id AS hold_user_id, sh.expires_at AS hold_expires_at
        FROM Event_Seats es
        JOIN Seats s ON s.id = es.seat_id
        LEFT JOIN Bookings b ON b.id = es.booking_id
        LEFT JOIN Seat_Holds sh ON sh.event_id = es.event_id AND sh.seat_number = es.seat_number
        WHERE es.event_id = ?
        ORDER BY es.seat_number ASC
        """,
        (event_id,),
    ).fetchall()

    uid = viewer_user["id"] if viewer_user else None
    result = []
    for s in seats:
        held_by_me = bool(s["hold_user_id"] and uid and s["hold_user_id"] == uid)
        held_by_other = bool(s["hold_user_id"] and (not uid or s["hold_user_id"] != uid))
        eff_status = s["status"]
        if eff_status == "available":
            if held_by_me:
                eff_status = "held_by_me"
            elif held_by_other:
                eff_status = "held_by_other"
        result.append(
            {
                "id": s["id"],
                "seatNumber": s["seat_number"],
                "seatLabel": s["seat_label"],
                "rowLabel": s["row_label"],
                "colNumber": s["col_number"],
                "category": s["category"],
                "price": s["price"],
                "status": eff_status,
                "dbStatus": s["status"],
                "isMine": bool(uid and s["owner_user_id"] == uid),
                "heldByMe": held_by_me,
                "heldByOther": held_by_other,
                "holdExpiresAt": s["hold_expires_at"],
            }
        )
    return result


def _recommend_seats_algo(conn, event_id: int, category: str, qty: int, max_budget=None, prefer_adjacent=True, viewer_user=None):
    """
    Intelligent seat recommendation algorithm:
    1. Fetches available Event_Seats matching (event_id, category), excluding seats held by others.
    2. Finds consecutive seats per physical row (col_number sequential) if prefer_adjacent=True.
    3. Validates total price against max_budget.
    4. Returns best fit OR closest valid non-adjacent / budget alternative with transparent explanation.
    """
    seats_payload = _get_event_seats_payload(conn, event_id, viewer_user)
    pool = [
        s for s in seats_payload
        if s["category"] == category and s["status"] in ("available", "held_by_me")
    ]
    if not pool:
        return {
            "ok": True,
            "found": False,
            "exactMatch": False,
            "recommendedSeats": [],
            "explanation": f"No {category} seats are currently available for this event.",
        }

    unit_price = pool[0]["price"]
    if len(pool) < qty:
        return {
            "ok": True,
            "found": False,
            "exactMatch": False,
            "recommendedSeats": [s["seatNumber"] for s in pool],
            "totalPrice": sum(s["price"] for s in pool),
            "explanation": f"Only {len(pool)} {category} seat(s) left ({qty} requested). Maximum remaining seats shown.",
        }

    budget_val = int(max_budget) if max_budget is not None and str(max_budget).strip() != "" else None
    rows_map = {}
    for s in pool:
        rows_map.setdefault(s["rowLabel"], []).append(s)

    # Search consecutive runs in each row
    adjacent_candidates = []
    for row_label in sorted(rows_map.keys()):
        row_seats = sorted(rows_map[row_label], key=lambda x: x["colNumber"])
        for i in range(0, len(row_seats) - qty + 1):
            window = row_seats[i : i + qty]
            is_contiguous = all(
                window[k]["colNumber"] == window[k - 1]["colNumber"] + 1
                for k in range(1, qty)
            )
            if is_contiguous:
                total_p = sum(x["price"] for x in window)
                adjacent_candidates.append({
                    "seats": window,
                    "row": row_label,
                    "totalPrice": total_p,
                    "adjacent": True,
                })

    if prefer_adjacent:
        valid_adj = [
            c for c in adjacent_candidates
            if budget_val is None or c["totalPrice"] <= budget_val
        ]
        if valid_adj:
            best = valid_adj[0]
            nums = [s["seatNumber"] for s in best["seats"]]
            labels = [s["seatLabel"] for s in best["seats"]]
            return {
                "ok": True,
                "found": True,
                "exactMatch": True,
                "adjacent": True,
                "category": category,
                "qty": qty,
                "recommendedSeats": nums,
                "seatLabels": labels,
                "subtotal": best["totalPrice"],
                "checkoutPreview": compute_checkout_totals(best["totalPrice"]),
                "explanation": f"Recommended {qty} consecutive {category} seats in Row {best['row']} ({', '.join(labels)}) totaling ₹{best['totalPrice']:,}.",
            }

        # Check why exact match didn't succeed
        cheapest_pool = sorted(pool, key=lambda x: x["seatNumber"])[:qty]
        min_total = sum(s["price"] for s in cheapest_pool)
        if budget_val is not None and min_total > budget_val:
            max_affordable_qty = budget_val // max(1, unit_price)
            return {
                "ok": True,
                "found": False,
                "exactMatch": False,
                "adjacent": False,
                "recommendedSeats": [s["seatNumber"] for s in cheapest_pool[:max_affordable_qty]] if max_affordable_qty > 0 else [],
                "subtotal": unit_price * max_affordable_qty if max_affordable_qty > 0 else 0,
                "explanation": (
                    f"Budget ₹{budget_val:,} is below the minimum cost for {qty} {category} seat(s) (₹{min_total:,}). "
                    + (f"At ₹{unit_price:,}/seat, your budget supports up to {max_affordable_qty} {category} seat(s), or try General tier." if max_affordable_qty > 0 else "Consider increasing budget or choosing General tier.")
                ),
            }

        # Budget is sufficient, but no contiguous run exists -> pick minimal-span / lowest seats
        best_split = sorted(pool, key=lambda x: (x["rowLabel"], x["colNumber"]))[:qty]
        split_total = sum(s["price"] for s in best_split)
        labels = [s["seatLabel"] for s in best_split]
        return {
            "ok": True,
            "found": True,
            "exactMatch": False,
            "adjacent": False,
            "category": category,
            "qty": qty,
            "recommendedSeats": [s["seatNumber"] for s in best_split],
            "seatLabels": labels,
            "subtotal": split_total,
            "checkoutPreview": compute_checkout_totals(split_total),
            "explanation": f"No {qty} consecutive seats exist together in {category}; closest available group shown ({', '.join(labels)}) totaling ₹{split_total:,}.",
        }

    # Non-adjacent allowed: choose earliest available seats within budget
    chosen = sorted(pool, key=lambda x: x["seatNumber"])[:qty]
    chosen_total = sum(s["price"] for s in chosen)
    if budget_val is not None and chosen_total > budget_val:
        max_affordable_qty = budget_val // max(1, unit_price)
        return {
            "ok": True,
            "found": False,
            "exactMatch": False,
            "adjacent": False,
            "recommendedSeats": [s["seatNumber"] for s in chosen[:max_affordable_qty]] if max_affordable_qty > 0 else [],
            "subtotal": unit_price * max_affordable_qty if max_affordable_qty > 0 else 0,
            "explanation": f"Budget ₹{budget_val:,} is below the ₹{chosen_total:,} needed for {qty} {category} seat(s).",
        }
    labels = [s["seatLabel"] for s in chosen]
    return {
        "ok": True,
        "found": True,
        "exactMatch": True,
        "adjacent": False,
        "category": category,
        "qty": qty,
        "recommendedSeats": [s["seatNumber"] for s in chosen],
        "seatLabels": labels,
        "subtotal": chosen_total,
        "checkoutPreview": compute_checkout_totals(chosen_total),
        "explanation": f"Best available {category} seats selected ({', '.join(labels)}) totaling ₹{chosen_total:,}.",
    }


def calculate_waitlist_priority(conn, event_row, user_row, seat_category: str, accessibility_need: bool = False):
    """
    Transparent organizer-defined waitlist priority rules.
    Customers cannot freely pick Arbitrary Urgent/High priority.
    Returns (priority_int, priority_reason).
    """
    mode = event_row["priority_rule_mode"] or "organizer_tiers"
    confirmed_prior = conn.execute(
        "SELECT COUNT(*) FROM Bookings WHERE user_id = ? AND status = 'Confirmed'",
        (user_row["id"],),
    ).fetchone()[0]

    if accessibility_need:
        return 2, f"Organizer Rule ({mode}): Verified Accessibility Accommodation"

    if mode == "strict_fifo":
        return 0, "Organizer Rule (strict_fifo): Strict First-In First-Out"

    if mode == "loyalty_first":
        if confirmed_prior >= 2:
            return 2, f"Organizer Rule (loyalty_first): {confirmed_prior} Prior Confirmed Bookings"
        if confirmed_prior == 1:
            return 1, "Organizer Rule (loyalty_first): Returning Attendee (1 Prior Booking)"
        return 0, "Organizer Rule (loyalty_first): New Attendee FIFO"

    # Default: organizer_tiers
    if user_row["is_verified"] and seat_category in ("Premium", "VIP"):
        return 2, f"Organizer Rule (organizer_tiers): Verified Member · {seat_category} Tier"
    if seat_category in ("Premium", "VIP") or user_row["is_verified"] or confirmed_prior >= 1:
        reasons = []
        if seat_category in ("Premium", "VIP"):
            reasons.append(f"{seat_category} Tier")
        if user_row["is_verified"]:
            reasons.append("Verified Member")
        if confirmed_prior >= 1:
            reasons.append("Returning Attendee")
        return 1, f"Organizer Rule (organizer_tiers): {' + '.join(reasons)}"
    return 0, "Organizer Rule (organizer_tiers): Standard General FIFO"


def _promote_event_category_waitlist(conn, event_id: int, seat_category: str):
    """
    Atomically promotes eligible waiting requests ONLY for (event_id, seat_category).
    Enforces priority DESC, id ASC ordering and checks avail >= qty strictly.
    Must be called inside an open transaction!
    """
    ev = conn.execute("SELECT * FROM Events WHERE id = ?", (event_id,)).fetchone()
    if not ev or ev["approval_status"] != "approved":
        return []

    promoted_list = []
    queue_rows = conn.execute(
        """
        SELECT w.*, u.first_name, u.last_name, u.email
        FROM Waitlist w
        JOIN Users u ON u.id = w.user_id
        WHERE w.event_id = ? AND w.seat_category = ? AND w.status = 'waiting'
        ORDER BY w.priority DESC, w.id ASC
        """,
        (event_id, seat_category),
    ).fetchall()

    avail_rows = conn.execute(
        """
        SELECT id, seat_number, price
        FROM Event_Seats
        WHERE event_id = ? AND category = ? AND status = 'available'
        ORDER BY seat_number ASC
        """,
        (event_id, seat_category),
    ).fetchall()
    avail_pool = [dict(r) for r in avail_rows]
    seat_cq = CircularSeatQueue(max(1, len(avail_pool)))
    seat_by_num = ChainedHashMap(max(16, len(avail_pool) * 2))
    for r in avail_pool:
        seat_cq.enqueue(r["seat_number"])
        seat_by_num.put(r["seat_number"], r)

    wait_pq = PriorityWaitQueue()
    for r in queue_rows:
        wait_pq.push(dict(r), int(r["priority"]), int(r["id"]))

    while len(wait_pq) > 0:
        w = wait_pq.peek()
        qty = w["qty"]
        if seat_cq.size < qty:
            # Strict priority fairness: stop so lower-priority rows don't starve a higher-priority group
            break
        wait_pq.pop()
        allocated = [seat_by_num.get(seat_cq.dequeue()) for _ in range(qty)]
        total_amount = sum(s["price"] for s in allocated)
        booking_code = f"VV-B-{secrets.token_hex(4).upper()}"
        now_s = utc_now_str()

        cur = conn.execute(
            """
            INSERT INTO Bookings (booking_code, user_id, event_id, category, qty, total_amount, status, source, created_at)
            VALUES (?, ?, ?, ?, ?, ?, 'Confirmed', 'waitlist', ?)
            """,
            (booking_code, w["user_id"], event_id, seat_category, qty, total_amount, now_s),
        )
        booking_id = cur.lastrowid

        conn.execute(
            """
            INSERT INTO Payments (booking_id, user_id, amount, currency, payment_method, payment_status, transaction_ref, paid_at)
            VALUES (?, ?, ?, 'INR', 'Waitlist Auto-Pay (Simulated)', 'paid', ?, ?)
            """,
            (booking_id, w["user_id"], total_amount, f"TXN-{secrets.token_hex(5).upper()}", now_s),
        )

        seat_nums = []
        for s in allocated:
            conn.execute(
                "UPDATE Event_Seats SET status = 'booked', booking_id = ? WHERE id = ?",
                (booking_id, s["id"]),
            )
            _issue_ticket_record(conn, booking_id, w["user_id"], event_id, s["id"], s["seat_number"], seat_category, now_s)
            seat_nums.append(s["seat_number"])

        conn.execute(
            "UPDATE Waitlist SET status = 'promoted', promoted_at = ?, promoted_booking_id = ? WHERE id = ?",
            (now_s, booking_id, w["id"]),
        )

        user_full = f"{w['first_name']} {w['last_name']}".strip()
        seat_str = ", ".join(str(x) for x in seat_nums)
        conn.execute(
            """
            INSERT INTO Notifications (user_id, event_id, title, message, type, unread, created_at)
            VALUES (?, ?, ?, ?, 'success', 1, ?)
            """,
            (
                w["user_id"],
                event_id,
                "Waitlist Request Promoted!",
                f"You were promoted from waitlist to {seat_category} Seat(s) {seat_str} for {ev['title']}.",
                now_s,
            ),
        )
        conn.execute(
            """
            INSERT INTO Activity_Logs (user_id, event_id, action, actor_name, role, details, created_at)
            VALUES (?, ?, 'Auto-Booked (Waitlist)', ?, 'System', ?, ?)
            """,
            (w["user_id"], event_id, user_full, f"{seat_category} Seat(s): {seat_str} · {ev['title']}", now_s),
        )
        promoted_list.append(
            {
                "waitlistId": w["id"],
                "bookingId": booking_id,
                "name": user_full,
                "event": ev["title"],
                "category": seat_category,
                "seats": seat_str,
            }
        )

    return promoted_list


def build_state_for_user(conn, user, selected_event_id=None):
    events = _get_events_with_inventory(conn, approved_only=(user["role"] == "Customer"), viewer_user=user)
    if selected_event_id is None and events:
        selected_event_id = events[0]["id"]

    active_seats = _get_event_seats_payload(conn, selected_event_id, user) if selected_event_id else []

    # Scope bookings by role
    if user["role"] == "Admin":
        b_where = "1=1"
        b_params = ()
    elif user["role"] == "Organizer":
        b_where = "(b.user_id = ? OR e.organizer_id = ?)"
        b_params = (user["id"], user.get("organizer_id") or -1)
    else:
        b_where = "b.user_id = ?"
        b_params = (user["id"],)

    bookings_rows = conn.execute(
        f"""
        SELECT b.*, e.title AS event_title, e.event_date, e.event_time, e.location,
               v.name AS venue_name, u.first_name, u.last_name, u.email AS user_email
        FROM Bookings b
        JOIN Events e ON e.id = b.event_id
        JOIN Venues v ON v.id = e.venue_id
        JOIN Users u ON u.id = b.user_id
        WHERE {b_where}
        ORDER BY b.id DESC
        """,
        b_params,
    ).fetchall()

    booking_ids = [b["id"] for b in bookings_rows]
    tickets_by_booking = {}
    if booking_ids:
        ph = ",".join("?" for _ in booking_ids)
        t_rows = conn.execute(
            f"SELECT * FROM Tickets WHERE booking_id IN ({ph}) ORDER BY seat_number ASC",
            booking_ids,
        ).fetchall()
        for t in t_rows:
            tickets_by_booking.setdefault(t["booking_id"], []).append(dict(t))

    bookings = []
    for b in bookings_rows:
        t_list = tickets_by_booking.get(b["id"], [])
        seat_nums_str = ", ".join(str(t["seat_number"]) for t in t_list)
        bookings.append(
            {
                "id": b["id"],
                "bookingCode": b["booking_code"],
                "userId": b["user_id"],
                "name": f"{b['first_name']} {b['last_name']}".strip(),
                "email": b["user_email"],
                "eventId": b["event_id"],
                "event": b["event_title"],
                "date": b["event_date"],
                "time": b["event_time"],
                "venue": b["venue_name"],
                "location": b["location"],
                "seat": b["category"],
                "category": b["category"],
                "qty": b["qty"],
                "seatNums": seat_nums_str,
                "status": b["status"],
                "source": b["source"],
                "bookedDate": b["created_at"][:10],
                "bookedAt": b["created_at"],
                "subtotal": b["subtotal_amount"] if "subtotal_amount" in b.keys() and b["subtotal_amount"] else b["total_amount"],
                "platformFee": b["fee_amount"] if "fee_amount" in b.keys() else 0,
                "taxAmount": b["tax_amount"] if "tax_amount" in b.keys() else 0,
                "price": b["total_amount"],
                "tickets": [
                    {
                        "id": t["id"],
                        "ticketCode": t["ticket_code"],
                        "seatNumber": t["seat_number"],
                        "category": t["category"],
                        "status": t["status"],
                        "displayStatus": compute_ticket_display_status(t["status"], b["event_date"], b["status"]),
                        "checkedInAt": t["checked_in_at"] if "checked_in_at" in t.keys() else None,
                        "qrPayload": (
                            format_qr_payload(decrypt_qr_token(t["qr_token_enc"], t["ticket_code"]), t["ticket_code"])
                            if t["user_id"] == user["id"] and t.get("qr_token_enc")
                            else ""
                        ),
                    }
                    for t in t_list
                ],
            }
        )

    # Waitlist entries partitioned per (event_id, seat_category), computing live queue position inside that partition
    all_waiting = conn.execute(
        """
        SELECT w.*, e.title AS event_title, e.event_date, e.organizer_id,
               u.first_name, u.last_name, u.email AS user_email
        FROM Waitlist w
        JOIN Events e ON e.id = w.event_id
        JOIN Users u ON u.id = w.user_id
        WHERE w.status = 'waiting'
        ORDER BY w.event_id ASC, w.seat_category ASC, w.priority DESC, w.id ASC
        """
    ).fetchall()

    partition_pos = {}
    waitlist = []
    for w in all_waiting:
        pkey = (w["event_id"], w["seat_category"])
        partition_pos[pkey] = partition_pos.get(pkey, 0) + 1
        pos = partition_pos[pkey]

        is_mine = w["user_id"] == user["id"]
        can_manage = (
            user["role"] == "Admin"
            or (user["role"] == "Organizer" and w["organizer_id"] == user.get("organizer_id"))
        )
        if not (is_mine or can_manage):
            continue

        waitlist.append(
            {
                "id": w["id"],
                "userId": w["user_id"],
                "isMine": is_mine,
                "name": f"{w['first_name']} {w['last_name']}".strip(),
                "email": w["user_email"],
                "eventId": w["event_id"],
                "event": w["event_title"],
                "date": w["event_date"],
                "seat": w["seat_category"],
                "category": w["seat_category"],
                "qty": w["qty"],
                "priority": w["priority"],
                "priorityReason": w["priority_reason"],
                "queuePosition": pos,
                "time": w["joined_at"],
            }
        )

    wishlist = [
        r["event_id"]
        for r in conn.execute("SELECT event_id FROM Wishlists WHERE user_id = ? ORDER BY id DESC", (user["id"],)).fetchall()
    ]

    notifications = [
        {
            "id": r["id"],
            "eventId": r["event_id"],
            "title": r["title"],
            "message": r["message"],
            "type": r["type"],
            "time": r["created_at"],
            "unread": bool(r["unread"]),
        }
        for r in conn.execute(
            "SELECT * FROM Notifications WHERE user_id = ? ORDER BY id DESC LIMIT 40",
            (user["id"],),
        ).fetchall()
    ]

    if user["role"] == "Admin":
        act_rows = conn.execute("SELECT * FROM Activity_Logs ORDER BY id DESC LIMIT 30").fetchall()
    elif user["role"] == "Organizer":
        act_rows = conn.execute(
            """
            SELECT a.* FROM Activity_Logs a
            LEFT JOIN Events e ON e.id = a.event_id
            WHERE a.user_id = ? OR e.organizer_id = ?
            ORDER BY a.id DESC LIMIT 30
            """,
            (user["id"], user.get("organizer_id") or -1),
        ).fetchall()
    else:
        act_rows = conn.execute(
            "SELECT * FROM Activity_Logs WHERE user_id = ? ORDER BY id DESC LIMIT 30",
            (user["id"],),
        ).fetchall()

    activity = [
        {
            "id": r["id"],
            "action": r["action"],
            "user": r["actor_name"],
            "role": r["role"],
            "event": str(r["event_id"] or ""),
            "details": r["details"],
            "time": r["created_at"],
        }
        for r in act_rows
    ]

    promotions_count = conn.execute(
        "SELECT COUNT(*) FROM Waitlist WHERE status = 'promoted' AND (user_id = ? OR ? IN ('Admin', 'Organizer'))",
        (user["id"], user["role"]),
    ).fetchone()[0]

    recommended = _get_recommended_events(conn, events, user)
    safe_user = _safe_user_dict(user)
    return {
        "loggedIn": True,
        "currentUser": safe_user,
        "profile": safe_user,
        "events": events,
        "recommendedEvents": recommended,
        "selectedEventId": selected_event_id,
        "selectedEventSeats": active_seats,
        "tickets": bookings,
        "bookings": bookings,
        "waitQueue": waitlist,
        "wishlist": wishlist,
        "notifications": notifications,
        "activity": activity,
        "promotionsCount": promotions_count,
        "lightMode": bool(user["light_mode"]),
    }


def handle_action(action, data):
    conn = get_conn()
    try:
        if action == "get_public_events":
            user = _resolve_session_user(conn, data.get("sessionToken"))
            filters = data.get("filters") or {}
            all_approved = _get_events_with_inventory(conn, approved_only=True, viewer_user=user)
            events = _get_events_with_inventory(conn, approved_only=True, viewer_user=user, filters=filters) if filters else all_approved
            recommended = _get_recommended_events(conn, all_approved, user)
            sel_id = int(data.get("eventId")) if data.get("eventId") else (events[0]["id"] if events else None)
            seats = _get_event_seats_payload(conn, sel_id, user) if sel_id else []
            return {
                "ok": True,
                "events": events,
                "recommendedEvents": recommended,
                "selectedEventId": sel_id,
                "seats": seats,
            }

        if action == "get_event_detail":
            event_id = int(data.get("eventId") or 0)
            user = _resolve_session_user(conn, data.get("sessionToken"))
            ev_list = [e for e in _get_events_with_inventory(conn, approved_only=False, viewer_user=user) if e["id"] == event_id]
            if not ev_list:
                return {"ok": False, "status": 404, "error": "Event not found."}
            seats = _get_event_seats_payload(conn, event_id, user)
            return {"ok": True, "event": ev_list[0], "seats": seats}

        if action == "get_event_seats":
            event_id = int(data.get("eventId") or 0)
            if not event_id:
                return {"ok": False, "status": 400, "error": "eventId is required."}
            user = _resolve_session_user(conn, data.get("sessionToken"))
            ev = conn.execute("SELECT id, title, general_price, vip_price, premium_price, priority_rule_mode FROM Events WHERE id = ?", (event_id,)).fetchone()
            if not ev:
                return {"ok": False, "status": 404, "error": "Event not found."}
            seats = _get_event_seats_payload(conn, event_id, user)
            return {
                "ok": True,
                "eventId": event_id,
                "priorityRuleMode": ev["priority_rule_mode"],
                "seats": seats,
            }

        if action == "recommend_seats":
            event_id = int(data.get("eventId") or 0)
            category = (data.get("category") or "General").strip()
            qty = int(data.get("qty") or 1)
            max_budget = data.get("maxBudget")
            prefer_adjacent = bool(data.get("preferAdjacent", True))
            if not event_id:
                return {"ok": False, "status": 400, "error": "eventId is required."}
            if category not in CATEGORIES:
                return {"ok": False, "status": 400, "error": "Invalid seat category."}
            if qty < 1 or qty > 10:
                return {"ok": False, "status": 400, "error": "Quantity must be between 1 and 10."}
            user = _resolve_session_user(conn, data.get("sessionToken"))
            return _recommend_seats_algo(conn, event_id, category, qty, max_budget, prefer_adjacent, user)

        if action == "register":
            first_name = (data.get("firstName") or "").strip()[:60]
            last_name = (data.get("lastName") or "").strip()[:60]
            email = (data.get("email") or "").strip().lower()[:120]
            password = data.get("password") or ""
            role = (data.get("role") or "Customer").strip()
            org_name = (data.get("organizationName") or "").strip()[:100]
            phone = (data.get("phone") or "").strip()[:30]
            city = (data.get("city") or "").strip()[:60]
            user_agent = (data.get("userAgent") or "")[:160]

            if not first_name:
                return {"ok": False, "status": 400, "error": "First name is required."}
            if not validate_email(email):
                return {"ok": False, "status": 400, "error": "Please enter a valid email address."}
            pw_err = validate_password_strength(password)
            if pw_err:
                return {"ok": False, "status": 400, "error": pw_err}
            if role not in ("Customer", "Organizer"):
                return {"ok": False, "status": 403, "error": "Self-registration is allowed only for Customer or Organizer roles."}
            if role == "Organizer" and not org_name:
                return {"ok": False, "status": 400, "error": "Organization name is required for Organizer accounts."}

            conn.execute("BEGIN IMMEDIATE")
            try:
                existing = conn.execute("SELECT id FROM Users WHERE lower(email) = ?", (email,)).fetchone()
                if existing:
                    conn.execute("ROLLBACK")
                    return {"ok": False, "status": 409, "error": "An account with this email already exists."}

                now_s = utc_now_str()
                cur = conn.execute(
                    """
                    INSERT INTO Users (
                      first_name, last_name, email, password_hash, role,
                      phone, city, is_verified, is_active, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, 0, 1, ?, ?)
                    """,
                    (first_name, last_name, email, hash_password(password), role, phone, city, now_s, now_s),
                )
                user_id = cur.lastrowid

                if role == "Organizer":
                    conn.execute(
                        """
                        INSERT INTO Organizers (user_id, organization_name, contact_email, verified_status, created_at)
                        VALUES (?, ?, ?, 'verified', ?)
                        """,
                        (user_id, org_name, email, now_s),
                    )

                prev_tok = data.get("prevSessionToken") or ""
                if prev_tok:
                    conn.execute("DELETE FROM Sessions WHERE token_hash = ?", (hash_session_token(prev_tok),))
                raw_token = secrets.token_urlsafe(32)
                conn.execute(
                    """
                    INSERT INTO Sessions (token_hash, user_id, expires_at, created_at, user_agent)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (hash_session_token(raw_token), user_id, utc_future_str(7), now_s, user_agent),
                )
                conn.execute(
                    """
                    INSERT INTO Activity_Logs (user_id, action, actor_name, role, details, created_at)
                    VALUES (?, 'Registered', ?, ?, ?, ?)
                    """,
                    (user_id, f"{first_name} {last_name}".strip(), role, f"Account created ({role})", now_s),
                )
                conn.execute("COMMIT")
            except Exception:
                conn.execute("ROLLBACK")
                raise

            user = _resolve_session_user(conn, raw_token)
            return {"ok": True, "sessionToken": raw_token, "state": build_state_for_user(conn, user)}

        if action == "login":
            email = (data.get("email") or "").strip().lower()
            password = data.get("password") or ""
            user_agent = (data.get("userAgent") or "")[:160]

            if not validate_email(email) or not password:
                return {"ok": False, "status": 400, "error": "Email and password are required."}

            u_row = conn.execute("SELECT * FROM Users WHERE lower(email) = ?", (email,)).fetchone()
            if not u_row or not verify_password(password, u_row["password_hash"]):
                return {"ok": False, "status": 401, "error": "Invalid email or password."}
            if not u_row["is_active"]:
                return {"ok": False, "status": 403, "error": "Account is deactivated. Contact support."}

            prev_tok = data.get("prevSessionToken") or ""
            raw_token = secrets.token_urlsafe(32)
            now_s = utc_now_str()
            conn.execute("BEGIN IMMEDIATE")
            try:
                conn.execute("DELETE FROM Sessions WHERE expires_at <= datetime('now')")
                if prev_tok:
                    conn.execute("DELETE FROM Sessions WHERE token_hash = ?", (hash_session_token(prev_tok),))
                conn.execute(
                    """
                    INSERT INTO Sessions (token_hash, user_id, expires_at, created_at, user_agent)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (hash_session_token(raw_token), u_row["id"], utc_future_str(7), now_s, user_agent),
                )
                conn.execute("COMMIT")
            except Exception:
                conn.execute("ROLLBACK")
                raise

            user = _resolve_session_user(conn, raw_token)
            return {"ok": True, "sessionToken": raw_token, "state": build_state_for_user(conn, user)}

        if action == "logout":
            token = data.get("sessionToken") or ""
            if token:
                conn.execute("DELETE FROM Sessions WHERE token_hash = ?", (hash_session_token(token),))
            return {"ok": True}

        if action == "ai_recommendations":
            user = _resolve_session_user(conn, data.get("sessionToken"))
            all_approved = _get_events_with_inventory(conn, approved_only=True, viewer_user=user)
            sim_id = data.get("similarToEventId")
            limit = min(12, max(1, int(data.get("limit") or 6)))
            return ai_recommend_events(conn, all_approved, viewer_user=user, similar_to_id=sim_id, limit=limit)

        if action == "ai_search":
            user = _resolve_session_user(conn, data.get("sessionToken"))
            all_approved = _get_events_with_inventory(conn, approved_only=True, viewer_user=user)
            query = (data.get("query") or data.get("q") or "").strip()[:250]
            return ai_smart_search(all_approved, query)

        if action == "ai_chat":
            user = _resolve_session_user(conn, data.get("sessionToken"))
            all_approved = _get_events_with_inventory(conn, approved_only=True, viewer_user=user)
            message = (data.get("message") or "").strip()
            event_id = data.get("eventId")
            return ai_assistant_reply(conn, all_approved, user, message, context_event_id=event_id)

        if action == "dsa_benchmark":
            n = int(data.get("n") or 500)
            return run_dsa_benchmarks(n)

        # Auth required for all actions below
        user = _resolve_session_user(conn, data.get("sessionToken"))
        if not user:
            return {"ok": False, "status": 401, "error": "Authentication required."}

        if action == "ai_demand":
            if user["role"] not in ("Organizer", "Admin"):
                return {"ok": False, "status": 403, "error": "Access denied: Organizer or Admin role required."}
            all_events = _get_events_with_inventory(conn, approved_only=False, viewer_user=user)
            event_id = data.get("eventId")
            return ai_demand_prediction(conn, all_events, user, event_id=event_id)

        if action == "ai_organizer_insights":
            if user["role"] not in ("Organizer", "Admin"):
                return {"ok": False, "status": 403, "error": "Access denied: Organizer or Admin role required."}
            all_events = _get_events_with_inventory(conn, approved_only=False, viewer_user=user)
            return ai_organizer_insights(conn, all_events, user)

        if action == "get_state":
            sel_id = int(data["eventId"]) if data.get("eventId") else None
            return {"ok": True, "state": build_state_for_user(conn, user, sel_id)}

        if action == "book_ticket":
            event_id = int(data.get("eventId") or 0)
            category = (data.get("category") or data.get("seat") or "General").strip()
            manual_seats = [int(s) for s in (data.get("manualSeats") or [])]
            qty = len(manual_seats) if manual_seats else int(data.get("qty") or 1)
            auto_waitlist = bool(data.get("autoWaitlist", True))
            accessibility_need = bool(data.get("accessibilityNeed", False))
            idempotency_key = (data.get("idempotencyKey") or "").strip()[:80] or None

            if not event_id:
                return {"ok": False, "status": 400, "error": "Please select an event."}
            if category not in CATEGORIES:
                return {"ok": False, "status": 400, "error": "Seat category must be General, VIP, or Premium."}
            if qty < 1 or qty > 10:
                return {"ok": False, "status": 400, "error": "Seat quantity must be between 1 and 10."}
            if len(manual_seats) != len(set(manual_seats)):
                return {"ok": False, "status": 400, "error": "Duplicate seat numbers in request."}

            conn.execute("BEGIN IMMEDIATE")
            try:
                if idempotency_key:
                    prev_b = conn.execute(
                        "SELECT id FROM Bookings WHERE user_id = ? AND idempotency_key = ?",
                        (user["id"], idempotency_key),
                    ).fetchone()
                    if prev_b:
                        conn.execute("ROLLBACK")
                        return {"ok": False, "status": 409, "error": "Duplicate booking submission blocked."}

                ev = conn.execute(
                    "SELECT * FROM Events WHERE id = ? AND approval_status = 'approved' AND COALESCE(event_status, 'active') = 'active'",
                    (event_id,),
                ).fetchone()
                if not ev:
                    conn.execute("ROLLBACK")
                    return {"ok": False, "status": 404, "error": "Approved event not found."}

                if manual_seats:
                    ph = ",".join("?" for _ in manual_seats)
                    chosen = conn.execute(
                        f"""
                        SELECT id, seat_number, category, price, status
                        FROM Event_Seats
                        WHERE event_id = ? AND seat_number IN ({ph})
                        ORDER BY seat_number ASC
                        """,
                        [event_id, *manual_seats],
                    ).fetchall()

                    if len(chosen) != len(manual_seats):
                        conn.execute("ROLLBACK")
                        return {"ok": False, "status": 400, "error": "One or more selected seats do not exist for this event."}

                    bad_cat = [str(r["seat_number"]) for r in chosen if r["category"] != category]
                    if bad_cat:
                        conn.execute("ROLLBACK")
                        return {
                            "ok": False,
                            "status": 400,
                            "error": f"Seat category mismatch: Seat(s) {', '.join(bad_cat)} do not belong to {category} tier.",
                        }

                    taken = [str(r["seat_number"]) for r in chosen if r["status"] != "available"]
                    if taken:
                        conn.execute("ROLLBACK")
                        return {
                            "ok": False,
                            "status": 409,
                            "error": f"Seat(s) {', '.join(taken)} are already booked for {ev['title']}.",
                        }

                    _cleanup_expired_holds(conn)
                    ph_holds = ",".join("?" for _ in manual_seats)
                    other_holds = conn.execute(
                        f"""
                        SELECT seat_number FROM Seat_Holds
                        WHERE event_id = ? AND seat_number IN ({ph_holds}) AND user_id != ?
                        """,
                        [event_id, *manual_seats, user["id"]],
                    ).fetchall()
                    if other_holds:
                        held_nums = [str(h["seat_number"]) for h in other_holds]
                        conn.execute("ROLLBACK")
                        return {
                            "ok": False,
                            "status": 409,
                            "error": f"Seat(s) {', '.join(held_nums)} are temporarily held by another customer.",
                        }
                    allocated = [dict(r) for r in chosen]
                else:
                    _cleanup_expired_holds(conn)
                    allocated_all = [dict(r) for r in conn.execute(
                        """
                        SELECT es.id, es.seat_number, es.category, es.price
                        FROM Event_Seats es
                        LEFT JOIN Seat_Holds sh
                          ON sh.event_id = es.event_id AND sh.seat_number = es.seat_number AND sh.user_id != ?
                        WHERE es.event_id = ? AND es.category = ? AND es.status = 'available' AND sh.id IS NULL
                        ORDER BY es.seat_number ASC
                        """,
                        (user["id"], event_id, category),
                    ).fetchall()]
                    if len(allocated_all) < qty:
                        avail = allocated_all
                    else:
                        seat_map = ChainedHashMap(max(16, len(allocated_all) * 2))
                        for s_row in allocated_all:
                            seat_map.put(s_row["seat_number"], s_row)
                        cq_res = c_eval_seat_alloc([s["seat_number"] for s in allocated_all], qty, max(len(allocated_all), ev["total_capacity"] or 50))
                        if cq_res.get("ok") and len(cq_res.get("allocated", [])) == qty:
                            avail = [seat_map.get(snum) for snum in cq_res["allocated"]]
                        else:
                            avail = allocated_all[:qty]
                    if len(avail) < qty:
                        if not auto_waitlist:
                            conn.execute("ROLLBACK")
                            return {
                                "ok": False,
                                "status": 409,
                                "insufficientSeats": True,
                                "availableCount": len(avail),
                                "error": f"Only {len(avail)} {category} seat(s) available for {ev['title']} ({qty} requested).",
                            }

                        # Place onto event+category waitlist atomically
                        dup_wait = conn.execute(
                            """
                            SELECT id FROM Waitlist
                            WHERE user_id = ? AND event_id = ? AND seat_category = ? AND status = 'waiting'
                            """,
                            (user["id"], event_id, category),
                        ).fetchone()
                        if dup_wait:
                            conn.execute("ROLLBACK")
                            return {
                                "ok": False,
                                "status": 409,
                                "error": f"You are already in the {category} waitlist for {ev['title']}.",
                            }

                        pri, reason = calculate_waitlist_priority(conn, ev, user, category, accessibility_need)
                        now_s = utc_now_str()
                        w_cur = conn.execute(
                            """
                            INSERT INTO Waitlist (user_id, event_id, seat_category, qty, priority, priority_reason, status, joined_at)
                            VALUES (?, ?, ?, ?, ?, ?, 'waiting', ?)
                            """,
                            (user["id"], event_id, category, qty, pri, reason, now_s),
                        )
                        w_id = w_cur.lastrowid
                        user_name = f"{user['first_name']} {user['last_name']}".strip()
                        conn.execute(
                            """
                            INSERT INTO Notifications (user_id, event_id, title, message, type, unread, created_at)
                            VALUES (?, ?, 'Added to Waitlist', ?, 'info', 1, ?)
                            """,
                            (user["id"], event_id, f"Added to {ev['title']} ({category} × {qty}) waitlist · {reason}", now_s),
                        )
                        conn.execute(
                            """
                            INSERT INTO Activity_Logs (user_id, event_id, action, actor_name, role, details, created_at)
                            VALUES (?, ?, 'Queued', ?, ?, ?, ?)
                            """,
                            (user["id"], event_id, user_name, user["role"], f"{category} × {qty} · {reason}", now_s),
                        )
                        conn.execute("COMMIT")
                        return {
                            "ok": True,
                            "waitlisted": True,
                            "waitlistId": w_id,
                            "priority": pri,
                            "priorityReason": reason,
                            "state": build_state_for_user(conn, user, event_id),
                        }
                    allocated = [dict(r) for r in avail]

                subtotal_amount = sum(s["price"] for s in allocated)
                totals = compute_checkout_totals(subtotal_amount)
                total_amount = totals["totalAmount"]
                booking_code = f"VV-B-{secrets.token_hex(4).upper()}"
                now_s = utc_now_str()

                cur = conn.execute(
                    """
                    INSERT INTO Bookings (
                      booking_code, user_id, event_id, category, qty,
                      subtotal_amount, fee_amount, tax_amount, total_amount,
                      status, source, idempotency_key, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'Confirmed', 'direct', ?, ?)
                    """,
                    (
                        booking_code, user["id"], event_id, category, qty,
                        totals["subtotal"], totals["platformFee"], totals["taxAmount"], total_amount,
                        idempotency_key, now_s,
                    ),
                )
                booking_id = cur.lastrowid

                conn.execute(
                    """
                    INSERT INTO Payments (booking_id, user_id, amount, currency, payment_method, payment_status, transaction_ref, paid_at)
                    VALUES (?, ?, ?, 'INR', 'Sandbox Checkout (Simulated)', 'paid', ?, ?)
                    """,
                    (booking_id, user["id"], total_amount, f"TXN-{secrets.token_hex(5).upper()}", now_s),
                )
                conn.execute("DELETE FROM Seat_Holds WHERE event_id = ? AND user_id = ?", (event_id, user["id"]))

                seat_nums = []
                for s in allocated:
                    upd = conn.execute(
                        "UPDATE Event_Seats SET status = 'booked', booking_id = ? WHERE id = ? AND status = 'available'",
                        (booking_id, s["id"]),
                    )
                    if upd.rowcount != 1:
                        conn.execute("ROLLBACK")
                        return {"ok": False, "status": 409, "error": f"Seat #{s['seat_number']} was booked concurrently."}

                    _issue_ticket_record(conn, booking_id, user["id"], event_id, s["id"], s["seat_number"], category, now_s)
                    seat_nums.append(s["seat_number"])

                seat_str = ", ".join(str(x) for x in seat_nums)
                user_name = f"{user['first_name']} {user['last_name']}".strip()
                conn.execute(
                    """
                    INSERT INTO Notifications (user_id, event_id, title, message, type, unread, created_at)
                    VALUES (?, ?, 'Booking Confirmed', ?, 'success', 1, ?)
                    """,
                    (user["id"], event_id, f"Booking #{booking_id} confirmed for {ev['title']} ({category} Seat {seat_str}).", now_s),
                )
                conn.execute(
                    """
                    INSERT INTO Activity_Logs (user_id, event_id, action, actor_name, role, details, created_at)
                    VALUES (?, ?, 'Booked', ?, ?, ?, ?)
                    """,
                    (user["id"], event_id, user_name, user["role"], f"{ev['title']} · {category} Seat(s): {seat_str}", now_s),
                )
                conn.execute("COMMIT")
            except sqlite3.IntegrityError as exc:
                conn.execute("ROLLBACK")
                return {"ok": False, "status": 409, "error": f"Conflict during booking: {exc}"}
            except Exception:
                conn.execute("ROLLBACK")
                raise

            return {
                "ok": True,
                "waitlisted": False,
                "ticketId": booking_id,
                "bookingId": booking_id,
                "bookingCode": booking_code,
                "eventId": event_id,
                "category": category,
                "checkoutPreview": totals,
                "state": build_state_for_user(conn, user, event_id),
            }

        if action == "cancel_booking":
            booking_id = int(data.get("id") or 0)
            conn.execute("BEGIN IMMEDIATE")
            try:
                b = conn.execute(
                    """
                    SELECT b.*, e.organizer_id, e.title AS event_title
                    FROM Bookings b
                    JOIN Events e ON e.id = b.event_id
                    WHERE b.id = ?
                    """,
                    (booking_id,),
                ).fetchone()
                if not b:
                    conn.execute("ROLLBACK")
                    return {"ok": False, "status": 404, "error": "Booking not found."}

                allowed = (
                    b["user_id"] == user["id"]
                    or user["role"] == "Admin"
                    or (user["role"] == "Organizer" and b["organizer_id"] == user.get("organizer_id"))
                )
                if not allowed:
                    conn.execute("ROLLBACK")
                    return {"ok": False, "status": 403, "error": "You are not authorized to cancel this booking."}
                if b["status"] == "Cancelled":
                    conn.execute("ROLLBACK")
                    return {"ok": False, "status": 400, "error": "Booking is already cancelled."}

                checked_in = conn.execute(
                    "SELECT COUNT(*) FROM Tickets WHERE booking_id = ? AND status = 'Checked-In'",
                    (booking_id,),
                ).fetchone()[0]
                if checked_in > 0:
                    conn.execute("ROLLBACK")
                    return {"ok": False, "status": 400, "error": "Checked-in tickets cannot be cancelled."}

                now_s = utc_now_str()
                released_rows = conn.execute(
                    "SELECT seat_number FROM Event_Seats WHERE booking_id = ? ORDER BY seat_number ASC",
                    (booking_id,),
                ).fetchall()
                seat_str = ", ".join(str(r["seat_number"]) for r in released_rows)

                conn.execute(
                    "UPDATE Bookings SET status = 'Cancelled', cancelled_at = ? WHERE id = ?",
                    (now_s, booking_id),
                )
                conn.execute(
                    "UPDATE Tickets SET status = 'Cancelled' WHERE booking_id = ?",
                    (booking_id,),
                )
                conn.execute(
                    "UPDATE Payments SET payment_status = 'refunded' WHERE booking_id = ? AND payment_status = 'paid'",
                    (booking_id,),
                )
                conn.execute(
                    "UPDATE Event_Seats SET status = 'available', booking_id = NULL WHERE booking_id = ?",
                    (booking_id,),
                )

                user_name = f"{user['first_name']} {user['last_name']}".strip()
                conn.execute(
                    """
                    INSERT INTO Notifications (user_id, event_id, title, message, type, unread, created_at)
                    VALUES (?, ?, 'Booking Cancelled', ?, 'info', 1, ?)
                    """,
                    (b["user_id"], b["event_id"], f"Booking #{booking_id} cancelled; {b['category']} seat(s) {seat_str} released.", now_s),
                )
                conn.execute(
                    """
                    INSERT INTO Activity_Logs (user_id, event_id, action, actor_name, role, details, created_at)
                    VALUES (?, ?, 'Cancelled', ?, ?, ?, ?)
                    """,
                    (user["id"], b["event_id"], user_name, user["role"], f"{b['event_title']} · Released {b['category']} Seat(s): {seat_str}", now_s),
                )

                promoted = _promote_event_category_waitlist(conn, b["event_id"], b["category"])
                conn.execute("COMMIT")
            except Exception:
                conn.execute("ROLLBACK")
                raise

            return {
                "ok": True,
                "eventId": b["event_id"],
                "category": b["category"],
                "promoted": promoted,
                "state": build_state_for_user(conn, user, b["event_id"]),
            }

        if action == "join_queue":
            event_id = int(data.get("eventId") or 0)
            category = (data.get("category") or data.get("seat") or "General").strip()
            qty = int(data.get("qty") or 1)
            accessibility_need = bool(data.get("accessibilityNeed", False))

            if not event_id:
                return {"ok": False, "status": 400, "error": "Event is required."}
            if category not in CATEGORIES:
                return {"ok": False, "status": 400, "error": "Invalid seat category."}
            if qty < 1 or qty > 10:
                return {"ok": False, "status": 400, "error": "Quantity must be between 1 and 10."}

            conn.execute("BEGIN IMMEDIATE")
            try:
                ev = conn.execute("SELECT * FROM Events WHERE id = ? AND approval_status = 'approved' AND COALESCE(event_status, 'active') = 'active'", (event_id,)).fetchone()
                if not ev:
                    conn.execute("ROLLBACK")
                    return {"ok": False, "status": 404, "error": "Event not found."}

                dup = conn.execute(
                    "SELECT id FROM Waitlist WHERE user_id = ? AND event_id = ? AND seat_category = ? AND status = 'waiting'",
                    (user["id"], event_id, category),
                ).fetchone()
                if dup:
                    conn.execute("ROLLBACK")
                    return {"ok": False, "status": 409, "error": f"You already have an active {category} waitlist request for {ev['title']}."}

                pri, reason = calculate_waitlist_priority(conn, ev, user, category, accessibility_need)
                now_s = utc_now_str()
                cur = conn.execute(
                    """
                    INSERT INTO Waitlist (user_id, event_id, seat_category, qty, priority, priority_reason, status, joined_at)
                    VALUES (?, ?, ?, ?, ?, ?, 'waiting', ?)
                    """,
                    (user["id"], event_id, category, qty, pri, reason, now_s),
                )
                w_id = cur.lastrowid
                user_name = f"{user['first_name']} {user['last_name']}".strip()
                conn.execute(
                    """
                    INSERT INTO Notifications (user_id, event_id, title, message, type, unread, created_at)
                    VALUES (?, ?, 'Joined Waitlist', ?, 'info', 1, ?)
                    """,
                    (user["id"], event_id, f"Joined {category} waitlist for {ev['title']} ({qty} seat(s)) · {reason}", now_s),
                )
                conn.execute(
                    """
                    INSERT INTO Activity_Logs (user_id, event_id, action, actor_name, role, details, created_at)
                    VALUES (?, ?, 'Queued', ?, ?, ?, ?)
                    """,
                    (user["id"], event_id, user_name, user["role"], f"{ev['title']} · {category} × {qty} ({reason})", now_s),
                )
                conn.execute("COMMIT")
            except Exception:
                conn.execute("ROLLBACK")
                raise

            return {
                "ok": True,
                "waitlistId": w_id,
                "priority": pri,
                "priorityReason": reason,
                "state": build_state_for_user(conn, user, event_id),
            }

        if action == "leave_queue":
            wait_id = int(data.get("id") or 0)
            w = conn.execute(
                """
                SELECT w.*, e.organizer_id FROM Waitlist w
                JOIN Events e ON e.id = w.event_id
                WHERE w.id = ? AND w.status = 'waiting'
                """,
                (wait_id,),
            ).fetchone()
            if not w:
                return {"ok": False, "status": 404, "error": "Active waitlist entry not found."}

            allowed = (
                w["user_id"] == user["id"]
                or user["role"] == "Admin"
                or (user["role"] == "Organizer" and w["organizer_id"] == user.get("organizer_id"))
            )
            if not allowed:
                return {"ok": False, "status": 403, "error": "Not authorized to remove this waitlist entry."}

            conn.execute("BEGIN IMMEDIATE")
            try:
                conn.execute("UPDATE Waitlist SET status = 'cancelled' WHERE id = ?", (wait_id,))
                conn.execute("COMMIT")
            except Exception:
                conn.execute("ROLLBACK")
                raise
            return {"ok": True, "state": build_state_for_user(conn, user, w["event_id"])}

        if action == "promote_queue":
            if user["role"] not in ("Organizer", "Admin"):
                return {"ok": False, "status": 403, "error": "Only Organizers or Admins can trigger waitlist promotion."}

            event_id = int(data.get("eventId") or 0)
            category = (data.get("category") or "").strip()
            conn.execute("BEGIN IMMEDIATE")
            try:
                promoted = []
                if event_id and category in CATEGORIES:
                    ev = conn.execute("SELECT organizer_id FROM Events WHERE id = ?", (event_id,)).fetchone()
                    if not ev:
                        conn.execute("ROLLBACK")
                        return {"ok": False, "status": 404, "error": "Event not found."}
                    if user["role"] == "Organizer" and ev["organizer_id"] != user.get("organizer_id"):
                        conn.execute("ROLLBACK")
                        return {"ok": False, "status": 403, "error": "You can promote waitlist requests only for your own events."}
                    promoted = _promote_event_category_waitlist(conn, event_id, category)
                else:
                    # Scope strictly to authorized events
                    if user["role"] == "Admin":
                        pairs = conn.execute(
                            "SELECT DISTINCT event_id, seat_category FROM Waitlist WHERE status = 'waiting'"
                        ).fetchall()
                    else:
                        pairs = conn.execute(
                            """
                            SELECT DISTINCT w.event_id, w.seat_category
                            FROM Waitlist w JOIN Events e ON e.id = w.event_id
                            WHERE w.status = 'waiting' AND e.organizer_id = ?
                            """,
                            (user.get("organizer_id") or -1,),
                        ).fetchall()
                    for p in pairs:
                        promoted.extend(_promote_event_category_waitlist(conn, p["event_id"], p["seat_category"]))
                conn.execute("COMMIT")
            except Exception:
                conn.execute("ROLLBACK")
                raise

            return {"ok": True, "promoted": promoted, "state": build_state_for_user(conn, user, event_id or None)}

        if action == "toggle_wishlist":
            event_id = int(data.get("eventId") or 0)
            ev = conn.execute("SELECT id FROM Events WHERE id = ?", (event_id,)).fetchone()
            if not ev:
                return {"ok": False, "status": 404, "error": "Event not found."}
            exists = conn.execute(
                "SELECT id FROM Wishlists WHERE user_id = ? AND event_id = ?",
                (user["id"], event_id),
            ).fetchone()
            conn.execute("BEGIN IMMEDIATE")
            try:
                if exists:
                    conn.execute("DELETE FROM Wishlists WHERE id = ?", (exists["id"],))
                    added = False
                else:
                    conn.execute("INSERT INTO Wishlists (user_id, event_id) VALUES (?, ?)", (user["id"], event_id))
                    added = True
                conn.execute("COMMIT")
            except Exception:
                conn.execute("ROLLBACK")
                raise
            return {"ok": True, "added": added, "state": build_state_for_user(conn, user)}

        if action == "save_profile":
            first_name = (data.get("firstName") or user["first_name"]).strip()[:60]
            last_name = (data.get("lastName") or "").strip()[:60]
            phone = (data.get("phone") or "").strip()[:30]
            city = (data.get("city") or "").strip()[:60]
            bio = (data.get("bio") or "").strip()[:300]
            avatar_theme = (data.get("avatarTheme") or "").strip()[:120]
            if not first_name:
                return {"ok": False, "status": 400, "error": "First name cannot be empty."}
            conn.execute("BEGIN IMMEDIATE")
            try:
                conn.execute(
                    """
                    UPDATE Users
                    SET first_name=?, last_name=?, phone=?, city=?, bio=?, avatar_theme=?, updated_at=?
                    WHERE id=?
                    """,
                    (first_name, last_name, phone, city, bio, avatar_theme, utc_now_str(), user["id"]),
                )
                conn.execute("COMMIT")
            except Exception:
                conn.execute("ROLLBACK")
                raise
            fresh_user = _resolve_session_user(conn, data.get("sessionToken"))
            return {"ok": True, "state": build_state_for_user(conn, fresh_user)}

        if action == "save_preferences":
            if "lightMode" in data:
                conn.execute(
                    "UPDATE Users SET light_mode = ?, updated_at = ? WHERE id = ?",
                    (1 if data["lightMode"] else 0, utc_now_str(), user["id"]),
                )
            fresh_user = _resolve_session_user(conn, data.get("sessionToken"))
            return {"ok": True, "state": build_state_for_user(conn, fresh_user)}

        if action == "mark_notif_read":
            notif_id = data.get("id")
            if notif_id is None:
                conn.execute("UPDATE Notifications SET unread = 0 WHERE user_id = ?", (user["id"],))
            else:
                conn.execute("UPDATE Notifications SET unread = 0 WHERE id = ? AND user_id = ?", (int(notif_id), user["id"]))
            return {"ok": True, "state": build_state_for_user(conn, user)}

        if action == "clear_notifications":
            conn.execute("DELETE FROM Notifications WHERE user_id = ?", (user["id"],))
            return {"ok": True, "state": build_state_for_user(conn, user)}

        if action == "hold_seats":
            event_id = int(data.get("eventId") or 0)
            seat_numbers = sorted(set(int(s) for s in (data.get("seatNumbers") or [])))
            category = (data.get("category") or "").strip()
            if not event_id:
                return {"ok": False, "status": 400, "error": "eventId is required."}
            if len(seat_numbers) > 10:
                return {"ok": False, "status": 400, "error": "Maximum 10 seats can be held at once."}

            conn.execute("BEGIN IMMEDIATE")
            try:
                _cleanup_expired_holds(conn)
                conn.execute("DELETE FROM Seat_Holds WHERE event_id = ? AND user_id = ?", (event_id, user["id"]))
                if seat_numbers:
                    ph = ",".join("?" for _ in seat_numbers)
                    rows = conn.execute(
                        f"SELECT seat_number, category, status FROM Event_Seats WHERE event_id = ? AND seat_number IN ({ph})",
                        [event_id, *seat_numbers],
                    ).fetchall()
                    if len(rows) != len(seat_numbers):
                        conn.execute("ROLLBACK")
                        return {"ok": False, "status": 400, "error": "One or more seats do not exist."}
                    if category and any(r["category"] != category for r in rows):
                        conn.execute("ROLLBACK")
                        return {"ok": False, "status": 400, "error": f"All selected seats must match {category} category."}
                    booked_nums = [str(r["seat_number"]) for r in rows if r["status"] != "available"]
                    if booked_nums:
                        conn.execute("ROLLBACK")
                        return {"ok": False, "status": 409, "error": f"Seat(s) {', '.join(booked_nums)} already booked."}
                    other_holds = conn.execute(
                        f"SELECT seat_number FROM Seat_Holds WHERE event_id = ? AND seat_number IN ({ph}) AND user_id != ?",
                        [event_id, *seat_numbers, user["id"]],
                    ).fetchall()
                    if other_holds:
                        conn.execute("ROLLBACK")
                        return {"ok": False, "status": 409, "error": f"Seat(s) {', '.join(str(x['seat_number']) for x in other_holds)} are held by another customer."}
                    exp_str = utc_future_minutes_str(HOLD_TTL_MINUTES)
                    for r in rows:
                        conn.execute(
                            "INSERT INTO Seat_Holds (event_id, seat_number, category, user_id, expires_at) VALUES (?, ?, ?, ?, ?)",
                            (event_id, r["seat_number"], r["category"], user["id"], exp_str),
                        )
                conn.execute("COMMIT")
            except Exception:
                conn.execute("ROLLBACK")
                raise
            return {"ok": True, "eventId": event_id, "seats": _get_event_seats_payload(conn, event_id, user)}

        if action == "release_holds":
            event_id = int(data.get("eventId") or 0)
            conn.execute("DELETE FROM Seat_Holds WHERE user_id = ?" + (" AND event_id = ?" if event_id else ""), (user["id"], event_id) if event_id else (user["id"],))
            return {"ok": True, "eventId": event_id, "seats": _get_event_seats_payload(conn, event_id, user) if event_id else []}

        if action == "get_booking_detail":
            booking_id = int(data.get("id") or 0)
            b = conn.execute(
                """
                SELECT b.*, e.title AS event_title, e.event_date, e.event_time, e.location, e.category AS event_category,
                       e.cancellation_policy, v.name AS venue_name, v.address AS venue_address,
                       u.first_name, u.last_name, u.email AS user_email,
                       p.payment_method, p.payment_status, p.transaction_ref, p.paid_at
                FROM Bookings b
                JOIN Events e ON e.id = b.event_id
                JOIN Venues v ON v.id = e.venue_id
                JOIN Users u ON u.id = b.user_id
                LEFT JOIN Payments p ON p.booking_id = b.id
                WHERE b.id = ?
                """,
                (booking_id,),
            ).fetchone()
            if not b:
                return {"ok": False, "status": 404, "error": "Booking not found."}
            allowed = b["user_id"] == user["id"] or user["role"] == "Admin"
            if user["role"] == "Organizer":
                ev_org = conn.execute("SELECT organizer_id FROM Events WHERE id = ?", (b["event_id"],)).fetchone()
                allowed = allowed or (ev_org and ev_org["organizer_id"] == user.get("organizer_id"))
            if not allowed:
                return {"ok": False, "status": 403, "error": "Access denied."}
            t_rows = []
            for r in conn.execute("SELECT * FROM Tickets WHERE booking_id = ? ORDER BY seat_number ASC", (booking_id,)).fetchall():
                td = {
                    "id": r["id"],
                    "ticket_code": r["ticket_code"],
                    "booking_id": r["booking_id"],
                    "event_id": r["event_id"],
                    "seat_number": r["seat_number"],
                    "category": r["category"],
                    "status": r["status"],
                    "displayStatus": compute_ticket_display_status(r["status"], b["event_date"], b["status"]),
                    "issued_at": r["issued_at"],
                    "checked_in_at": r["checked_in_at"] if "checked_in_at" in r.keys() else None,
                }
                if r["user_id"] == user["id"] and r["qr_token_enc"]:
                    td["qrPayload"] = format_qr_payload(decrypt_qr_token(r["qr_token_enc"], r["ticket_code"]), r["ticket_code"])
                t_rows.append(td)
            return {"ok": True, "booking": {**dict(b), "tickets": t_rows}}

        p3_res = handle_phase3_action(
            action,
            data,
            conn,
            user,
            {
                "CATEGORIES": CATEGORIES,
                "EVENT_CATEGORIES": EVENT_CATEGORIES,
                "hash_qr_token": hash_qr_token,
                "parse_qr_payload": parse_qr_payload,
                "compute_ticket_display_status": compute_ticket_display_status,
                "_get_events_with_inventory": _get_events_with_inventory,
                "build_state_for_user": build_state_for_user,
            },
        )
        if p3_res is not None:
            return p3_res

        return {"ok": False, "status": 400, "error": f"Unknown action: {action}"}
    finally:
        conn.close()


def main():
    init_database()
    sys.stdout.write(json.dumps({"ready": True, "db": DB_PATH}) + "\n")
    sys.stdout.flush()

    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
            res = handle_action(req.get("action"), req.get("data") or {})
        except Exception as exc:
            res = {"ok": False, "status": 500, "error": str(exc)}
        sys.stdout.write(json.dumps(res) + "\n")
        sys.stdout.flush()


if __name__ == "__main__":
    main()
