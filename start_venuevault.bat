@echo off
cd /d "%~dp0"
echo Starting VenueVault Server with SQLite Database...
echo Open http://localhost:3000 in your browser.
node server.js
pause
