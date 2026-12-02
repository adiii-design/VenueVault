# VenueVault — API Documentation

All mutating endpoints (`POST`, `PUT`, `PATCH`, `DELETE`) require `X-CSRF-Token` matching the `vv_csrf` cookie when a session is active, and same-origin `Origin` headers.

## Public & Discovery Endpoints
| Method | Endpoint | Auth | Description |
|---|---|---|---|
| `GET` | `/api/health` | Public | Server & SQLite health summary |
| `GET` | `/api/public/events` | Public | Filtered approved/active events & seat counts |
| `GET` | `/api/events/:id` | Public | Event details & category breakdown |
| `GET` | `/api/events/:id/seats` | Public | Live seat map & hold status |
| `POST` | `/api/events/:id/recommend-seats` | Public | Greedy adjacent seat recommendation |
| `GET` | `/api/ai/recommendations` | Optional | Personalized or popularity-fallback picks |
| `GET`/`POST` | `/api/ai/search` | Public | Natural-language query -> structured DB search |
| `POST` | `/api/ai/chat` | Optional | Grounded AI Event Assistant (rate-limited) |
| `GET` | `/api/dsa/benchmark?n=500` | Public | Reproducible DSA benchmark timings |

## Authentication & Customer Endpoints
| Method | Endpoint | Auth | Description |
|---|---|---|---|
| `POST` | `/api/auth/register` | Public | Register `Customer` or `Organizer` (blocks `Admin`) |
| `POST` | `/api/auth/login` | Public | Scrypt verification + session rotation |
| `POST` | `/api/auth/logout` | Session | Invalidates DB session & clears cookies |
| `GET` | `/api/auth/me` | Optional | Returns current session state & CSRF cookie |
| `GET` | `/api/state` | Session | Full scoped workspace state |
| `POST` | `/api/events/:id/holds` | Session | Temporary 5-minute seat hold |
| `DELETE` | `/api/events/:id/holds` | Session | Release user's seat holds |
| `POST` | `/api/bookings` | Session | Atomic booking (simulated payment) + QR ticket issuance |
| `GET` | `/api/bookings/:id` | Owner/Org/Admin | Booking & ticket details |
| `POST` | `/api/bookings/:id/cancel` | Owner/Org/Admin | Atomic cancel, refund status & waitlist promotion |
| `POST` | `/api/waitlist` | Session | Join event+category priority waitlist |
| `DELETE` | `/api/waitlist/:id` | Owner/Org/Admin | Leave waitlist |
| `POST` | `/api/wishlist/toggle` | Session | Toggle saved event |

## Organizer Endpoints (`Organizer` own events or `Admin`)
| Method | Endpoint | Description |
|---|---|---|
| `GET` | `/api/organizer/dashboard` | Real DB KPIs & scoped event list |
| `POST` | `/api/organizer/upload-poster` | Upload PNG/JPG/WebP poster (magic-byte validated) |
| `POST` | `/api/organizer/events` | Create event + custom category seat pools |
| `PUT` | `/api/organizer/events/:id` | Update own event & available seat prices |
| `POST` | `/api/organizer/events/:id/cancel` | Cancel own event & notify attendees |
| `DELETE` | `/api/organizer/events/:id` | Delete own event (only if 0 confirmed bookings) |
| `GET` | `/api/organizer/bookings` | Search & filter bookings for own events |
| `GET` | `/api/organizer/events/:id/analytics` | Sales, check-ins, attendance %, trends, attendees |
| `POST` | `/api/tickets/verify` | Atomic QR or manual Ticket-ID check-in |
| `GET` | `/api/organizer/checkins` | Recent check-in history |
| `GET` | `/api/ai/demand` | AI demand forecast (estimates) |
| `GET` | `/api/ai/organizer-insights` | Actionable AI organizer insights |

## Admin Endpoints (`Admin` only — `403` for Customer & Organizer)
| Method | Endpoint | Description |
|---|---|---|
| `GET` | `/api/admin/dashboard` | Platform KPIs & category/monthly/organizer reports |
| `GET` | `/api/admin/users` | Search & filter users & organizers |
| `PATCH` | `/api/admin/users/:id/status` | Activate or deactivate user account |
| `PATCH` | `/api/admin/users/:id/organizer` | Set organizer `verified` / `pending` / `suspended` |
| `GET` | `/api/admin/events` | List all platform events |
| `PATCH` | `/api/admin/events/:id/status` | Approve, reject, suspend, or reactivate event |
