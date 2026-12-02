/**
 * VenueVault — Node.js HTTP + SQLite REST API Server (Phase 1+)
 * Uses Node built-ins + persistent Python sqlite3 bridge.
 * Features HTTP-only cookie sessions, scrypt auth, RBAC enforcement,
 * per-event seat & waitlist endpoints, and basic IP rate limiting.
 */

"use strict";

const http = require("http");
const crypto = require("crypto");
const fs = require("fs");
const path = require("path");
const { spawn } = require("child_process");

const PORT = Number(process.env.PORT || 3000);
const HOST = process.env.HOST || "0.0.0.0";
const ROOT_DIR = __dirname;
const PYTHON_BIN = process.env.PYTHON_BIN || "python";
const SESSION_COOKIE = "vv_session";
const CSRF_COOKIE = "vv_csrf";
const IS_PROD = process.env.NODE_ENV === "production";
const SECURITY_HEADERS = {
  "X-Content-Type-Options": "nosniff",
  "X-Frame-Options": "SAMEORIGIN",
  "Referrer-Policy": "strict-origin-when-cross-origin",
  "Permissions-Policy": "geolocation=(), microphone=(), camera=(self)",
  "Content-Security-Policy": "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data: https:; connect-src 'self' ws: wss:; frame-ancestors 'self'; object-src 'none'; base-uri 'self'",
};

// Load .env file if present (zero external dependencies)
(function loadEnvFile() {
  const envPath = path.join(ROOT_DIR, ".env");
  if (!fs.existsSync(envPath)) return;
  try {
    const lines = fs.readFileSync(envPath, "utf8").split(/\r?\n/);
    for (const line of lines) {
      const trimmed = line.trim();
      if (!trimmed || trimmed.startsWith("#")) continue;
      const eq = trimmed.indexOf("=");
      if (eq === -1) continue;
      const k = trimmed.slice(0, eq).trim();
      let v = trimmed.slice(eq + 1).trim();
      if ((v.startsWith('"') && v.endsWith('"')) || (v.startsWith("'") && v.endsWith("'"))) {
        v = v.slice(1, -1);
      }
      if (k && !(k in process.env)) process.env[k] = v;
    }
  } catch { /* ignore malformed .env */ }
})();

const MIME_TYPES = {
  ".html": "text/html; charset=utf-8",
  ".css": "text/css; charset=utf-8",
  ".js": "application/javascript; charset=utf-8",
  ".json": "application/json; charset=utf-8",
  ".c": "text/plain; charset=utf-8",
  ".svg": "image/svg+xml",
  ".png": "image/png",
  ".jpg": "image/jpeg",
  ".jpeg": "image/jpeg",
  ".webp": "image/webp",
};

const BLOCKED_STATIC_EXTS = new Set([".db", ".db-wal", ".db-shm", ".bak", ".py", ".sql", ".exe", ".bat", ".env", ".zip"]);

/* ─── Persistent SQLite Bridge Queue ─────────────────────── */
let bridge = null;
let bridgeReady = false;
let lineBuffer = "";
const pendingQueue = [];
let inFlight = null;

function startBridge() {
  bridge = spawn(PYTHON_BIN, [path.join(ROOT_DIR, "db_bridge.py")], {
    stdio: ["pipe", "pipe", "pipe"],
    env: process.env,
  });

  bridge.stdout.setEncoding("utf8");
  bridge.stdout.on("data", chunk => {
    lineBuffer += chunk;
    let nlIdx;
    while ((nlIdx = lineBuffer.indexOf("\n")) !== -1) {
      const raw = lineBuffer.slice(0, nlIdx).trim();
      lineBuffer = lineBuffer.slice(nlIdx + 1);
      if (!raw) continue;

      let msg;
      try {
        msg = JSON.parse(raw);
      } catch {
        if (inFlight) {
          inFlight.reject(new Error("Invalid JSON from DB bridge"));
          inFlight = null;
          pumpQueue();
        }
        continue;
      }

      if (!bridgeReady && msg.ready) {
        bridgeReady = true;
        console.log(`[VenueVault DB] SQLite ready at ${msg.db}`);
        pumpQueue();
        continue;
      }

      if (inFlight) {
        const current = inFlight;
        inFlight = null;
        current.resolve(msg);
        pumpQueue();
      }
    }
  });

  bridge.stderr.setEncoding("utf8");
  bridge.stderr.on("data", errText => {
    console.error("[DB Bridge Error]", errText.trim());
  });

  bridge.on("exit", code => {
    bridgeReady = false;
    if (inFlight) {
      inFlight.reject(new Error(`DB bridge exited (${code})`));
      inFlight = null;
    }
    while (pendingQueue.length) {
      pendingQueue.shift().reject(new Error(`DB bridge exited (${code})`));
    }
  });
}

function pumpQueue() {
  if (!bridgeReady || inFlight || pendingQueue.length === 0) return;
  inFlight = pendingQueue.shift();
  bridge.stdin.write(JSON.stringify(inFlight.payload) + "\n");
}

