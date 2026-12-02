-- ============================================================
-- VenueVault — Normalized SQLite Relational Schema (Phase 1+)
-- 14 Domain Tables + Sessions + Transactional Constraints
-- ============================================================

PRAGMA foreign_keys = ON;
PRAGMA journal_mode = WAL;

-- 1. Users (RBAC: Customer | Organizer | Admin)
CREATE TABLE IF NOT EXISTS Users (
  id            INTEGER PRIMARY KEY AUTOINCREMENT,
  first_name    TEXT    NOT NULL,
  last_name     TEXT    NOT NULL DEFAULT '',
  email         TEXT    NOT NULL UNIQUE COLLATE NOCASE,
  password_hash TEXT    NOT NULL,
  role          TEXT    NOT NULL DEFAULT 'Customer' CHECK (role IN ('Customer', 'Organizer', 'Admin')),
  phone         TEXT    NOT NULL DEFAULT '',
  city          TEXT    NOT NULL DEFAULT '',
  bio           TEXT    NOT NULL DEFAULT '',
  avatar_theme  TEXT    NOT NULL DEFAULT '',
  light_mode    INTEGER NOT NULL DEFAULT 0 CHECK (light_mode IN (0, 1)),
  is_verified   INTEGER NOT NULL DEFAULT 0 CHECK (is_verified IN (0, 1)),
  is_active     INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
  created_at    TEXT    NOT NULL DEFAULT (datetime('now')),
  updated_at    TEXT    NOT NULL DEFAULT (datetime('now'))
);

-- 2. Organizers
CREATE TABLE IF NOT EXISTS Organizers (
  id                INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id           INTEGER NOT NULL UNIQUE REFERENCES Users(id) ON DELETE CASCADE,
  organization_name TEXT    NOT NULL,
  contact_email     TEXT    NOT NULL DEFAULT '',
  bio               TEXT    NOT NULL DEFAULT '',
  verified_status   TEXT    NOT NULL DEFAULT 'verified' CHECK (verified_status IN ('pending', 'verified', 'suspended')),
  created_at        TEXT    NOT NULL DEFAULT (datetime('now'))
);

-- 3. Venues
CREATE TABLE IF NOT EXISTS Venues (
  id          INTEGER PRIMARY KEY AUTOINCREMENT,
  name        TEXT    NOT NULL UNIQUE,
  city        TEXT    NOT NULL,
  address     TEXT    NOT NULL DEFAULT '',
  capacity    INTEGER NOT NULL DEFAULT 50 CHECK (capacity > 0),
  layout_rows INTEGER NOT NULL DEFAULT 5  CHECK (layout_rows > 0),
  layout_cols INTEGER NOT NULL DEFAULT 10 CHECK (layout_cols > 0),
  created_at  TEXT    NOT NULL DEFAULT (datetime('now'))
);

-- 4. Events
CREATE TABLE IF NOT EXISTS Events (
  id                 INTEGER PRIMARY KEY AUTOINCREMENT,
  organizer_id       INTEGER NOT NULL REFERENCES Organizers(id) ON DELETE RESTRICT,
  venue_id           INTEGER NOT NULL REFERENCES Venues(id) ON DELETE RESTRICT,
  title              TEXT    NOT NULL UNIQUE,
  category           TEXT    NOT NULL,
  event_date         TEXT    NOT NULL,
  event_time         TEXT    NOT NULL,
  location           TEXT    NOT NULL,
  description        TEXT    NOT NULL DEFAULT '',
  poster_url         TEXT    NOT NULL DEFAULT '',
  general_price      INTEGER NOT NULL DEFAULT 500  CHECK (general_price >= 0),
  vip_price          INTEGER NOT NULL DEFAULT 1500 CHECK (vip_price >= 0),
  premium_price      INTEGER NOT NULL DEFAULT 2500 CHECK (premium_price >= 0),
  total_capacity     INTEGER NOT NULL DEFAULT 50   CHECK (total_capacity > 0),
  priority_rule_mode TEXT    NOT NULL DEFAULT 'organizer_tiers'
                     CHECK (priority_rule_mode IN ('organizer_tiers', 'strict_fifo', 'loyalty_first')),
  featured           INTEGER NOT NULL DEFAULT 0 CHECK (featured IN (0, 1)),
  approval_status    TEXT    NOT NULL DEFAULT 'approved' CHECK (approval_status IN ('pending', 'approved', 'rejected')),
  event_status       TEXT    NOT NULL DEFAULT 'active' CHECK (event_status IN ('active', 'cancelled', 'suspended')),
  general_seats      INTEGER NOT NULL DEFAULT 25 CHECK (general_seats >= 0),
  vip_seats          INTEGER NOT NULL DEFAULT 15 CHECK (vip_seats >= 0),
  premium_seats      INTEGER NOT NULL DEFAULT 10 CHECK (premium_seats >= 0),
  rules_text         TEXT    NOT NULL DEFAULT 'Valid government ID and QR pass required at venue entry. Gates open 45 minutes before start time.',
  cancellation_policy TEXT   NOT NULL DEFAULT 'Free seat cancellation & simulated refund up to 24 hours before event start. Checked-in tickets cannot be cancelled.',
  booking_instructions TEXT  NOT NULL DEFAULT 'Select a single seat category (General, VIP, or Premium), pick up to 10 seats on the map or use Smart Seat Recommendation, then confirm checkout.',
  created_at         TEXT    NOT NULL DEFAULT (datetime('now'))
);

