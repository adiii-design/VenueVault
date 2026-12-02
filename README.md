
# 🎟️ VenueVault

### *Discover Smarter. Book Seamlessly. Manage Intelligently.*

A full-stack **Smart Event Ticketing, Venue Management, AI-Assisted Discovery & DSA-Driven Seat Allocation Platform** built with Node.js, Python, SQLite, and a compiled C Queue Engine.

[![GitHub Repo](https://img.shields.io/badge/GitHub-adiii--design%2FVenueVault-181717?style=for-the-badge&logo=github)](https://github.com/adiii-design/VenueVault)
[![Node.js](https://img.shields.io/badge/Node.js-20%2B-339933?style=for-the-badge&logo=nodedotjs&logoColor=white)](https://nodejs.org/)
[![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?style=for-the-badge&logo=python&logoColor=white)](https://www.python.org/)
[![SQLite](https://img.shields.io/badge/SQLite-WAL%20Mode-003B57?style=for-the-badge&logo=sqlite&logoColor=white)](https://www.sqlite.org/)
[![C Engine](https://img.shields.io/badge/C-Queue%20Engine-A8B9CC?style=for-the-badge&logo=c&logoColor=black)](#9-system-architecture)
[![WebSockets](https://img.shields.io/badge/WebSockets-RFC%206455-00D4FF?style=for-the-badge)](#6-key-features)

---

## 📑 Table of Contents

1. [Project Banner](#-venuevault)
2. [Table of Contents](#-table-of-contents)
3. [About VenueVault](#-about-venuevault)
4. [Problem Statement](#-problem-statement)
5. [Our Solution](#-our-solution)
6. [Key Features](#-key-features)
7. [User Interface](#-user-interface)
8. [Technology Stack](#-technology-stack)
9. [System Architecture](#-system-architecture)
10. [Project Folder Structure](#-project-folder-structure)
11. [Installation and Setup](#-installation-and-setup)
12. [Environment Variables](#-environment-variables)
13. [How VenueVault Works](#-how-venuevault-works)
14. [API Documentation](#-api-documentation)
15. [Security](#-security)
16. [Future Improvements](#-future-improvements)
17. [Challenges and Learning](#-challenges-and-learning)
18. [Author](#-author)

---

## 🌟 About VenueVault

**VenueVault** is an end-to-end smart event ticketing and venue management platform designed to unify the entire live-event lifecycle for **Customers**, **Event Organizers**, and **Platform Administrators**.

- **Why it was developed:** Traditional event portals often treat seat booking, waiting lists, ticket verification, and organizer analytics as disconnected tools. VenueVault brings them together with transactional database integrity, real data structures and algorithms (DSA), grounded AI discovery, and real-time WebSocket synchronization.
- **Who can use it:**
  - **Customers:** Discover events, filter by category/city/budget, reserve seats on an interactive seat map, join priority waiting lists, and download/print digital QR passes.
  - **Organizers:** Create and manage events, configure category-wise seat limits and pricing, upload event posters, track bookings and attendance analytics, forecast demand, and scan attendee QR tickets at the gate.
  - **Administrators:** Monitor platform activity, manage user and organizer verification statuses, and moderate (approve, reject, suspend, or reactivate) events.
- **What makes it different:** Zero external npm/pip framework bloat, real C + Python DSA integration (`CircularSeatQueue`, `PriorityWaitQueue`, `ChainedHashMap`, `Merge Sort`, `Greedy` adjacent seating), atomic single-use QR verification, and a grounded AI assistant with 100% offline fallback.

---

## ❗ Problem Statement

Live event ticketing frequently suffers from five practical problems:
1. **Rigid Event Discovery:** Users struggle to search across natural criteria like budget, city, student suitability, or VIP tier availability.
2. **Double-Booking & Seat Collisions:** Concurrent users selecting the same seats without atomic database locking or temporary holds cause booking conflicts.
3. **Unfair Waiting Lists:** When a category sells out, cancellations are often handled manually or without per-event, per-tier priority + FIFO fairness.
4. **Ticket Forgery & Duplicate Entry:** Static PDFs or plain-text ticket IDs without cryptographic hashing or atomic check-in tracking can be reused at venue gates.
5. **Organizer Blind Spots:** Organizers lack unified real-time visibility into category sales, check-in attendance percentages, and historical booking velocity.

---

## 💡 Our Solution

VenueVault solves these issues in one integrated, role-based web application:
- **Atomic SQLite Transactions (`BEGIN IMMEDIATE`):** Guarantees that no seat can be allocated to two confirmed bookings and no QR ticket can be checked in twice.
- **Hybrid C + Python DSA Engine:** Uses a circular array queue (`CircularSeatQueue` / `ticket_queue.exe`) for seat pooling, a priority + FIFO queue (`PriorityWaitQueue`) for waiting-list promotion, and a greedy sliding-window algorithm for adjacent seat recommendations.
- **Cryptographic Digital QR Tickets:** Generates real ISO-18004 QR codes (`qr_util.js`) containing only a verification payload (`VVQR|<ticket_code>|<token>`), while storing SHA-256 token hashes (`qr_token_hash`) in SQLite.
- **Grounded AI Intelligence:** Provides natural-language smart search, personalized event recommendations, a grounded AI Event Assistant, and velocity-based demand forecasts—all backed by live SQLite records with zero fabricated data.
- **Real-Time WebSocket Sync (`/ws`):** Broadcasts seat, waitlist, event, and role-scoped check-in updates across connected clients.

---

## ✨ Key Features

### 1. Smart Event Discovery & Natural-Language AI Search
- **What it does:** Supports keyword search, category/location/date/price/availability filters, sorting (date, price, popularity, name via `Merge Sort`), and a natural-language **AI Smart Search** bar (e.g., `"Find technology events under ₹500"` or `"music events in Bengaluru"`).
- **How users interact:** Type natural queries or use filter dropdowns on the Explore Events section; parsed filter chips are displayed above the matching event cards.
- **Practical benefit:** Eliminates multi-step filter clicking and surfaces only active, approved, upcoming events.

### 2. Personalized AI Event Recommendations
- **What it does:** Ranks upcoming available events using confirmed booking history, wishlist affinity, related category clusters, profile city, and popularity—with a popularity/featured fallback for new visitors.
- **How users interact:** View **Recommended For You** cards on the homepage and inside **Workspace → AI Hub & Assistant**, each showing a clear explanation badge (e.g., *"Matches your interest in Technology"*).
- **Practical benefit:** Excludes cancelled, suspended, expired, and sold-out events automatically.

### 3. Interactive Seat Map & Greedy Seat Allocation
- **What it does:** Renders per-event, per-category (`General`, `VIP`, `Premium`) physical seat grids with 5-minute temporary seat holds (`Seat_Holds`) and a **Smart Seat Recommendation** engine.
- **How users interact:** Pick seats directly on the map or enter a quantity + optional budget to let the greedy sliding-window algorithm highlight contiguous adjacent seats.
- **Practical benefit:** Prevents seat selection collisions and helps groups sit together.

### 4. Priority Waiting List & Auto-Promotion
- **What it does:** Maintains separate queues per `(event_id, seat_category)` ordered by server-verified priority rules (`organizer_tiers`, `strict_fifo`, `loyalty_first`) with strict FIFO tie-breaking.
- **How users interact:** Join a category waitlist when seats are full; when another user cancels a booking, seats are released and eligible waitlist entries are automatically promoted and notified.
- **Practical benefit:** Ensures fair, automated seat redistribution without manual organizer intervention.

### 5. Digital QR Tickets & Atomic Gate Verification
- **What it does:** Issues one unique ticket per booked seat with an unpredictable token stored as a SHA-256 hash (`qr_token_hash`). Includes a built-in ISO-18004 QR generator (`qr_util.js`) with PNG download and print support.
- **How users interact:** Customers open **My Tickets → View Pass** to download or print their QR pass. Organizers open **Organizer Studio → QR Check-In** to verify tickets via live webcam (`BarcodeDetector`), uploaded QR image, or manual Ticket-ID backup.
- **Practical benefit:** Atomic conditional updates (`WHERE status IN ('Active', 'Valid')`) and a `UNIQUE(ticket_id)` constraint in `Checkins` block simultaneous duplicate scans.

### 6. Organizer Studio & AI Demand Insights
- **What it does:** Gives organizers a dedicated hub with real SQLite KPIs, event creation/editing/cancellation/deletion, image poster uploads, searchable booking tables, event-level attendance analytics, and AI demand forecasting + actionable insights.
- **How users interact:** Access **Organizer Studio** in the workspace sidebar (available to `Organizer` and `Admin` roles).
- **Practical benefit:** Provides real-time operational control and clearly labeled statistical demand estimates.

### 7. Admin Control Dashboard
- **What it does:** Provides platform-wide KPIs, user/organizer search and activation/suspension controls, event approval/rejection/suspension moderation (`Event_Approvals`), and category/monthly/organizer reports.
- **How users interact:** Access **Admin Control** in the workspace sidebar (`Admin` role only).
- **Practical benefit:** Centralizes platform governance and audit logging.

### 8. Grounded VenueVault AI Event Assistant
- **What it does:** A floating chat drawer (`✨ AI Assistant`) that answers questions about upcoming events, budgets, VIP seat counts, ticket downloads, cancellation policies, and the signed-in user's own bookings.
- **How users interact:** Click the floating **✨ AI Assistant** button or suggested prompt chips from anywhere in the app.
- **Practical benefit:** Uses live SQLite data, blocks unauthorized cross-user queries, requires UI confirmation before booking, and falls back to the offline rule/NLP engine if `GEMINI_API_KEY` is not set.

---

## User Interface

- **Home & Discovery Portal** (`screenshots/home-discovery.png`) — Hero section, AI Smart Search bar, category pills, trending/featured/recommended event cards.
- **Sign In / Create Account Modal** (`screenshots/auth-modal.png`) — Role-aware registration (`Customer` / `Organizer`) and login modal.
- **Book Ticket & Interactive Seat Map** (`screenshots/seat-map-booking.png`) — Category selection, live seat availability grid, and Greedy Seat Recommendation.
- **Digital QR Ticket Pass** (`screenshots/qr-ticket-pass.png`) — Multi-seat tab switcher, scannable ISO-18004 QR code, PNG download, and print view.
- **Organizer Studio & QR Scanner** (`screenshots/organizer-scanner.png`) — Organizer KPIs, event management table, camera/manual QR check-in scanner, and AI demand insights.
- **Admin Control Dashboard** (`screenshots/admin-dashboard.png`) — Platform overview, user/organizer management, event moderation, and live reports.
- **Floating AI Event Assistant** (`screenshots/ai-assistant.png`) — Grounded conversational drawer with suggested prompts.

---

## 🛠️ Technology Stack

| Layer | Technologies Actually Used |
|---|---|
| **Frontend** | HTML5, CSS3 (custom responsive variables, grid/flexbox, dark & light themes), Vanilla ES6+ JavaScript (`app.js`, `qr_util.js`, `phase3_ui.js`, `phase4_ai.js`) |
| **Backend** | Node.js built-ins (`http`, `crypto`, `fs`, `path`, `child_process`) + built-in RFC 6455 WebSocket Hub (`/ws`) |
| **Business Logic & AI/DSA** | Python 3 (`sqlite3`, `hashlib`, `hmac`, `secrets`, `heapq`, `subprocess`) across `db_bridge.py`, `phase3_handlers.py`, `ai_engine.py`, `dsa_engine.py` |
| **Native Queue Engine** | C (`ticket_queue.c` compiled with `gcc` / MinGW to `ticket_queue.exe`) |
| **Database** | SQLite in WAL mode (`venuevault.db`, normalized schema in `database.sql`) |
| **APIs & Integrations** | REST JSON API (`/api/*`), WebSockets (`/ws`), Browser `BarcodeDetector` & `Canvas` APIs, optional server-side Google Gemini REST API (`GEMINI_API_KEY`) |
| **Libraries & Frameworks** | **Zero external npm or pip dependencies** (100% standard library + self-contained ISO-18004 QR generator in `qr_util.js`) |
| **Development & Testing Tools** | Python `unittest`/integration scripts (`test_security.py`, `test_phase3.py`, `test_phase4.py`, `test_phase5.py`, `test_phase6_e2e.py`), `node --check`, `gcc` |

---

## 🏗️ System Architecture

```mermaid
flowchart TD
    UI["Frontend SPA<br/>(index.html, app.js, qr_util.js, phase3_ui.js, phase4_ai.js)"]
    API["Node.js HTTP Server (server.js)<br/>.env Loader · Rate Limiter · CSRF · Security Headers"]
    WS["Authenticated WebSocket Hub (/ws)<br/>Cookie Auth · Role-Scoped Broadcasts"]
    GEMINI["Optional Google Gemini API<br/>(Only if GEMINI_API_KEY is set; Anonymized Context)"]
    BRIDGE["Python SQLite Bridge (db_bridge.py)<br/>Auth · Booking · Waitlist · QR Crypto"]
    P3["Phase 3 Handlers (phase3_handlers.py)<br/>QR Verify · Organizer · Admin"]
    AI["Phase 4 AI Engine (ai_engine.py)<br/>NLP Search · Recommendations · Chat · Demand"]
    DSA["Phase 5 DSA Engine (dsa_engine.py)<br/>CircularQueue · PriorityQueue · HashMap · MergeSort"]
    CENG["Compiled C Engine (ticket_queue.exe)<br/>Controlled --eval Mode"]
    DB[("SQLite Database (venuevault.db)<br/>WAL Mode · Foreign Keys · Indexes")]

    UI -->|REST JSON + HttpOnly & CSRF Cookies| API
    UI <-->|Real-Time Sync| WS
    API --> WS
    API -.->|Fallback to ai_engine.py on failure/unset| GEMINI
    API -->|stdin/stdout JSON| BRIDGE
    BRIDGE --> P3
    BRIDGE --> AI
    BRIDGE --> DSA
    DSA -->|subprocess --eval| CENG
    BRIDGE --> DB
    P3 --> DB
    AI --> DB
```

- **Authentication & Sessions:** `server.js` sets an `HttpOnly; SameSite=Lax` `vv_session` cookie (SHA-256 hashed in SQLite `Sessions`) and a `vv_csrf` double-submit cookie.
- **Database Persistence:** All state is persisted in `venuevault.db` using `BEGIN IMMEDIATE` transactions to prevent race conditions.

---

## 📁 Project Folder Structure

```text
VenueVault/
├── docs/
│   └── ARCHITECTURE.md         # System, ER, Booking, QR, Waitlist, AI & DSA diagrams
├── migrations/
│   └── phase3_migration.sql    # Idempotent Phase 3 SQLite schema migration
├── scripts/
│   └── reset_demo_db.py        # Safe demo database reset & backup utility
├── .env.example                # Environment variable template
├── .gitignore                  # Excludes .env, *.db, *.bak, uploads/, __pycache__/
├── ai_engine.py                # Recommendations, NLP search, AI assistant & demand forecasting
├── API_DOCUMENTATION.md        # Complete REST API reference
├── app.js                      # Core SPA logic, auth, seat map, booking & WebSocket client
├── database.sql                # Normalized SQLite relational schema
├── db_bridge.py                # Persistent Python SQLite bridge & core transactions
├── DEMO_GUIDE.md               # Hackathon demo flow & reset guide
├── dsa_engine.py               # Circular Queue, Priority Queue, Hash Map, Sort/Search & C bridge
├── dsa_lab.js                  # Standalone DSA visualizer script (currently unlinked from UI)
├── FUTURE_SCOPE.md             # Planned post-hackathon enhancements
├── HACKATHON_PITCH.md          # Hackathon presentation outline
├── index.html                  # Complete multi-role SPA markup
├── phase3_handlers.py          # QR verification, Organizer & Admin backend handlers
├── phase3_ui.js                # Organizer Dashboard, QR Scanner & Admin Dashboard UI
├── phase4_ai.js                # AI Hub, Smart Search, Floating Assistant & Insights UI
├── PROJECT_OVERVIEW.md         # High-level product summary
├── qa_http.py                  # Live HTTP + cookie QA test script
├── qr_util.js                  # Self-contained ISO-18004 QR SVG/Canvas generator
├── README.md                   # Project documentation (this file)
├── SECURITY.md                 # Security architecture & threat controls
├── server.js                   # Node.js HTTP & WebSocket server
├── start_venuevault.bat        # Windows one-click server launcher
├── style.css                   # Responsive dark/light styling
├── test_phase3.py              # Phase 1-3 QR, Organizer, Admin & RBAC tests (34 tests)
├── test_phase4.py              # Phase 4 AI & privacy tests (26 tests)
├── test_phase5.py              # Phase 5 DSA, C & concurrency tests (20 tests)
├── test_phase6_e2e.py          # End-to-end & 1-seat race condition tests (13 tests)
├── test_security.py            # Stage 2.1 security & CSRF/SQLi/upload tests (25 tests)
├── ticket_queue.c              # C circular queue & priority waitlist engine source
└── ticket_queue.exe            # Compiled C engine for Windows
```

---

## 💻 Installation and Setup (Windows)

**Prerequisites:** [Node.js (v18+)](https://nodejs.org/) and [Python (3.10+)](https://www.python.org/) installed and added to `PATH`. *(Optional: MinGW `gcc` if you want to recompile `ticket_queue.c`.)*

### Step 1: Clone the repository
```powershell
git clone https://github.com/adiii-design/VenueVault.git
```

### Step 2: Open the project folder
```powershell
cd VenueVault
```

### Step 3: Install required dependencies
VenueVault uses **zero external npm or pip packages**—only Node.js and Python standard libraries are required. *(Optional: recompile the C queue engine if needed:)*
```powershell
gcc -O2 -Wall ticket_queue.c -o ticket_queue.exe
```

### Step 4: Configure environment variables
```powershell
copy .env.example .env
```
Edit `.env` to set a strong `VENUEVAULT_QR_SECRET` (and optionally `GEMINI_API_KEY`).

### Step 5: Configure the database (automatic on startup)
`db_bridge.py` automatically applies `database.sql`, runs safe migrations, and seeds initial events if `venuevault.db` does not exist. To reset to a clean demo database anytime:
```powershell
python scripts/reset_demo_db.py
```

### Step 6 & 7: Start the backend and frontend server
`server.js` serves both the REST/WebSocket backend and the static frontend SPA from a single process:
```powershell
node server.js
```
*(Or double-click `start_venuevault.bat` on Windows.)*

### Step 8: Open the application in the browser
Open **`http://localhost:3000`** in Chrome, Edge, or any modern browser.

---

## 🔐 Environment Variables

Configured via `.env` (see `.env.example` — **never commit `.env` to Git**):

| Variable | Purpose | Example Placeholder Value |
|---|---|---|
| `PORT` | HTTP & WebSocket server port | `3000` |
| `HOST` | Network interface to bind | `0.0.0.0` |
| `NODE_ENV` | Runtime mode (`development` or `production`) | `development` |
| `PYTHON_BIN` | Python executable name or path | `python` |
| `ALLOWED_ORIGIN` | Comma-separated extra CORS origins for deployed frontends | `https://venuevault.example.com` |
| `VENUEVAULT_DB_PATH` | Custom SQLite database file path (defaults to `./venuevault.db`) | `./venuevault.db` |
| `VENUEVAULT_QR_SECRET` | Server secret for QR HMAC & encrypted owner payloads | `replace-with-long-random-secret` |
| `GEMINI_API_KEY` | Optional Google Gemini API key for AI Assistant phrasing | `your-gemini-api-key-optional` |
| `VV_ADMIN_PASS` | Optional initial Admin password used only when seeding a fresh DB | `set-strong-admin-password` |
| `VV_ORG_PASS` | Optional initial Organizer password used only when seeding a fresh DB | `set-strong-organizer-password` |
| `VV_MIGRATED_PASS` | Optional fallback password for legacy migrated accounts | `set-strong-fallback-password` |

---

## ⚙️ How VenueVault Works

1. **Public Discovery:** A visitor opens `http://localhost:3000`. The navbar displays **Sign In** and **Create Account** (checking `GET /api/auth/me` against the backend session). Visitors can browse events, run filters, or use **AI Smart Search** and the **AI Assistant**.
2. **Authentication:** The visitor signs in or registers (`Customer` or `Organizer`). The backend verifies credentials via `scrypt`, rotates the session token, sets `vv_session` (`HttpOnly`) + `vv_csrf` cookies, and updates the navbar to **Workspace →**.
3. **Seat Selection & Booking (Customer):** Inside **Workspace → Book Ticket**, the customer selects an event and category (`General`, `VIP`, `Premium`), chooses seats on the interactive map (or uses **Smart Seat Recommendation**), and confirms checkout.
4. **QR Ticket Issuance:** The backend commits the booking in a `BEGIN IMMEDIATE` SQLite transaction, records simulated payment status, and generates one unique ticket per seat with a SHA-256 hashed QR token. The customer can view, download (`.png`), or print the pass.
5. **Waitlist Auto-Promotion:** If a tier is full, customers join the `(event_id, seat_category)` waitlist. On booking cancellation, seats are released and `PriorityWaitQueue` automatically promotes eligible waiters.
6. **Gate Verification (Organizer):** Organizers open **Organizer Studio → QR Check-In**, scan the attendee's QR code (or enter Ticket ID manually), and `POST /api/tickets/verify` atomically marks the ticket `Checked-In` while blocking duplicate scans.
7. **Platform Oversight (Admin):** Admins open **Admin Control** to manage users, verify/suspend organizers, approve/suspend events, and inspect platform-wide reports.

---

## 📡 API Documentation

Key endpoints include:

| Method | Endpoint | Auth / Role | Purpose & Key Parameters | Expected Response |
|---|---|---|---|---|
| `GET` | `/api/health` | Public | Server & SQLite status | `{ ok, database, eventsCount, totalAvailableSeats }` |
| `GET` | `/api/public/events` | Public | Search/filter active approved events (`q`, `category`, `location`, `sort`) | `{ ok, events, recommendedEvents, seats }` |
| `POST` | `/api/auth/register` | Public | Register `Customer` or `Organizer` (`firstName`, `email`, `password`, `role`) | `201` + session/CSRF cookies + `state` |
| `POST` | `/api/auth/login` | Public | Sign in (`email`, `password`) | `200` + rotated session/CSRF cookies + `state` |
| `POST` | `/api/auth/logout` | Session | Invalidate session & clear cookies | `{ ok: true }` |
| `GET` | `/api/auth/me` | Optional | Check backend session state | `{ ok, authenticated, state? }` |
| `POST` | `/api/bookings` | Session | Atomic booking (`eventId`, `category`, `qty` or `manualSeats`) | `201` `{ ok, bookingId, bookingCode, state }` |
| `POST` | `/api/bookings/:id/cancel` | Owner/Org/Admin | Cancel booking, release seats & auto-promote waitlist | `200` `{ ok, promoted, state }` |
| `POST` | `/api/tickets/verify` | Organizer(owner)/Admin | Atomic QR/manual check-in (`qrPayload` or `ticketCode`, `eventId`) | `200` `{ ok, verification }` or `409` if used |
| `GET` | `/api/organizer/dashboard` | Organizer/Admin | Real DB KPIs & scoped event list | `{ ok, stats, events }` |
| `POST` | `/api/organizer/events` | Organizer/Admin | Create event + custom category seat limits | `201` `{ ok, eventId, state }` |
| `GET` | `/api/admin/dashboard` | Admin | Platform KPIs & reports | `{ ok, overview, reports }` |
| `PATCH` | `/api/admin/events/:id/status` | Admin | Approve, reject, suspend, or reactivate event | `{ ok, eventId, decision }` |
| `POST` | `/api/ai/search` | Public | Natural-language query → structured DB results (`query`) | `{ ok, parsedFilters, events, suggestions }` |
| `POST` | `/api/ai/chat` | Optional | Grounded AI Assistant (`message`, `eventId?`) | `{ ok, reply, matchedEvents, provider }` |
| `GET` | `/api/ai/demand` | Organizer/Admin | Velocity-based demand forecast (`eventId?`) | `{ ok, isEstimate, predictions, categoryComparison }` |

---

## 🛡️ Security

Implemented security controls :
- **Password Security:** Salted `scrypt` hashing (`hashlib.scrypt`) with constant-time verification (`hmac.compare_digest`).
- **Session Management:** 32-byte CSPRNG tokens stored as SHA-256 hashes in SQLite `Sessions`, 7-day expiry, `HttpOnly; SameSite=Lax` cookies, and **session rotation on login/register** to prevent session fixation.
- **CSRF & Origin Checks:** Double-submit `vv_csrf` cookie + `X-CSRF-Token` header (`crypto.timingSafeEqual`) and `Origin` allowlist checks on all `POST`/`PUT`/`PATCH`/`DELETE` requests.
- **RBAC & Authorization:** Enforced server-side on every endpoint (`Customer`, `Organizer` scoped to `organizer_id`, `Admin`). Self-registering as `Admin` is blocked (`403`).
- **Input, SQLi & Upload Protection:** Parameterized SQLite queries (`?`), strict bounds validation, IP rate limiting on `/api/auth/*` & `/api/ai/*`, `403` blocking for dotfiles/DBs/`.env`/`.py`, and **binary magic-byte validation** (PNG/JPG/WebP) on poster uploads.
- **Web Security Headers:** `Content-Security-Policy`, `X-Frame-Options: SAMEORIGIN`, `X-Content-Type-Options: nosniff`, `Referrer-Policy`, and `Permissions-Policy`.

**Known Security Limitations:**
- Payments are simulated (`Sandbox Checkout (Simulated)`)—no live payment gateway is integrated.
- Rate limiting is in-memory per Node.js process (single-instance).
- `script-src` in CSP permits `'unsafe-inline'` due to inline event handlers in `index.html`.

---

## 🚀 Future Improvements

1. **Live Payment Gateway:** Integrate Razorpay or Stripe with signed webhook verification.
2. **PostgreSQL & Redis Scaling:** Support multi-instance deployments with shared session/rate-limit stores.
3. **Cross-Browser QR Frame Decoder:** Bundle a pure-JS QR decoder fallback alongside Chromium's `BarcodeDetector` for webcam scanning in Firefox/Safari.
4. **Scoped Gate Staff Accounts:** Allow organizers to invite check-in-only staff accounts.
5. **Offline-First PWA Wallet:** Cache issued digital passes locally for low-connectivity venues.

---

## 🧠 Challenges and Learning

- **Preventing Concurrent Double-Bookings & Duplicate Check-Ins:** Resolved by wrapping seat selection, booking insertion, waitlist promotion, and QR check-in inside SQLite `BEGIN IMMEDIATE` transactions with conditional `UPDATE ... WHERE status IN ('Active', 'Valid')` and `UNIQUE` constraints.
- **Bridging Node.js, Python, and C Safely:** Built a persistent newline-delimited JSON stdin/stdout queue between `server.js` and `db_bridge.py`, plus a timeout-guarded `--eval` subprocess interface to `ticket_queue.exe` with automatic Python fallback.
- **Offline Scannable QR Generation:** Implemented a self-contained ISO-18004 QR matrix & Reed-Solomon encoder in `qr_util.js` so digital tickets render and download as PNGs without relying on external CDNs.
- **Zero-Hallucination AI Integration:** Grounded all AI Assistant and Smart Search outputs directly in live SQLite queries so the assistant never invents events, prices, or seat counts.

---


## 👤 Author

- **Developer:** Aditi Sasane
- **GitHub:** [https://github.com/adiii-design](https://github.com/adiii-design)
- **Project:** [VenueVault](https://github.com/adiii-design/VenueVault)