function dbCall(action, data = {}) {
  return new Promise((resolve, reject) => {
    pendingQueue.push({ payload: { action, data }, resolve, reject });
    pumpQueue();
  });
}

/* ─── Rate Limiter (Auth & AI Endpoints) ─────────────────── */
const authAttempts = new Map();
function checkRateLimit(req, limit = 30, windowMs = 60_000) {
  const ip = req.socket?.remoteAddress || "local";
  const now = Date.now();
  const entry = authAttempts.get(ip);
  if (!entry || now > entry.resetAt) {
    authAttempts.set(ip, { count: 1, resetAt: now + windowMs });
    return true;
  }
  entry.count += 1;
  return entry.count <= limit;
}

const aiAttempts = new Map();
function checkAiRateLimit(req, limit = 25, windowMs = 60_000) {
  const ip = req.socket?.remoteAddress || "local";
  const now = Date.now();
  const entry = aiAttempts.get(ip);
  if (!entry || now > entry.resetAt) {
    aiAttempts.set(ip, { count: 1, resetAt: now + windowMs });
    return true;
  }
  entry.count += 1;
  return entry.count <= limit;
}

async function enhanceWithExternalAi(userMessage, groundedResult) {
  const apiKey = process.env.GEMINI_API_KEY || "";
  if (!apiKey || !groundedResult?.ok) return groundedResult;
  try {
    const eventsSummary = (groundedResult.matchedEvents || []).map(e => ({
      title: e.title,
      category: e.category,
      date: e.date,
      venue: e.venue,
      location: e.location,
      generalPrice: e.price,
      availableSeats: e.availableSeatsCount,
    }));
    const prompt = [
      "You are VenueVault AI Event Assistant. Answer concisely using ONLY the grounded facts below. Never invent events, prices, or seats.",
      `User question: ${userMessage}`,
      `Grounded answer: ${groundedResult.reply}`,
      `Matched events JSON: ${JSON.stringify(eventsSummary)}`,
    ].join("\n\n");

    const ctrl = new AbortController();
    const timer = setTimeout(() => ctrl.abort(), 5000);
    const resp = await fetch(
      `https://generativelanguage.googleapis.com/v1beta/models/gemini-2.0-flash:generateContent?key=${encodeURIComponent(apiKey)}`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ contents: [{ parts: [{ text: prompt }] }] }),
        signal: ctrl.signal,
      }
    );
    clearTimeout(timer);
    if (!resp.ok) return groundedResult;
    const json = await resp.json();
    const text = json?.candidates?.[0]?.content?.parts?.[0]?.text;
    if (text && text.trim()) {
      return { ...groundedResult, reply: text.trim(), provider: "gemini-grounded" };
    }
  } catch {
    // Fallback to grounded rule engine silently
  }
  return groundedResult;
}

/* ─── Cookie & HTTP Helpers ──────────────────────────────── */
function parseCookies(headerStr) {
  const out = {};
  if (!headerStr) return out;
  for (const part of headerStr.split(";")) {
    const idx = part.indexOf("=");
    if (idx === -1) continue;
    const k = part.slice(0, idx).trim();
    const v = part.slice(idx + 1).trim();
    try {
      out[k] = decodeURIComponent(v);
    } catch {
      out[k] = v;
    }
  }
  return out;
}

function getSessionToken(req) {
  const cookies = parseCookies(req.headers.cookie);
  return cookies[SESSION_COOKIE] || "";
}

function makeCookieHeader(token, maxAgeSeconds) {
  const parts = [
    `${SESSION_COOKIE}=${encodeURIComponent(token)}`,
    "Path=/",
    "HttpOnly",
    "SameSite=Lax",
    `Max-Age=${maxAgeSeconds}`,
  ];
  if (IS_PROD) parts.push("Secure");
  return parts.join("; ");
}

function makeCsrfCookieHeader(token, maxAgeSeconds) {
  const parts = [
    `${CSRF_COOKIE}=${encodeURIComponent(token)}`,
    "Path=/",
    "SameSite=Lax",
    `Max-Age=${maxAgeSeconds}`,
  ];
  if (IS_PROD) parts.push("Secure");
  return parts.join("; ");
}

function isAllowedOrigin(origin) {
  if (!origin) return true;
  const allowedExtra = (process.env.ALLOWED_ORIGIN || "").split(",").map(s => s.trim()).filter(Boolean);
  return /^https?:\/\/(localhost|127\.0\.0\.1)(:\d+)?$/i.test(origin) || allowedExtra.includes(origin);
}

function verifyCsrf(req) {
  const origin = req.headers.origin;
  if (origin && !isAllowedOrigin(origin)) return false;
  const cookies = parseCookies(req.headers.cookie);
  const csrfCookie = cookies[CSRF_COOKIE];
  if (csrfCookie && cookies[SESSION_COOKIE]) {
    const hdr = req.headers["x-csrf-token"] || "";
    if (!hdr || hdr.length !== csrfCookie.length) return false;
    return crypto.timingSafeEqual(Buffer.from(hdr), Buffer.from(csrfCookie));
  }
  return true;
}