-- 5. Seats (Venue physical templates)
CREATE TABLE IF NOT EXISTS Seats (
  id               INTEGER PRIMARY KEY AUTOINCREMENT,
  venue_id         INTEGER NOT NULL REFERENCES Venues(id) ON DELETE CASCADE,
  seat_number      INTEGER NOT NULL CHECK (seat_number >= 1),
  seat_label       TEXT    NOT NULL,
  row_label        TEXT    NOT NULL,
  col_number       INTEGER NOT NULL CHECK (col_number >= 1),
  default_category TEXT    NOT NULL CHECK (default_category IN ('General', 'VIP', 'Premium')),
  UNIQUE (venue_id, seat_number)
);

-- 7. Bookings (defined before Event_Seats FK reference)
CREATE TABLE IF NOT EXISTS Bookings (
  id              INTEGER PRIMARY KEY AUTOINCREMENT,
  booking_code    TEXT    NOT NULL UNIQUE,
  user_id         INTEGER NOT NULL REFERENCES Users(id) ON DELETE CASCADE,
  event_id        INTEGER NOT NULL REFERENCES Events(id) ON DELETE CASCADE,
  category        TEXT    NOT NULL CHECK (category IN ('General', 'VIP', 'Premium')),
  qty             INTEGER NOT NULL CHECK (qty >= 1),
  subtotal_amount INTEGER NOT NULL DEFAULT 0 CHECK (subtotal_amount >= 0),
  fee_amount      INTEGER NOT NULL DEFAULT 0 CHECK (fee_amount >= 0),
  tax_amount      INTEGER NOT NULL DEFAULT 0 CHECK (tax_amount >= 0),
  total_amount    INTEGER NOT NULL CHECK (total_amount >= 0),
  status          TEXT    NOT NULL DEFAULT 'Confirmed' CHECK (status IN ('Confirmed', 'Cancelled')),
  source          TEXT    NOT NULL DEFAULT 'direct' CHECK (source IN ('direct', 'waitlist')),
  idempotency_key TEXT    DEFAULT NULL,
  created_at      TEXT    NOT NULL DEFAULT (datetime('now')),
  cancelled_at    TEXT    DEFAULT NULL
);

CREATE UNIQUE INDEX IF NOT EXISTS uq_bookings_idempotency
  ON Bookings (user_id, idempotency_key) WHERE idempotency_key IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_bookings_event_status
  ON Bookings (event_id, status, created_at);
CREATE INDEX IF NOT EXISTS idx_events_org_status
  ON Events (organizer_id, approval_status, event_status);

-- 6. Event_Seats (Independent per-event seat inventory & category ownership)
CREATE TABLE IF NOT EXISTS Event_Seats (
  id          INTEGER PRIMARY KEY AUTOINCREMENT,
  event_id    INTEGER NOT NULL REFERENCES Events(id) ON DELETE CASCADE,
  seat_id     INTEGER NOT NULL REFERENCES Seats(id) ON DELETE CASCADE,
  seat_number INTEGER NOT NULL CHECK (seat_number >= 1),
  category    TEXT    NOT NULL CHECK (category IN ('General', 'VIP', 'Premium')),
  price       INTEGER NOT NULL CHECK (price >= 0),
  status      TEXT    NOT NULL DEFAULT 'available' CHECK (status IN ('available', 'booked', 'held')),
  booking_id  INTEGER DEFAULT NULL REFERENCES Bookings(id) ON DELETE SET NULL,
  UNIQUE (event_id, seat_id),
  UNIQUE (event_id, seat_number)
);

CREATE INDEX IF NOT EXISTS idx_event_seats_avail ON Event_Seats (event_id, category, status, seat_number);

