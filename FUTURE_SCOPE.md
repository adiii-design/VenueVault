# VenueVault — Future Scope

1. **Live Payment Gateway Integration**: Replace simulated checkout (`Sandbox Checkout (Simulated)`) with Razorpay/Stripe payment intents and signed webhook verification.
2. **PostgreSQL & Redis Scaling**: Migrate from single-node SQLite WAL to PostgreSQL for horizontal multi-instance scaling and Redis for distributed rate limiting and WebSocket pub/sub.
3. **Cross-Browser QR Decoder**: Bundle a lightweight pure-JS QR frame decoder (`jsQR`) alongside `BarcodeDetector` so live webcam scanning works identically in Firefox and Safari as well as Chrome/Edge.
4. **Staff Gate Accounts**: Add scoped `Staff` sub-accounts under Organizers that can access only the QR Check-In scanner for assigned events.
5. **Offline-First PWA Ticket Wallet**: Cache issued digital passes in IndexedDB via a Service Worker for zero-connectivity venue entry.