function isValidImageMagicBytes(buf, ext) {
  if (!buf || buf.length < 12) return false;
  if (ext === "png") {
    return buf[0] === 0x89 && buf[1] === 0x50 && buf[2] === 0x4e && buf[3] === 0x47 &&
           buf[4] === 0x0d && buf[5] === 0x0a && buf[6] === 0x1a && buf[7] === 0x0a;
  }
  if (ext === "jpg" || ext === "jpeg") {
    return buf[0] === 0xff && buf[1] === 0xd8 && buf[2] === 0xff;
  }
  if (ext === "webp") {
    return buf.slice(0, 4).toString("ascii") === "RIFF" && buf.slice(8, 12).toString("ascii") === "WEBP";
  }
  return false;
}

function applyCorsHeaders(req, resHeaders) {
  const origin = req.headers.origin;
  if (origin && isAllowedOrigin(origin)) {
    resHeaders["Access-Control-Allow-Origin"] = origin;
    resHeaders["Access-Control-Allow-Credentials"] = "true";
    resHeaders["Access-Control-Allow-Methods"] = "GET,POST,PUT,PATCH,DELETE,OPTIONS";
    resHeaders["Access-Control-Allow-Headers"] = "Content-Type, X-CSRF-Token";
    resHeaders["Vary"] = "Origin";
  }
  return resHeaders;
}

function sendJson(req, res, status, payload, extraHeaders = {}) {
  const headers = applyCorsHeaders(req, {
    "Content-Type": "application/json; charset=utf-8",
    "Cache-Control": "no-store",
    ...SECURITY_HEADERS,
    ...extraHeaders,
  });
  res.writeHead(status, headers);
  res.end(JSON.stringify(payload));
}

function readBody(req, maxBytes = 1e6) {
  return new Promise((resolve, reject) => {
    let body = "";
    req.on("data", chunk => {
      body += chunk;
      if (body.length > maxBytes) {
        reject(new Error("Request body too large"));
        req.destroy();
      }
    });
    req.on("end", () => {
      if (!body.trim()) return resolve({});
      try {
        resolve(JSON.parse(body));
      } catch {
        reject(new Error("Invalid JSON body"));
      }
    });
    req.on("error", reject);
  });
}

function serveStatic(reqPath, res) {
  const rel = reqPath === "/" ? "index.html" : reqPath.replace(/^\/+/, "");
  const safePath = path.resolve(ROOT_DIR, rel);
  const baseName = path.basename(safePath);
  const ext = path.extname(safePath).toLowerCase();

  if (
    !safePath.startsWith(ROOT_DIR + path.sep) &&
    safePath !== path.join(ROOT_DIR, "index.html")
  ) {
    res.writeHead(403);
    res.end("Forbidden");
    return;
  }

  if (
    baseName === "server.js" ||
    baseName.startsWith(".") ||
    rel.split("/").some(seg => seg.startsWith(".")) ||
    BLOCKED_STATIC_EXTS.has(ext) ||
    baseName.includes(".db-")
  ) {
    res.writeHead(403);
    res.end("Forbidden");
    return;
  }

  fs.readFile(safePath, (err, content) => {
    if (err) {
      res.writeHead(404);
      res.end("Not found");
      return;
    }
    res.writeHead(200, {
      "Content-Type": MIME_TYPES[ext] || "application/octet-stream",
      ...SECURITY_HEADERS,
    });
    res.end(content);
  });
}

