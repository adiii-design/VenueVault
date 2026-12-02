-- ============================================================
-- VenueVault Phase 3 Safe Migration Script
-- Preserves all Phase 1 & Phase 2 tables and records.
-- Note: db_bridge.py init_database() also applies these idempotently.
-- ============================================================

PRAGMA foreign_keys = ON;

-- 1. Events lifecycle & category seat limits
ALTER TABLE Events ADD COLUMN event_status TEXT NOT NULL DEFAULT 'active';
ALTER TABLE Events ADD COLUMN general_seats INTEGER NOT NULL DEFAULT 25;
ALTER TABLE Events ADD COLUMN vip_seats INTEGER NOT NULL DEFAULT 15;
ALTER TABLE Events ADD COLUMN premium_seats INTEGER NOT NULL DEFAULT 10;

-- 2. Tickets secure QR hash, encrypted owner payload, and check-in timestamp
ALTER TABLE Tickets ADD COLUMN qr_token_hash TEXT NOT NULL DEFAULT '';
ALTER TABLE Tickets ADD COLUMN qr_token_enc TEXT NOT NULL DEFAULT '';
ALTER TABLE Tickets ADD COLUMN checked_in_at TEXT DEFAULT NULL;

-- 3. Checkins verification method & notes
ALTER TABLE Checkins ADD COLUMN verification_method TEXT NOT NULL DEFAULT 'qr';
ALTER TABLE Checkins ADD COLUMN notes TEXT NOT NULL DEFAULT '';

-- 4. Event_Approvals audit table
CREATE TABLE IF NOT EXISTS Event_Approvals (
  id            INTEGER PRIMARY KEY AUTOINCREMENT,
  event_id      INTEGER NOT NULL REFERENCES Events(id) ON DELETE CASCADE,
  admin_user_id INTEGER NOT NULL REFERENCES Users(id) ON DELETE RESTRICT,
  decision      TEXT    NOT NULL CHECK (decision IN ('approved', 'rejected', 'suspended', 'reactivated')),
  reason        TEXT    NOT NULL DEFAULT '',
  created_at    TEXT    NOT NULL DEFAULT (datetime('now'))
);

-- 5. Performance indexes
CREATE INDEX IF NOT EXISTS idx_tickets_qr_hash ON Tickets (qr_token_hash);
CREATE INDEX IF NOT EXISTS idx_tickets_ev_stat ON Tickets (event_id, status);
CREATE INDEX IF NOT EXISTS idx_bookings_event_status ON Bookings (event_id, status, created_at);
CREATE INDEX IF NOT EXISTS idx_events_org_status ON Events (organizer_id, approval_status, event_status);
CREATE INDEX IF NOT EXISTS idx_checkins_event_time ON Checkins (event_id, checkin_time DESC);
CREATE INDEX IF NOT EXISTS idx_event_approvals_event ON Event_Approvals (event_id, id DESC);