-- 8. Tickets (Individual seat pass + QR verification metadata)
CREATE TABLE IF NOT EXISTS Tickets (
  id            INTEGER PRIMARY KEY AUTOINCREMENT,
  ticket_code   TEXT    NOT NULL UNIQUE,
  booking_id    INTEGER NOT NULL REFERENCES Bookings(id) ON DELETE CASCADE,
  user_id       INTEGER NOT NULL REFERENCES Users(id) ON DELETE CASCADE,
  event_id      INTEGER NOT NULL REFERENCES Events(id) ON DELETE CASCADE,
  event_seat_id INTEGER NOT NULL REFERENCES Event_Seats(id) ON DELETE CASCADE,
  seat_number   INTEGER NOT NULL,
  category      TEXT    NOT NULL CHECK (category IN ('General', 'VIP', 'Premium')),
  qr_token      TEXT    NOT NULL UNIQUE,
  qr_token_hash TEXT    NOT NULL DEFAULT '',
  qr_token_enc  TEXT    NOT NULL DEFAULT '',
  qr_signature  TEXT    NOT NULL,
  status        TEXT    NOT NULL DEFAULT 'Active' CHECK (status IN ('Active', 'Valid', 'Checked-In', 'Used', 'Cancelled', 'Expired')),
  issued_at     TEXT    NOT NULL DEFAULT (datetime('now')),
  checked_in_at TEXT    DEFAULT NULL
);

CREATE UNIQUE INDEX IF NOT EXISTS uq_active_ticket_seat
  ON Tickets (event_seat_id) WHERE status != 'Cancelled';
CREATE INDEX IF NOT EXISTS idx_tickets_booking ON Tickets (booking_id);
CREATE INDEX IF NOT EXISTS idx_tickets_user    ON Tickets (user_id, event_id);
CREATE INDEX IF NOT EXISTS idx_tickets_qr_hash ON Tickets (qr_token_hash);
CREATE INDEX IF NOT EXISTS idx_tickets_ev_stat ON Tickets (event_id, status);

-- 9. Waitlist (Partitioned by event_id + seat_category, rule-computed priority + FIFO)
CREATE TABLE IF NOT EXISTS Waitlist (
  id                  INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id             INTEGER NOT NULL REFERENCES Users(id) ON DELETE CASCADE,
  event_id            INTEGER NOT NULL REFERENCES Events(id) ON DELETE CASCADE,
  seat_category       TEXT    NOT NULL CHECK (seat_category IN ('General', 'VIP', 'Premium')),
  qty                 INTEGER NOT NULL DEFAULT 1 CHECK (qty >= 1 AND qty <= 10),
  priority            INTEGER NOT NULL DEFAULT 0 CHECK (priority IN (0, 1, 2)),
  priority_reason     TEXT    NOT NULL DEFAULT 'Standard FIFO',
  status              TEXT    NOT NULL DEFAULT 'waiting' CHECK (status IN ('waiting', 'promoted', 'cancelled')),
  joined_at           TEXT    NOT NULL DEFAULT (datetime('now')),
  promoted_at         TEXT    DEFAULT NULL,
  promoted_booking_id INTEGER DEFAULT NULL REFERENCES Bookings(id) ON DELETE SET NULL
);

CREATE UNIQUE INDEX IF NOT EXISTS uq_active_waitlist
  ON Waitlist (user_id, event_id, seat_category) WHERE status = 'waiting';
CREATE INDEX IF NOT EXISTS idx_waitlist_queue
  ON Waitlist (event_id, seat_category, status, priority DESC, id ASC);

-- 10. Payments
CREATE TABLE IF NOT EXISTS Payments (
  id              INTEGER PRIMARY KEY AUTOINCREMENT,
  booking_id      INTEGER NOT NULL REFERENCES Bookings(id) ON DELETE CASCADE,
  user_id         INTEGER NOT NULL REFERENCES Users(id) ON DELETE CASCADE,
  amount          INTEGER NOT NULL CHECK (amount >= 0),
  currency        TEXT    NOT NULL DEFAULT 'INR',
  payment_method  TEXT    NOT NULL DEFAULT 'VenueVault Pay',
  payment_status  TEXT    NOT NULL DEFAULT 'paid' CHECK (payment_status IN ('paid', 'refunded', 'pending', 'failed')),
  transaction_ref TEXT    NOT NULL UNIQUE,
  paid_at         TEXT    NOT NULL DEFAULT (datetime('now'))
);