/* ─── HTTP Server & REST Routes ──────────────────────────── */
const server = http.createServer(async (req, res) => {
  const urlObj = new URL(req.url, `http://${req.headers.host || "localhost"}`);
  const pathname = urlObj.pathname;
  const method = req.method;

  if (!pathname.startsWith("/api/")) {
    return serveStatic(pathname, res);
  }

  if (method === "OPTIONS") {
    res.writeHead(204, applyCorsHeaders(req, { "Content-Length": "0" }));
    res.end();
    return;
  }

  if (["POST", "PUT", "PATCH", "DELETE"].includes(method) && !verifyCsrf(req)) {
    return sendJson(req, res, 403, { ok: false, error: "CSRF validation failed." });
  }

  const sessionToken = getSessionToken(req);

  try {
    if (method === "GET" && pathname === "/api/health") {
      const r = await dbCall("get_public_events", {});
      const totalAvail = (r.events || []).reduce((s, e) => s + (e.availableSeatsCount || 0), 0);
      return sendJson(req, res, 200, {
        ok: true,
        database: "sqlite",
        eventsCount: (r.events || []).length,
        totalAvailableSeats: totalAvail,
      });
    }

    /* ── Public Discovery & Event Details ── */
    if (method === "GET" && (pathname === "/api/public/events" || pathname === "/api/events")) {
      const filters = {
        q: urlObj.searchParams.get("q") || "",
        category: urlObj.searchParams.get("category") || "all",
        location: urlObj.searchParams.get("location") || "all",
        datePreset: urlObj.searchParams.get("datePreset") || urlObj.searchParams.get("date") || "all",
        minPrice: urlObj.searchParams.get("minPrice") || "",
        maxPrice: urlObj.searchParams.get("maxPrice") || "",
        availability: urlObj.searchParams.get("availability") || "all",
        sort: urlObj.searchParams.get("sort") || "upcoming",
      };
      const eventId = urlObj.searchParams.get("eventId");
      const r = await dbCall("get_public_events", { eventId, sessionToken, filters });
      return sendJson(req, res, r.ok ? 200 : 400, r);
    }

    const evDetailMatch = pathname.match(/^\/api\/events\/(\d+)$/);
    if (method === "GET" && evDetailMatch) {
      const r = await dbCall("get_event_detail", {
        eventId: Number(evDetailMatch[1]),
        sessionToken,
      });
      return sendJson(req, res, r.ok ? 200 : (r.status || 400), r);
    }

    const evSeatsMatch = pathname.match(/^\/api\/events\/(\d+)\/seats$/);
    if (method === "GET" && evSeatsMatch) {
      const r = await dbCall("get_event_seats", {
        eventId: Number(evSeatsMatch[1]),
        sessionToken,
      });
      return sendJson(req, res, r.ok ? 200 : (r.status || 400), r);
    }

    const evRecMatch = pathname.match(/^\/api\/events\/(\d+)\/recommend-seats$/);
    if (method === "POST" && evRecMatch) {
      const data = await readBody(req);
      const r = await dbCall("recommend_seats", {
        ...data,
        eventId: Number(evRecMatch[1]),
        sessionToken,
      });
      return sendJson(req, res, r.ok ? 200 : (r.status || 400), r);
    }

    const evHoldsMatch = pathname.match(/^\/api\/events\/(\d+)\/holds$/);
    if (evHoldsMatch && (method === "POST" || method === "DELETE")) {
      if (!sessionToken) return sendJson(req, res, 401, { ok: false, error: "Authentication required." });
      const data = method === "POST" ? await readBody(req) : {};
      const r = await dbCall(method === "POST" ? "hold_seats" : "release_holds", {
        ...data,
        eventId: Number(evHoldsMatch[1]),
        sessionToken,
      });
      if (r.ok) broadcastRealtime("seats:updated", { eventId: Number(evHoldsMatch[1]), reason: method === "POST" ? "hold" : "release" });
      return sendJson(req, res, r.ok ? 200 : (r.status || 400), r);
    }

    /* ── Authentication & Sessions ── */
    if (method === "POST" && pathname === "/api/auth/register") {
      if (!checkRateLimit(req)) {
        return sendJson(req, res, 429, { ok: false, error: "Too many auth requests. Please wait a minute." });
      }
      const data = await readBody(req);
      data.userAgent = req.headers["user-agent"] || "";
      data.prevSessionToken = sessionToken;
      const r = await dbCall("register", data);
      if (!r.ok) return sendJson(req, res, r.status || 400, r);
      const token = r.sessionToken;
      const csrfToken = crypto.randomBytes(24).toString("hex");
      delete r.sessionToken;
      return sendJson(req, res, 201, r, {
        "Set-Cookie": [makeCookieHeader(token, 604800), makeCsrfCookieHeader(csrfToken, 604800)],
      });
    }

    if (method === "POST" && pathname === "/api/auth/login") {
      if (!checkRateLimit(req)) {
        return sendJson(req, res, 429, { ok: false, error: "Too many login attempts. Please wait a minute." });
      }
      const data = await readBody(req);
      data.userAgent = req.headers["user-agent"] || "";
      data.prevSessionToken = sessionToken;
      const r = await dbCall("login", data);
      if (!r.ok) return sendJson(req, res, r.status || 401, r);
      const token = r.sessionToken;
      const csrfToken = crypto.randomBytes(24).toString("hex");
      delete r.sessionToken;
      return sendJson(req, res, 200, r, {
        "Set-Cookie": [makeCookieHeader(token, 604800), makeCsrfCookieHeader(csrfToken, 604800)],
      });
    }

    if (method === "POST" && pathname === "/api/auth/logout") {
      await dbCall("logout", { sessionToken });
      return sendJson(req, res, 200, { ok: true }, {
        "Set-Cookie": [makeCookieHeader("", 0), makeCsrfCookieHeader("", 0)],
      });
    }

    if (method === "GET" && pathname === "/api/auth/me") {
      if (!sessionToken) return sendJson(req, res, 200, { ok: true, authenticated: false });
      const r = await dbCall("get_state", { sessionToken });
      if (!r.ok) {
        return sendJson(req, res, 200, { ok: true, authenticated: false }, {
          "Set-Cookie": [makeCookieHeader("", 0), makeCsrfCookieHeader("", 0)],
        });
      }
      const cookies = parseCookies(req.headers.cookie);
      const extra = !cookies[CSRF_COOKIE]
        ? { "Set-Cookie": makeCsrfCookieHeader(crypto.randomBytes(24).toString("hex"), 604800) }
        : {};
      return sendJson(req, res, 200, { ok: true, authenticated: true, state: r.state }, extra);
    }

    /* ── Phase 4: Public / Optional-Auth AI Endpoints ── */
    if (method === "GET" && pathname === "/api/ai/recommendations") {
      if (!checkAiRateLimit(req)) return sendJson(req, res, 429, { ok: false, error: "AI rate limit reached. Please wait a moment." });
      const r = await dbCall("ai_recommendations", {
        sessionToken,
        similarToEventId: urlObj.searchParams.get("eventId") || null,
        limit: urlObj.searchParams.get("limit") || 6,
      });
      return sendJson(req, res, r.ok ? 200 : (r.status || 400), r);
    }

    if ((method === "GET" || method === "POST") && pathname === "/api/ai/search") {
      if (!checkAiRateLimit(req)) return sendJson(req, res, 429, { ok: false, error: "AI rate limit reached. Please wait a moment." });
      const body = method === "POST" ? await readBody(req) : {};
      const query = body.query || urlObj.searchParams.get("q") || "";
      const r = await dbCall("ai_search", { sessionToken, query });
      return sendJson(req, res, r.ok ? 200 : (r.status || 400), r);
    }

    if (method === "POST" && pathname === "/api/ai/chat") {
      if (!checkAiRateLimit(req)) return sendJson(req, res, 429, { ok: false, error: "AI rate limit reached. Please wait a moment." });
      const data = await readBody(req);
      data.sessionToken = sessionToken;
      const r = await dbCall("ai_chat", data);
      if (!r.ok) return sendJson(req, res, r.status || 400, r);
      const enhanced = await enhanceWithExternalAi(data.message || "", r);
      return sendJson(req, res, 200, enhanced);
    }

    /* ── Phase 5: DSA Performance Benchmark API ── */
    if (method === "GET" && pathname === "/api/dsa/benchmark") {
      const n = Number(urlObj.searchParams.get("n") || 500);
      const r = await dbCall("dsa_benchmark", { n });
      return sendJson(req, res, r.ok ? 200 : 400, r);
    }

    /* ── Protected Workspace Routes (Require Valid Session) ── */
    if (!sessionToken) {
      return sendJson(req, res, 401, { ok: false, error: "Authentication required. Please sign in." });
    }

    if (method === "GET" && pathname === "/api/state") {
      const eventId = urlObj.searchParams.get("eventId");
      const r = await dbCall("get_state", { sessionToken, eventId });
      return sendJson(req, res, r.ok ? 200 : (r.status || 401), r);
    }

    if (method === "GET" && pathname === "/api/bookings") {
      const r = await dbCall("get_state", { sessionToken });
      return sendJson(req, res, r.ok ? 200 : (r.status || 401), r.ok ? { ok: true, bookings: r.state.bookings } : r);
    }

    const bookingDetailMatch = pathname.match(/^\/api\/bookings\/(\d+)$/);
    if (method === "GET" && bookingDetailMatch) {
      const r = await dbCall("get_booking_detail", { id: Number(bookingDetailMatch[1]), sessionToken });
      return sendJson(req, res, r.ok ? 200 : (r.status || 400), r);
    }

    if (method === "POST" && pathname === "/api/bookings") {
      const data = await readBody(req);
      data.sessionToken = sessionToken;
      const r = await dbCall("book_ticket", data);
      if (r.ok) {
        broadcastRealtime(r.waitlisted ? "waitlist:updated" : "seats:updated", {
          eventId: Number(data.eventId),
          reason: r.waitlisted ? "waitlist" : "booking",
          bookingId: r.bookingId || null,
        });
      }
      return sendJson(req, res, r.ok ? 201 : (r.status || 400), r);
    }

    const cancelMatch = pathname.match(/^\/api\/bookings\/(\d+)\/cancel$/);
    if (method === "POST" && cancelMatch) {
      const r = await dbCall("cancel_booking", {
        id: Number(cancelMatch[1]),
        sessionToken,
      });
      if (r.ok) {
        broadcastRealtime("seats:updated", {
          eventId: r.eventId || null,
          reason: "cancellation",
          promotedCount: (r.promoted || []).length,
        });
      }
      return sendJson(req, res, r.ok ? 200 : (r.status || 400), r);
    }

    if (method === "POST" && pathname === "/api/waitlist") {
      const data = await readBody(req);
      data.sessionToken = sessionToken;
      const r = await dbCall("join_queue", data);
      if (r.ok) broadcastRealtime("waitlist:updated", { eventId: Number(data.eventId), reason: "joined" });
      return sendJson(req, res, r.ok ? 201 : (r.status || 400), r);
    }

    const waitDelMatch = pathname.match(/^\/api\/waitlist\/(\d+)$/);
    if (method === "DELETE" && waitDelMatch) {
      const r = await dbCall("leave_queue", {
        id: Number(waitDelMatch[1]),
        sessionToken,
      });
      if (r.ok) broadcastRealtime("waitlist:updated", { reason: "left" });
      return sendJson(req, res, r.ok ? 200 : (r.status || 400), r);
    }

    if (method === "POST" && pathname === "/api/waitlist/promote") {
      const data = await readBody(req);
      data.sessionToken = sessionToken;
      const r = await dbCall("promote_queue", data);
      if (r.ok) broadcastRealtime("seats:updated", { eventId: Number(data.eventId || 0) || null, reason: "promoted" });
      return sendJson(req, res, r.ok ? 200 : (r.status || 403), r);
    }

    if (method === "POST" && pathname === "/api/wishlist/toggle") {
      const data = await readBody(req);
      data.sessionToken = sessionToken;
      const r = await dbCall("toggle_wishlist", data);
      return sendJson(req, res, r.ok ? 200 : (r.status || 400), r);
    }

    if (method === "PUT" && pathname === "/api/profile") {
      const data = await readBody(req);
      data.sessionToken = sessionToken;
      const r = await dbCall("save_profile", data);
      return sendJson(req, res, r.ok ? 200 : (r.status || 400), r);
    }

    if (method === "PATCH" && pathname === "/api/preferences") {
      const data = await readBody(req);
      data.sessionToken = sessionToken;
      const r = await dbCall("save_preferences", data);
      return sendJson(req, res, r.ok ? 200 : (r.status || 400), r);
    }

    if (method === "POST" && pathname === "/api/notifications/read-all") {
      const r = await dbCall("mark_notif_read", { id: null, sessionToken });
      return sendJson(req, res, r.ok ? 200 : (r.status || 400), r);
    }

    const notifReadMatch = pathname.match(/^\/api\/notifications\/(\d+)\/read$/);
    if (method === "POST" && notifReadMatch) {
      const r = await dbCall("mark_notif_read", {
        id: Number(notifReadMatch[1]),
        sessionToken,
      });
      return sendJson(req, res, r.ok ? 200 : (r.status || 400), r);
    }

    if (method === "DELETE" && pathname === "/api/notifications") {
      const r = await dbCall("clear_notifications", { sessionToken });
      return sendJson(req, res, r.ok ? 200 : (r.status || 400), r);
    }

    /* ── Phase 3: QR Ticket Verification ── */
    if (method === "POST" && (pathname === "/api/tickets/verify" || pathname === "/api/organizer/verify-ticket")) {
      const data = await readBody(req);
      data.sessionToken = sessionToken;
      const r = await dbCall("verify_ticket", data);
      if (r.ok && r.verification) {
        broadcastRealtime("checkin:updated", {
          eventId: r.verification.eventId,
          ticketCode: r.verification.ticketCode,
        });
      }
      return sendJson(req, res, r.ok ? 200 : (r.status || 400), r);
    }

    if (method === "GET" && pathname === "/api/organizer/checkins") {
      const eventId = urlObj.searchParams.get("eventId") || 0;
      const r = await dbCall("organizer_checkins", { sessionToken, eventId });
      return sendJson(req, res, r.ok ? 200 : (r.status || 403), r);
    }

    /* ── Phase 3: Organizer Dashboard & Event Management ── */
    if (method === "GET" && pathname === "/api/organizer/dashboard") {
      const r = await dbCall("organizer_dashboard", { sessionToken });
      return sendJson(req, res, r.ok ? 200 : (r.status || 403), r);
    }

    if (method === "POST" && pathname === "/api/organizer/upload-poster") {
      const me = await dbCall("get_state", { sessionToken });
      const role = me?.state?.currentUser?.role;
      if (!me.ok || (role !== "Organizer" && role !== "Admin")) {
        return sendJson(req, res, 403, { ok: false, error: "Access denied." });
      }
      const data = await readBody(req, 3.5e6);
      const dataUrl = String(data.dataUrl || "");
      const m = dataUrl.match(/^data:image\/(png|jpeg|jpg|webp);base64,([A-Za-z0-9+/=]+)$/i);
      if (!m) {
        return sendJson(req, res, 400, { ok: false, error: "Invalid image format. Use PNG, JPG, or WebP." });
      }
      const ext = m[1].toLowerCase() === "jpeg" ? "jpg" : m[1].toLowerCase();
      const buf = Buffer.from(m[2], "base64");
      if (buf.length > 2 * 1024 * 1024) {
        return sendJson(req, res, 400, { ok: false, error: "Poster image must be under 2 MB." });
      }
      if (!isValidImageMagicBytes(buf, ext)) {
        return sendJson(req, res, 400, { ok: false, error: "Uploaded file content does not match a valid PNG, JPG, or WebP image." });
      }
      const uploadDir = path.join(ROOT_DIR, "uploads");
      fs.mkdirSync(uploadDir, { recursive: true });
      const fileName = `poster-${Date.now()}-${crypto.randomBytes(4).toString("hex")}.${ext}`;
      fs.writeFileSync(path.join(uploadDir, fileName), buf);
      return sendJson(req, res, 201, { ok: true, posterUrl: `/uploads/${fileName}` });
    }

    if (method === "POST" && pathname === "/api/organizer/events") {
      const data = await readBody(req);
      data.sessionToken = sessionToken;
      const r = await dbCall("organizer_create_event", data);
      if (r.ok) broadcastRealtime("events:updated", { eventId: r.eventId, reason: "created" });
      return sendJson(req, res, r.ok ? 201 : (r.status || 400), r);
    }

    const orgEvMatch = pathname.match(/^\/api\/organizer\/events\/(\d+)$/);
    if (orgEvMatch && method === "PUT") {
      const data = await readBody(req);
      data.sessionToken = sessionToken;
      data.eventId = Number(orgEvMatch[1]);
      const r = await dbCall("organizer_update_event", data);
      if (r.ok) broadcastRealtime("events:updated", { eventId: r.eventId, reason: "updated" });
      return sendJson(req, res, r.ok ? 200 : (r.status || 400), r);
    }

    if (orgEvMatch && method === "DELETE") {
      const r = await dbCall("organizer_cancel_or_delete_event", {
        sessionToken,
        eventId: Number(orgEvMatch[1]),
        mode: "delete",
      });
      if (r.ok) broadcastRealtime("events:updated", { eventId: Number(orgEvMatch[1]), reason: "deleted" });
      return sendJson(req, res, r.ok ? 200 : (r.status || 400), r);
    }

    const orgEvCancelMatch = pathname.match(/^\/api\/organizer\/events\/(\d+)\/cancel$/);
    if (orgEvCancelMatch && method === "POST") {
      const r = await dbCall("organizer_cancel_or_delete_event", {
        sessionToken,
        eventId: Number(orgEvCancelMatch[1]),
        mode: "cancel",
      });
      if (r.ok) broadcastRealtime("events:updated", { eventId: Number(orgEvCancelMatch[1]), reason: "cancelled" });
      return sendJson(req, res, r.ok ? 200 : (r.status || 400), r);
    }

    const orgEvAnalyticsMatch = pathname.match(/^\/api\/organizer\/events\/(\d+)\/analytics$/);
    if (orgEvAnalyticsMatch && method === "GET") {
      const r = await dbCall("organizer_event_analytics", {
        sessionToken,
        eventId: Number(orgEvAnalyticsMatch[1]),
      });
      return sendJson(req, res, r.ok ? 200 : (r.status || 403), r);
    }

    if (method === "GET" && pathname === "/api/organizer/bookings") {
      const r = await dbCall("organizer_bookings", {
        sessionToken,
        eventId: urlObj.searchParams.get("eventId") || 0,
        category: urlObj.searchParams.get("category") || "all",
        status: urlObj.searchParams.get("status") || "all",
        date: urlObj.searchParams.get("date") || "",
        q: urlObj.searchParams.get("q") || "",
      });
      return sendJson(req, res, r.ok ? 200 : (r.status || 403), r);
    }

    /* ── Phase 3: Admin Dashboard & Platform Management ── */
    if (method === "GET" && pathname === "/api/admin/dashboard") {
      const r = await dbCall("admin_dashboard", { sessionToken });
      return sendJson(req, res, r.ok ? 200 : (r.status || 403), r);
    }

    if (method === "GET" && pathname === "/api/admin/users") {
      const r = await dbCall("admin_users", {
        sessionToken,
        role: urlObj.searchParams.get("role") || "all",
        status: urlObj.searchParams.get("status") || "all",
        q: urlObj.searchParams.get("q") || "",
      });
      return sendJson(req, res, r.ok ? 200 : (r.status || 403), r);
    }

    const adminUserStatusMatch = pathname.match(/^\/api\/admin\/users\/(\d+)\/status$/);
    if (adminUserStatusMatch && method === "PATCH") {
      const data = await readBody(req);
      data.sessionToken = sessionToken;
      data.userId = Number(adminUserStatusMatch[1]);
      const r = await dbCall("admin_update_user_status", data);
      return sendJson(req, res, r.ok ? 200 : (r.status || 403), r);
    }

    const adminOrgMatch = pathname.match(/^\/api\/admin\/users\/(\d+)\/organizer$/);
    if (adminOrgMatch && method === "PATCH") {
      const data = await readBody(req);
      data.sessionToken = sessionToken;
      data.userId = Number(adminOrgMatch[1]);
      const r = await dbCall("admin_update_organizer", data);
      return sendJson(req, res, r.ok ? 200 : (r.status || 403), r);
    }

    if (method === "GET" && pathname === "/api/admin/events") {
      const r = await dbCall("admin_events", { sessionToken });
      return sendJson(req, res, r.ok ? 200 : (r.status || 403), r);
    }

    const adminEvStatusMatch = pathname.match(/^\/api\/admin\/events\/(\d+)\/status$/);
    if (adminEvStatusMatch && method === "PATCH") {
      const data = await readBody(req);
      data.sessionToken = sessionToken;
      data.eventId = Number(adminEvStatusMatch[1]);
      const r = await dbCall("admin_update_event_status", data);
      if (r.ok) broadcastRealtime("events:updated", { eventId: Number(adminEvStatusMatch[1]), reason: r.decision });
      return sendJson(req, res, r.ok ? 200 : (r.status || 403), r);
    }

    /* ── Phase 4: Protected AI Demand & Insights Endpoints ── */
    if (method === "GET" && pathname === "/api/ai/demand") {
      if (!checkAiRateLimit(req)) return sendJson(req, res, 429, { ok: false, error: "AI rate limit reached." });
      const r = await dbCall("ai_demand", {
        sessionToken,
        eventId: urlObj.searchParams.get("eventId") || null,
      });
      return sendJson(req, res, r.ok ? 200 : (r.status || 403), r);
    }

    if (method === "GET" && pathname === "/api/ai/organizer-insights") {
      if (!checkAiRateLimit(req)) return sendJson(req, res, 429, { ok: false, error: "AI rate limit reached." });
      const r = await dbCall("ai_organizer_insights", { sessionToken });
      return sendJson(req, res, r.ok ? 200 : (r.status || 403), r);
    }

    return sendJson(req, res, 404, { ok: false, error: "Endpoint not found" });
  } catch (err) {
    console.error("[API Error]", err.stack || err.message);
    return sendJson(req, res, 500, { ok: false, error: IS_PROD ? "Internal server error." : err.message });
  }
});

