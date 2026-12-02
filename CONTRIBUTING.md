# Contributing to VenueVault

Thank you for your interest in contributing to **VenueVault**!

## How to Contribute
1. **Fork** the repository and create a feature branch from `main`:
   ```powershell
   git checkout -b feature/your-feature-name
   ```
2. **Keep changes clean & modular**:
   - Preserve the zero-external-dependency architecture (Node.js + Python stdlib + SQLite + Vanilla JS).
   - Never commit `.env`, `*.db`, `*.bak`, `__pycache__/`, `*.exe`, or real credentials.
3. **Run all tests before opening a Pull Request**:
   ```powershell
   node --check server.js
   node --check app.js
   python test_security.py
   python test_phase3.py
   python test_phase4.py
   python test_phase5.py
   python test_phase6_e2e.py
   ```
4. **Open a Pull Request** using the PR template and describe your changes and test results clearly.