-- 11. Checkins (Single-entry uniqueness enforced on ticket_id)
CREATE TABLE IF NOT EXISTS Checkins (
  id                  INTEGER PRIMARY KEY AUTOINCREMENT,
  ticket_id           INTEGER NOT NULL UNIQUE REFERENCES Tickets(id) ON DELETE CASCADE,
  event_id            INTEGER NOT NULL REFERENCES Events(id) ON DELETE CASCADE,
  checked_in_by       INTEGER NOT NULL REFERENCES Users(id) ON DELETE RESTRICT,
  checkin_time        TEXT    NOT NULL DEFAULT (datetime('now')),
  gate_label          TEXT    NOT NULL DEFAULT 'Main Gate',
  verification_method TEXT    NOT NULL DEFAULT 'qr' CHECK (verification_method IN ('qr', 'manual')),
  notes               TEXT    NOT NULL DEFAULT '',
  status              TEXT    NOT NULL DEFAULT 'checked_in' CHECK (status IN ('checked_in'))
);

CREATE INDEX IF NOT EXISTS idx_checkins_event_time ON Checkins (event_id, checkin_time DESC);

-- 11b. Event_Approvals (Admin moderation & approval audit log)
CREATE TABLE IF NOT EXISTS Event_Approvals (
  id            INTEGER PRIMARY KEY AUTOINCREMENT,
  event_id      INTEGER NOT NULL REFERENCES Events(id) ON DELETE CASCADE,
  admin_user_id INTEGER NOT NULL REFERENCES Users(id) ON DELETE RESTRICT,
  decision      TEXT    NOT NULL CHECK (decision IN ('approved', 'rejected', 'suspended', 'reactivated')),
  reason        TEXT    NOT NULL DEFAULT '',
  created_at    TEXT    NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_event_approvals_event ON Event_Approvals (event_id, id DESC);

-- 12. Wishlists
CREATE TABLE IF NOT EXISTS Wishlists (
  id         INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id    INTEGER NOT NULL REFERENCES Users(id) ON DELETE CASCADE,
  event_id   INTEGER NOT NULL REFERENCES Events(id) ON DELETE CASCADE,
  created_at TEXT    NOT NULL DEFAULT (datetime('now')),
  UNIQUE (user_id, event_id)
);

-- 13. Notifications
CREATE TABLE IF NOT EXISTS Notifications (
  id         INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id    INTEGER NOT NULL REFERENCES Users(id) ON DELETE CASCADE,
  event_id   INTEGER DEFAULT NULL REFERENCES Events(id) ON DELETE SET NULL,
  title      TEXT    NOT NULL,
  message    TEXT    NOT NULL,
  type       TEXT    NOT NULL DEFAULT 'info',
  unread     INTEGER NOT NULL DEFAULT 1 CHECK (unread IN (0, 1)),
  created_at TEXT    NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_notifications_user ON Notifications (user_id, unread, id DESC);

-- 14. Activity_Logs
CREATE TABLE IF NOT EXISTS Activity_Logs (
  id         INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id    INTEGER DEFAULT NULL REFERENCES Users(id) ON DELETE SET NULL,
  event_id   INTEGER DEFAULT NULL REFERENCES Events(id) ON DELETE SET NULL,
  action     TEXT    NOT NULL,
  actor_name TEXT    NOT NULL,
  role       TEXT    NOT NULL DEFAULT 'Customer',
  details    TEXT    NOT NULL DEFAULT '',
  created_at TEXT    NOT NULL DEFAULT (datetime('now'))
);

-- Persistent HTTP-only Cookie Sessions
CREATE TABLE IF NOT EXISTS Sessions (
  id         INTEGER PRIMARY KEY AUTOINCREMENT,
  token_hash TEXT    NOT NULL UNIQUE,
  user_id    INTEGER NOT NULL REFERENCES Users(id) ON DELETE CASCADE,
  expires_at TEXT    NOT NULL,
  created_at TEXT    NOT NULL DEFAULT (datetime('now')),
  user_agent TEXT    NOT NULL DEFAULT ''
);

CREATE INDEX IF NOT EXISTS idx_sessions_user ON Sessions (user_id);

-- Temporary auto-expiring seat holds (prevents simultaneous selection collisions without permanent locks)
CREATE TABLE IF NOT EXISTS Seat_Holds (
  id          INTEGER PRIMARY KEY AUTOINCREMENT,
  event_id    INTEGER NOT NULL REFERENCES Events(id) ON DELETE CASCADE,
  seat_number INTEGER NOT NULL CHECK (seat_number >= 1),
  category    TEXT    NOT NULL CHECK (category IN ('General', 'VIP', 'Premium')),
  user_id     INTEGER NOT NULL REFERENCES Users(id) ON DELETE CASCADE,
  expires_at  TEXT    NOT NULL,
  UNIQUE (event_id, seat_number)
);

CREATE INDEX IF NOT EXISTS idx_seat_holds_exp ON Seat_Holds (expires_at);