/* ─── Built-in RFC 6455 WebSocket Hub (/ws) with Session Auth ── */
const wsClients = new Map(); // socket -> { userId, role, organizerId }

function encodeWsFrame(textPayload, opcode = 0x1) {
  const payload = Buffer.from(String(textPayload), "utf8");
  const len = payload.length;
  let header;
  if (len < 126) {
    header = Buffer.from([0x80 | opcode, len]);
  } else if (len < 65536) {
    header = Buffer.alloc(4);
    header[0] = 0x80 | opcode;
    header[1] = 126;
    header.writeUInt16BE(len, 2);
  } else {
    header = Buffer.alloc(10);
    header[0] = 0x80 | opcode;
    header[1] = 127;
    header.writeBigUInt64BE(BigInt(len), 2);
  }
  return Buffer.concat([header, payload]);
}

function broadcastRealtime(event, data = {}, scope = {}) {
  if (wsClients.size === 0) return;
  const msg = encodeWsFrame(JSON.stringify({ event, data, ts: Date.now() }));
  const restrictedStaff = event === "checkin:updated" || Boolean(scope.organizerOnly);
  for (const [sock, meta] of wsClients.entries()) {
    if (sock.destroyed) {
      wsClients.delete(sock);
      continue;
    }
    if (restrictedStaff) {
      const okRole = meta.role === "Admin" || (meta.role === "Organizer" && (!scope.organizerId || meta.organizerId === scope.organizerId));
      if (!okRole) continue;
    }
    if (scope.targetUserId && meta.userId !== scope.targetUserId && meta.role !== "Admin") {
      continue;
    }
    try { sock.write(msg); } catch { wsClients.delete(sock); }
  }
}

