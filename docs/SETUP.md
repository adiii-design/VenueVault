# VenueVault — Local Setup & Database Guide (Windows)

## 1. Prerequisites
- **Node.js** `v18+` (`node --version`)
- **Python** `3.10+` (`python --version`)
- **Git** (`git --version`)
- *(Optional)* **MinGW `gcc`** if you want to recompile `ticket_queue.c` to `ticket_queue.exe` (VenueVault falls back cleanly to Python `CircularSeatQueue` and `PriorityWaitQueue` if `ticket_queue.exe` is absent).

## 2. Environment Setup
No external `npm` or `pip` packages are required.
```powershell
git clone https://github.com/adiii-design/VenueVault.git
cd VenueVault
copy .env.example .env
```
Open `.env` and set:
- `VENUEVAULT_QR_SECRET` — a long random secret string (required when `NODE_ENV=production`)
- `VV_ADMIN_PASS` / `VV_ORG_PASS` — initial passwords for seeded Admin/Organizer accounts on a fresh database
- `GEMINI_API_KEY` *(optional)* — leave blank to run 100% offline with the grounded rule/NLP engine

## 3. Database Initialization & Migrations
VenueVault uses **SQLite** in WAL mode (`venuevault.db` by default, or `VENUEVAULT_DB_PATH`):
- On first startup, `db_bridge.py` runs `init_database()`, executes `database.sql`, applies idempotent Phase 3 column/index migrations (matching `migrations/phase3_migration.sql`), and seeds sample events.
- To reset to a clean demo database anytime:
```powershell
python scripts/reset_demo_db.py
```

## 4. Starting the Application
`server.js` serves both the REST/WebSocket backend and the static frontend SPA:
```powershell
node server.js
```
Open **`http://localhost:3000`** in your browser.

## 5. Common Troubleshooting
- **Port 3000 already in use**: Set `PORT=3001` in `.env` and open `http://localhost:3001`.
- **Opened `index.html` via `file://`**: Always open via `http://localhost:3000` so API calls and HTTP-only session cookies work.
- **Production startup error about `VENUEVAULT_QR_SECRET`**: Set `VENUEVAULT_QR_SECRET` in `.env` or environment variables when `NODE_ENV=production`.
