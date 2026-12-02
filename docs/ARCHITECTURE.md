# VenueVault — Architecture, ER Diagrams & Hackathon Demo Guide

## 1. System Architecture
```mermaid
flowchart TD
    UI["Frontend SPA (index.html, app.js, qr_util.js, phase3_ui.js, phase4_ai.js, dsa_lab.js)"]
    WS["WebSocket Hub (/ws, RFC 6455, Cookie Auth)"]
    API["Node.js HTTP Server (server.js)"]
    BRIDGE["Python SQLite Bridge (db_bridge.py)"]
    P3["Phase 3 Handlers (phase3_handlers.py)"]
    AI["Phase 4 AI Engine (ai_engine.py) + Optional Gemini API"]
    DSA["Phase 5 DSA Engine (dsa_engine.py)"]
    CENG["Compiled C Engine (ticket_queue.exe)"]
    DB[("SQLite Database (venuevault.db, WAL Mode)")]

    UI -->|REST JSON + HttpOnly Cookie| API
    UI <-->|Real-Time Sync| WS
    API --> WS
    API -->|stdin/stdout JSON| BRIDGE
    API -.->|Optional Grounded Phrasing| AI
    BRIDGE --> P3
    BRIDGE --> AI
    BRIDGE --> DSA
    DSA -->|Controlled --eval| CENG
    BRIDGE --> DB
    P3 --> DB
```

## 2. Database ER Diagram
```mermaid
erDiagram
    Users ||--o| Organizers : "manages"
    Users ||--o{ Sessions : "authenticates"
    Users ||--o{ Bookings : "places"
    Users ||--o{ Waitlist : "joins"
    Users ||--o{ Wishlists : "saves"
    Users ||--o{ Notifications : "receives"
    Organizers ||--o{ Events : "hosts"
    Venues ||--o{ Seats : "contains"
    Venues ||--o{ Events : "hosts_at"
    Events ||--o{ Event_Seats : "inventories"
    Events ||--o{ Bookings : "receives"
    Events ||--o{ Event_Approvals : "moderated_by"
    Bookings ||--o{ Tickets : "issues"
    Bookings ||--o| Payments : "recorded_in"
    Tickets ||--o| Checkins : "verified_at"
```

## 3. Booking Workflow (Atomic Transaction)
```mermaid
sequenceDiagram
    actor User
    participant UI as Frontend
    participant API as server.js
    participant DB as db_bridge.py + SQLite
    participant C as ticket_queue.exe

    User->>UI: Select Event, Category & Qty/Seats
    UI->>API: POST /api/bookings
    API->>DB: book_ticket (BEGIN IMMEDIATE)
    DB->>C: Optional Circular Queue seat dequeue (--eval)
    DB->>DB: Update Event_Seats (status='booked' WHERE available)
    DB->>DB: Insert Bookings, Payments (Simulated), Tickets (SHA-256 QR hash)
    DB-->>API: COMMIT + Booking/Ticket state
    API-->>WS: Broadcast seats:updated
    API-->>UI: 201 Created -> Open Digital QR Pass
```

## 4. QR Verification Workflow
```mermaid
flowchart LR
    SCAN["Camera / Image / Manual Ticket ID"] --> API["POST /api/tickets/verify"]
    API --> AUTH{"Role = Organizer(owner) or Admin?"}
    AUTH -- No --> R403["403 Forbidden"]
    AUTH -- Yes --> HASH["Hash QR Token (SHA-256)"]
    HASH --> CHK{"Exists, Correct Event, Not Cancelled/Expired/Used?"}
    CHK -- No --> REJ["400 / 404 / 409 Rejected"]
    CHK -- Yes --> UPD["Atomic UPDATE Tickets SET status='Checked-In' WHERE status IN ('Active','Valid')"]
    UPD --> INS["INSERT Checkins (UNIQUE ticket_id)"]
    INS --> WS["WS checkin:updated (Scoped to Admin/Owner)"]
```

## 5. Waiting-List Promotion Workflow
```mermaid
flowchart LR
    CANC["Booking Cancelled"] --> REL["Release Event_Seats -> 'available'"]
    REL --> PQ["Build PriorityWaitQueue (priority DESC, id ASC)"]
    PQ --> CQ["Build CircularSeatQueue from available seats"]
    CQ --> FIT{"Head qty <= available?"}
    FIT -- No --> STOP["Stop (Strict Priority Fairness)"]
    FIT -- Yes --> PROM["Auto-Book, Issue QR Tickets, Mark Promoted, Notify User"]
    PROM --> FIT
```

## 6. AI Architecture
- **Grounded Rule/NLP Engine (`ai_engine.py`)**: Queries live SQLite tables for Personalized Recommendations, Natural-Language Smart Search, Grounded AI Assistant, Demand Prediction (clearly labeled as estimates), and Organizer Insights.
- **Optional External LLM (`server.js`)**: If `GEMINI_API_KEY` is configured, only anonymized event summaries are sent for phrasing enhancement; any failure falls back silently to `ai_engine.py`.

## 7. DSA Integration Architecture
- **Circular Array Queue**: `CircularSeatQueue` & `ticket_queue.c` (`SeatQueue`) manage per-event, per-category available seats.
- **Priority Queue**: `PriorityWaitQueue` (binary heap) & `ticket_queue.c` (`WaitQueue`) enforce priority + FIFO tie-breaking.
- **Hash Map**: `ChainedHashMap` (FNV-1a + separate chaining) provides $O(1)$ average in-request seat/booking indexing.
- **Sorting & Searching**: `merge_sort` sorts event discovery results; `quick_sort` & `binary_search_by_key` support fast sorting/lookup.
- **Greedy Seat Allocation**: Sliding-window row scan selects contiguous adjacent seats within budget.

## 8. 5-Minute Hackathon Demo Script
- **0:00 – 0:40 Problem**: Explain fragmented discovery, seat collisions, manual waitlists, and fake/duplicate QR passes.
- **0:40 – 1:30 Smart Discovery**: Run AI Smart Search (`"Find technology events under ₹500"`), show parsed filter chips, personalized recommendations, and event details.
- **1:30 – 2:20 Smart Booking**: Pick a category, click **Smart Seat Recommendation** (Greedy adjacent seats), confirm simulated checkout, and view/download the PNG Digital QR Pass.
- **2:20 – 3:10 DSA Intelligence**: Open **VenueVault DSA Lab**, step through Circular Queue wraparound, Priority Queue FIFO tie-breaking, and run the live **Performance Benchmark**.
- **3:10 – 4:00 QR Verification**: Switch to Organizer → **QR Check-In**, verify the ticket (via QR or Ticket ID), show attendee details, and scan again to prove duplicate check-in rejection.
- **4:00 – 4:40 AI Intelligence**: Open **AI Insights & Demand** (Organizer) and the **Floating AI Assistant** to query VIP availability and cancellation policy.
- **4:40 – 5:00 Conclusion**: Show **Admin Control** platform overview and summarize how AI + DSA + Real-Time WebSockets + Atomic SQLite QR verification unify the event lifecycle.