server.on("upgrade", async (req, socket) => {
  const urlObj = new URL(req.url || "/", `http://${req.headers.host || "localhost"}`);
  if (urlObj.pathname !== "/ws" && !urlObj.pathname.startsWith("/socket.io")) {
    socket.destroy();
    return;
  }
  const key = req.headers["sec-websocket-key"];
  if (!key) {
    socket.destroy();
    return;
  }

  // Authenticate WebSocket connection via HTTP-only session cookie
  let meta = { userId: null, role: "Guest", organizerId: null };
  const tok = getSessionToken(req);
  if (tok) {
    try {
      const authRes = await dbCall("get_state", { sessionToken: tok });
      if (authRes?.ok && authRes.state?.currentUser) {
        meta = {
          userId: authRes.state.currentUser.id,
          role: authRes.state.currentUser.role,
          organizerId: authRes.state.currentUser.organizerId || null,
        };
      }
    } catch { /* fallback to Guest */ }
  }

  const accept = crypto
    .createHash("sha1")
    .update(key + "258EAFA5-E945-47DA-95CA-C5AB0DC85B11")
    .digest("base64");

  socket.write(
    [
      "HTTP/1.1 101 Switching Protocols",
      "Upgrade: websocket",
      "Connection: Upgrade",
      `Sec-WebSocket-Accept: ${accept}`,
      "\r\n",
    ].join("\r\n")
  );
  wsClients.set(socket, meta);

  socket.on("data", buf => {
    if (buf.length < 2) return;
    const opcode = buf[0] & 0x0f;
    if (opcode === 0x8) {
      wsClients.delete(socket);
      try { socket.end(Buffer.from([0x88, 0x00])); } catch { }
    } else if (opcode === 0x9) {
      try { socket.write(Buffer.from([0x8a, 0x00])); } catch { }
    }
  });
  socket.on("close", () => wsClients.delete(socket));
  socket.on("error", () => wsClients.delete(socket));
  try {
    socket.write(encodeWsFrame(JSON.stringify({ event: "connected", data: { clients: wsClients.size, role: meta.role } })));
  } catch { }
});

startBridge();
server.listen(PORT, HOST, () => {
  console.log(`[VenueVault] Server running at http://${HOST === "0.0.0.0" ? "localhost" : HOST}:${PORT}`);
});

function shutdown() {
  for (const sock of wsClients) try { sock.destroy(); } catch { }
  if (bridge) bridge.kill();
  server.close(() => process.exit(0));
}
process.on("SIGINT", shutdown);
process.on("SIGTERM", shutdown);
