/* ============================================================
   VenueVault — app.js  v3.0
   Core Queue Logic Mirrors ticket_queue.c:
     C enqueue_seat()  <->  seatEnqueue()
     C dequeue_seat()  <->  seatDequeue()
     C enqueue_wait()  <->  queueEnqueue(waitQueue, node)
     C dequeue_wait()  <->  queueDequeue(waitQueue)
     C book_ticket()   <->  bookTicket()
     C cancel_ticket() <->  confirmCancel()
   ============================================================ */

"use strict";

/* ─── Priority & Pricing Constants (match C enum) ────────── */
const PRIORITY = { NORMAL: 0, HIGH: 1, URGENT: 2 };
const SEAT_PRICES = { General: 500, VIP: 1500, Premium: 2500 };
const TOTAL_SEATS = 50;
const STORAGE_KEY = "venuevault_state_v3";

const CATEGORIES = [
  { name: "Technology", icon: "💻" },
  { name: "AI and Machine Learning", icon: "🤖" },
  { name: "Coding and Hackathons", icon: "⚡" },
  { name: "Music and Concerts", icon: "🎵" },
  { name: "Sports", icon: "🏆" },
  { name: "Workshops", icon: "🛠️" },
  { name: "Business and Entrepreneurship", icon: "💼" },
  { name: "Cultural Events", icon: "🎭" },
  { name: "Education", icon: "🎓" },
];

const DEFAULT_EVENTS = [
  {
    id: 1,
    name: "Tech Conference 2026",
    category: "Technology",
    date: "2026-12-12",
    time: "10:00 AM",
    venue: "Main Hall A",
    location: "Mumbai",
    price: 500,
    featured: true,
    description: "Keynotes on distributed systems, cloud architecture, and live engineering demos with industry leaders.",
  },
  {
    id: 2,
    name: "Midnight Synth Music Festival",
    category: "Music and Concerts",
    date: "2026-12-18",
    time: "07:00 PM",
    venue: "Open Sky Arena",
    location: "Bengaluru",
    price: 750,
    featured: true,
    description: "An immersive electronic and indie-rock concert night with 360° stage lighting and spatial audio.",
  },
  {
    id: 3,
    name: "National Champions Sports Gala",
    category: "Sports",
    date: "2026-12-22",
    time: "05:30 PM",
    venue: "Center Court Stadium",
    location: "Delhi",
    price: 600,
    featured: true,
    description: "Championship finals, athlete showcases, and courtside VIP hospitality across the main arena.",
  },
  {
    id: 4,
    name: "Digital Canvas Cultural Exhibition",
    category: "Cultural Events",
    date: "2026-12-27",
    time: "11:00 AM",
    venue: "Atrium West Gallery",
    location: "Pune",
    price: 450,
    featured: false,
    description: "Interactive projection mapping, generative art installations, and live regional heritage showcases.",
  },
  {
    id: 5,
    name: "Founders & Venture Business Summit",
    category: "Business and Entrepreneurship",
    date: "2026-12-30",
    time: "09:30 AM",
    venue: "Pavilion Plaza",
    location: "Hyderabad",
    price: 550,
    featured: true,
    description: "Startup pitch finals, venture partner fireside chats, and founder networking roundtables.",
  },
  {
    id: 6,
    name: "Data Structures & Systems Workshop",
    category: "Workshops",
    date: "2027-01-09",
    time: "09:30 AM",
    venue: "Innovation Lab 3",
    location: "Chennai",
    price: 350,
    featured: false,
    description: "Hands-on C & JavaScript workshop covering circular queues, priority linked lists, and real-time systems.",
  },
];

/* ═══════════════════════════════════════════════════════════
   QUEUE DATA STRUCTURE  (mirrors C WaitQueue linked list)
   ═══════════════════════════════════════════════════════════ */

/** queueEnqueue — inserts maintaining URGENT > HIGH > NORMAL order */
function queueEnqueue(queue, node) {
  let i = queue.length;
  while (i > 0 && queue[i - 1].priority < node.priority) i--;
  queue.splice(i, 0, node);
  logTrace(`enqueue_wait(&sys->wait_queue, "${node.name}", pri=${node.priority}) -> pos #${i + 1}`, "warn");
}

/** queueDequeue — removes & returns highest-priority node (front) */
function queueDequeue(queue) {
  if (queue.length === 0) {
    logTrace("dequeue_wait(&sys->wait_queue) -> NULL (empty)", "muted");
    return null;
  }
  const node = queue.shift();
  logTrace(`dequeue_wait(&sys->wait_queue) -> "${node.name}" (count: ${queue.length})`, "success");
  return node;
}

function queuePeek(queue) { return queue.length > 0 ? queue[0] : null; }

function queueRemoveById(queue, id) {
  const idx = queue.findIndex(n => n.id === id);
  if (idx === -1) return false;
  const [removed] = queue.splice(idx, 1);
  logTrace(`remove_from_wait(&sys->wait_queue, id=${id}) -> removed "${removed.name}"`, "muted");
  return true;
}

/* ═══════════════════════════════════════════════════════════
   SEAT QUEUE  (mirrors C SeatQueue circular array)
   ═══════════════════════════════════════════════════════════ */

/** seatEnqueue — adds freed seat back to available pool */
function seatEnqueue(queue, seatId) {
  if (!queue.includes(seatId)) {
    queue.push(seatId);
    queue.sort((a, b) => a - b);
  }
  logTrace(`enqueue_seat(&sys->available_seats, #${seatId}) -> size=${queue.length}`, "info");
}

/** seatDequeue — removes & returns next available seat (lowest ID first) */
function seatDequeue(queue) {
  if (queue.length === 0) {
    logTrace("dequeue_seat(&sys->available_seats) -> -1 (empty)", "warn");
    return -1;
  }
  const seat = queue.shift();
  logTrace(`dequeue_seat(&sys->available_seats) -> #${seat} (size=${queue.length})`, "info");
  return seat;
}

function seatTierById(seatId) {
  if (seatId <= 10) return "Premium";
  if (seatId <= 25) return "VIP";
  return "General";
}

/* ═══════════════════════════════════════════════════════════
   GLOBAL STATE & AUTHENTICATED SQLITE SYNC
   ═══════════════════════════════════════════════════════════ */
const state = {
  events: DEFAULT_EVENTS.map(e => ({ ...e })),
  eventSeats: {},
  selectedEventId: 1,
  availableSeats: Array.from({ length: TOTAL_SEATS }, (_, i) => i + 1),
  bookedSeats: new Set(),
  selectedSeats: new Set(),
  waitQueue: [],
  tickets: [],
  wishlist: [],
  notifications: [],
  activity: [],
  traceLogs: [],
  profile: { first: "", last: "", email: "", phone: "", city: "", bio: "", avatarTheme: "" },
  promotionsCount: 0,
  currentUser: null,
  ticketFilter: "all",
  exploreView: "grid",
  lightMode: false,
  loggedIn: false,
  activeDetailId: null,
  pendingAction: null,
  serverConnected: false,
};

function getCookieValue(name) {
  const m = document.cookie.match(new RegExp("(?:^|;\\s*)" + name + "=([^;]*)"));
  return m ? decodeURIComponent(m[1]) : "";
}

async function apiRequest(method, url, body) {
  if (window?.location?.protocol === "file:") {
    throw new Error("Opened as a local file (file://). Start the server ('node server.js') and open http://localhost:3000.");
  }
  const opts = { method, headers: {}, credentials: "include" };
  if (method !== "GET" && method !== "HEAD") {
    const csrf = getCookieValue("vv_csrf");
    if (csrf) opts.headers["X-CSRF-Token"] = csrf;
  }
  if (body !== undefined) {
    opts.headers["Content-Type"] = "application/json";
    opts.body = JSON.stringify(body);
  }
  let res;
  try {
    res = await fetch(url, opts);
    const ctype = res.headers.get("content-type") || "";
    // Fallback to port 3000 only if served from a static dev server (e.g. Live Server :5500) that doesn't host /api/*
    const host = window?.location?.hostname;
    if (
      (res.status === 404 || res.status === 405 || res.status === 501) &&
      !ctype.includes("application/json") &&
      url.startsWith("/api/") &&
      (host === "localhost" || host === "127.0.0.1") &&
      window.location.port !== "3000"
    ) {
      res = await fetch(`http://${host}:3000${url}`, opts);
    }
  } catch {
    throw new Error("Cannot reach VenueVault server. Make sure 'node server.js' is running and open http://localhost:3000.");
  }
  const payload = await res.json().catch(() => ({}));
  if (res.status === 401 && url !== "/api/auth/login" && url !== "/api/auth/register" && url !== "/api/auth/me") {
    if (state.loggedIn) {
      state.loggedIn = false;
      state.currentUser = null;
      returnToHome();
      toast("Your session has expired. Please sign in again.", "warning");
    }
  }
  if (!res.ok || payload.ok === false) {
    throw new Error(payload.error || `Request failed (${res.status})`);
  }
  return payload;
}

function getEventAvailableCount(ev) {
  if (!ev) return 0;
  if (typeof ev.availableSeatsCount === "number") return ev.availableSeatsCount;
  const seats = state.eventSeats[ev.id];
  if (Array.isArray(seats)) return seats.filter(s => s.status === "available").length;
  return TOTAL_SEATS;
}

function getEventPrice(ev, category) {
  if (ev && ev.prices && typeof ev.prices[category] === "number") return ev.prices[category];
  return SEAT_PRICES[category] || 500;
}

function syncActiveEventSeatSets() {
  const evId = getActiveBookEventId();
  const seats = state.eventSeats[evId] || [];
  state.availableSeats = seats.filter(s => s.status === "available").map(s => s.seatNumber);
  state.bookedSeats = new Set(seats.filter(s => s.status !== "available").map(s => s.seatNumber));
}

function applyRbacVisibility() {
  const role = state.currentUser?.role || "Guest";
  const canManageQueues = role === "Organizer" || role === "Admin";
  document.getElementById("btnPromoteWaitlist")?.classList.toggle("hidden", !canManageQueues);
  document.getElementById("nav-group-organizer")?.classList.toggle("hidden", !canManageQueues);
  document.getElementById("nav-group-admin")?.classList.toggle("hidden", role !== "Admin");

  const isAuth = Boolean(state.loggedIn && state.currentUser);
  document.getElementById("navSignInBtn")?.classList.toggle("hidden", isAuth);
  document.getElementById("navRegisterBtn")?.classList.toggle("hidden", isAuth);
  document.getElementById("navWorkspaceBtn")?.classList.toggle("hidden", !isAuth);
}

function hydrateFromServerState(srv) {
  if (!srv) return;
  if (Array.isArray(srv.events) && srv.events.length) state.events = srv.events;
  if (Array.isArray(srv.recommendedEvents)) state.recommendedEvents = srv.recommendedEvents;
  if (srv.selectedEventId) state.selectedEventId = srv.selectedEventId;
  if (srv.selectedEventId && Array.isArray(srv.selectedEventSeats)) {
    state.eventSeats[srv.selectedEventId] = srv.selectedEventSeats;
  }
  if (Array.isArray(srv.tickets)) state.tickets = srv.tickets;
  if (Array.isArray(srv.waitQueue)) state.waitQueue = srv.waitQueue;
  if (Array.isArray(srv.wishlist)) state.wishlist = srv.wishlist;
  if (Array.isArray(srv.notifications)) state.notifications = srv.notifications;
  if (Array.isArray(srv.activity)) state.activity = srv.activity;
  if (srv.profile) {
    state.profile = {
      first: srv.profile.firstName || "",
      last: srv.profile.lastName || "",
      email: srv.profile.email || "",
      phone: srv.profile.phone || "",
      city: srv.profile.city || "",
      bio: srv.profile.bio || "",
      avatarTheme: srv.profile.avatarTheme || "",
    };
  }
  if (srv.currentUser) state.currentUser = srv.currentUser;
  if (typeof srv.promotionsCount === "number") state.promotionsCount = srv.promotionsCount;
  state.loggedIn = Boolean(srv.loggedIn && srv.currentUser);
  if (typeof srv.lightMode === "boolean") state.lightMode = srv.lightMode;

  syncActiveEventSeatSets();
  applyTheme(state.lightMode);
  applyRbacVisibility();
  refreshAllViews();
  syncProfileInputs();
  saveState();
}

async function fetchEventSeats(eventId) {
  if (!eventId || !state.serverConnected) return [];
  try {
    const res = await apiRequest("GET", `/api/events/${eventId}/seats`);
    state.eventSeats[eventId] = res.seats || [];
    syncActiveEventSeatSets();
    return state.eventSeats[eventId];
  } catch {
    return state.eventSeats[eventId] || [];
  }
}

async function initDatabaseConnection() {
  if (typeof fetch !== "function" || !window?.location?.protocol?.startsWith("http")) {
    return false;
  }
  try {
    state.serverConnected = true;
    const me = await apiRequest("GET", "/api/auth/me");
    if (me.authenticated && me.state) {
      hydrateFromServerState(me.state);
      logTrace("auth_session -> restored authenticated SQLite session", "success");
      initRealtimeSocket();
      return true;
    }
    state.loggedIn = false;
    state.currentUser = null;
    const pub = await apiRequest("GET", "/api/public/events");
    if (Array.isArray(pub.events) && pub.events.length) {
      state.events = pub.events;
      state.recommendedEvents = pub.recommendedEvents || [];
      state.selectedEventId = pub.selectedEventId || pub.events[0].id;
      if (Array.isArray(pub.seats)) state.eventSeats[state.selectedEventId] = pub.seats;
    }
    applyRbacVisibility();
    refreshAllViews();
    initRealtimeSocket();
    return true;
  } catch {
    state.serverConnected = false;
    return false;
  }
}

let wsSocket = null;
let wsRetryDelay = 1500;
let lastRealtimeSig = "";
function setRealtimeIndicator(connected) {
  const pill = document.getElementById("realtimeStatusPill");
  if (!pill) return;
  pill.classList.toggle("offline", !connected);
  pill.textContent = connected ? "● Live Sync" : "○ Polling Fallback";
}

function initRealtimeSocket() {
  if (typeof WebSocket === "undefined" || !window?.location?.protocol?.startsWith("http")) return;
  if (wsSocket && (wsSocket.readyState === WebSocket.OPEN || wsSocket.readyState === WebSocket.CONNECTING)) return;
  try {
    const wsProto = window.location.protocol === "https:" ? "wss:" : "ws:";
    const originHost = window.location.host;
    wsSocket = new WebSocket(`${wsProto}//${originHost}/ws`);
    wsSocket.onopen = () => {
      wsRetryDelay = 1500;
      setRealtimeIndicator(true);
    };
    wsSocket.onclose = () => {
      setRealtimeIndicator(false);
      setTimeout(initRealtimeSocket, wsRetryDelay);
      wsRetryDelay = Math.min(15000, Math.round(wsRetryDelay * 1.6));
    };
    wsSocket.onerror = () => setRealtimeIndicator(false);
    wsSocket.onmessage = ev => {
      try {
        const msg = JSON.parse(ev.data);
        const sig = `${msg.event}:${msg.ts || ""}:${msg.data?.eventId || ""}`;
        if (sig === lastRealtimeSig) return;
        lastRealtimeSig = sig;
        handleRealtimeMessage(msg);
      } catch { }
    };
  } catch {
    setRealtimeIndicator(false);
  }
}

async function handleRealtimeMessage(msg) {
  if (!msg || !msg.event || msg.event === "connected") return;
  const evId = msg.data?.eventId;
  if (msg.event === "seats:updated" || msg.event === "waitlist:updated") {
    try {
      await fetchFilteredEvents(true);
      const activeId = getActiveBookEventId();
      if (activeId && (!evId || Number(evId) === Number(activeId))) {
        const beforeSel = Array.from(state.selectedSeats);
        const seats = await fetchEventSeats(activeId);
        const conflicted = beforeSel.filter(num => {
          const s = seats.find(x => x.seatNumber === num);
          return s && s.status !== "available" && !s.heldByMe;
        });
        if (conflicted.length > 0) {
          conflicted.forEach(num => state.selectedSeats.delete(num));
          toast(`Live Sync: Seat #${conflicted.join(", #")} just reserved in another session.`, "info");
        }
        renderSeatMap();
        updatePricePreview();
      }
      if (state.loggedIn) {
        const st = await apiRequest("GET", `/api/state?eventId=${getActiveBookEventId()}`);
        if (st.state) hydrateFromServerState(st.state);
      }
    } catch { }
  }
}

function saveState() {
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify({ lightMode: state.lightMode }));
  } catch (err) {
    console.warn("Unable to save UI preference:", err);
  }
}

function loadState() {
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    if (!raw) return false;
    const saved = JSON.parse(raw);
    state.lightMode = Boolean(saved.lightMode);
    return true;
  } catch {
    return false;
  }
}

/* ─── Helpers & Offline SVG Artwork ──────────────────────── */
function escapeHtml(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function formatINR(amount) {
  return `₹${Number(amount || 0).toLocaleString("en-IN")}`;
}

let svgUidCounter = 1;
function getEventArtworkSvg(ev) {
  const uid = svgUidCounter++;
  const palettes = {
    "Technology": ["#081833", "#00d4ff", "#8b5cf6"],
    "AI and Machine Learning": ["#120c36", "#a855f7", "#00d4ff"],
    "Coding and Hackathons": ["#071c26", "#22d470", "#38bdf8"],
    "Music and Concerts": ["#1a0933", "#ec4899", "#00d4ff"],
    "Sports": ["#08211b", "#22d470", "#00d4ff"],
    "Workshops": ["#0a1a36", "#38bdf8", "#22d470"],
    "Business and Entrepreneurship": ["#1b152b", "#f59e0b", "#8b5cf6"],
    "Cultural Events": ["#24112b", "#f59e0b", "#ec4899"],
    "Education": ["#0b1b30", "#60a5fa", "#a855f7"],
  };
  const [bg, c1, c2] = palettes[ev.category] || ["#0a1830", "#00d4ff", "#8b5cf6"];
  const catShort = escapeHtml(ev.category.toUpperCase());
  const titleShort = escapeHtml(ev.name.slice(0, 26));
  return `
    <svg viewBox="0 0 480 220" preserveAspectRatio="xMidYMid slice" xmlns="http://www.w3.org/2000/svg">
      <defs>
        <linearGradient id="bg-${uid}-${ev.id}" x1="0%" y1="0%" x2="100%" y2="100%">
          <stop offset="0%" stop-color="${bg}"/>
          <stop offset="100%" stop-color="#070b13"/>
        </linearGradient>
        <radialGradient id="orb-${uid}-${ev.id}" cx="75%" cy="25%" r="60%">
          <stop offset="0%" stop-color="${c1}" stop-opacity="0.48"/>
          <stop offset="100%" stop-color="${c1}" stop-opacity="0"/>
        </radialGradient>
      </defs>
      <rect width="480" height="220" fill="url(#bg-${uid}-${ev.id})"/>
      <rect width="480" height="220" fill="url(#orb-${uid}-${ev.id})"/>
      <circle cx="88" cy="185" r="95" fill="${c2}" fill-opacity="0.16"/>
      <path d="M0 165 Q120 115 240 155 T480 125 L480 220 L0 220 Z" fill="${c1}" fill-opacity="0.12"/>
      <path d="M0 190 Q160 140 310 175 T480 150" stroke="${c1}" stroke-opacity="0.45" stroke-width="2" fill="none"/>
      <text x="24" y="180" fill="#ffffff" fill-opacity="0.13" font-family="Rajdhani, sans-serif" font-size="36" font-weight="700">${titleShort}</text>
      <text x="24" y="202" fill="${c1}" fill-opacity="0.55" font-family="Exo 2, sans-serif" font-size="11" font-weight="700" letter-spacing="2">${catShort}</text>
    </svg>`;
}

function logTrace(message, level = "info") {
  const stamp = new Date().toLocaleTimeString();
  state.traceLogs.unshift({ stamp, message, level });
  if (state.traceLogs.length > 40) state.traceLogs.pop();
}

/* ═══════════════════════════════════════════════════════════
   FEATURE 7: NOTIFICATION CENTER
   ═══════════════════════════════════════════════════════════ */
function pushNotification(title, message, type = "info") {
  state.notifications.unshift({
    id: Date.now() + Math.floor(Math.random() * 1000),
    title,
    message,
    type,
    time: new Date().toLocaleTimeString(),
    unread: true,
  });
  if (state.notifications.length > 30) state.notifications.pop();
  renderNotifications();
  saveState();
}

function renderNotifications() {
  const unread = state.notifications.filter(n => n.unread).length;
  ["homeNotifBadge", "mobileNotifBadge"].forEach(id => {
    const badge = document.getElementById(id);
    if (!badge) return;
    badge.textContent = unread;
    badge.classList.toggle("hidden", unread === 0);
  });
  const sideCount = document.getElementById("sidebarNotifCount");
  if (sideCount) sideCount.textContent = unread;
  const pill = document.getElementById("notifUnreadPill");
  if (pill) pill.textContent = `${unread} unread`;

  const list = document.getElementById("notifList");
  if (!list) return;
  if (!state.notifications.length) {
    list.innerHTML = '<p style="color:var(--text-muted);text-align:center;padding:24px;font-size:.85rem">No notifications yet.</p>';
    return;
  }
  list.innerHTML = state.notifications.map(n => `
    <div class="notif-item ${n.unread ? "unread" : ""}" onclick="markNotificationRead(${n.id})">
      <div class="notif-item-top">
        <strong style="color:var(--text-primary)">${escapeHtml(n.title)}</strong>
        <span>${escapeHtml(n.time)}</span>
      </div>
      <div class="notif-item-msg">${escapeHtml(n.message)}</div>
    </div>
  `).join("");
}

function toggleNotificationPanel(force) {
  const panel = document.getElementById("notifPanel");
  if (!panel) return;
  const show = typeof force === "boolean" ? force : panel.classList.contains("hidden");
  panel.classList.toggle("hidden", !show);
  if (show) renderNotifications();
}

function markNotificationRead(id) {
  if (state.serverConnected) {
    apiRequest("POST", `/api/notifications/${id}/read`).then(r => hydrateFromServerState(r.state)).catch(e => toast(e.message, "error"));
    return;
  }
  const n = state.notifications.find(x => x.id === id);
  if (n && n.unread) {
    n.unread = false;
    renderNotifications();
    saveState();
  }
}

function markAllNotificationsRead() {
  if (state.serverConnected) {
    apiRequest("POST", "/api/notifications/read-all").then(r => hydrateFromServerState(r.state)).catch(e => toast(e.message, "error"));
    return;
  }
  state.notifications.forEach(n => { n.unread = false; });
  renderNotifications();
  saveState();
}

function clearAllNotifications() {
  if (state.serverConnected) {
    apiRequest("DELETE", "/api/notifications").then(r => hydrateFromServerState(r.state)).catch(e => toast(e.message, "error"));
    return;
  }
  state.notifications = [];
  renderNotifications();
  saveState();
}

/* ═══════════════════════════════════════════════════════════
   FEATURE 2: WISHLIST / SAVED EVENTS
   ═══════════════════════════════════════════════════════════ */
function isWishlisted(eventId) {
  return state.wishlist.includes(eventId);
}

function toggleWishlist(eventId, e) {
  if (e && e.stopPropagation) e.stopPropagation();
  const ev = state.events.find(x => x.id === eventId);
  if (!ev) return;

  if (!state.loggedIn) {
    state.pendingAction = () => toggleWishlist(eventId);
    toast("Please sign in to save events to your wishlist", "info");
    openAuthModal("login");
    return;
  }

  apiRequest("POST", "/api/wishlist/toggle", { eventId })
    .then(r => {
      hydrateFromServerState(r.state);
      if (state.activeDetailId === eventId) updateDetailsWishlistBtn();
      toast(r.added ? `Saved "${ev.name}" to your wishlist` : `Removed "${ev.name}" from saved events`, r.added ? "success" : "info");
    })
    .catch(err => toast(err.message, "error"));
}

function openWishlistDrawer() {
  renderWishlistModal();
  document.getElementById("wishlistModal").classList.remove("hidden");
}

function closeWishlistDrawer() {
  document.getElementById("wishlistModal").classList.add("hidden");
}

function renderWishlistModal() {
  const savedEvents = state.events.filter(ev => state.wishlist.includes(ev.id));
  const homeCount = document.getElementById("homeWishlistCount");
  const navCount = document.getElementById("nav-wishlist-pill");
  const profCount = document.getElementById("p-wishlist");
  if (homeCount) homeCount.textContent = savedEvents.length;
  if (navCount) navCount.textContent = savedEvents.length;
  if (profCount) profCount.textContent = savedEvents.length;

  const modalBody = document.getElementById("wishlistModalBody");
  if (modalBody) {
    if (!savedEvents.length) {
      modalBody.innerHTML = '<div class="empty-state-box" style="padding:28px"><p>No saved events yet. Click the ♡ button on any event card to bookmark it.</p></div>';
    } else {
      modalBody.innerHTML = savedEvents.map(ev => `
        <div class="wish-row">
          <div>
            <strong>${escapeHtml(ev.name)}</strong>
            <div style="font-size:.78rem;color:var(--text-muted)">${escapeHtml(ev.category)} · ${escapeHtml(ev.date)} · ${escapeHtml(ev.venue)}</div>
          </div>
          <div style="display:flex;gap:6px;flex-shrink:0">
            <button class="btn btn-primary btn-sm" onclick="closeWishlistDrawer(); bookEventDirectly(${ev.id})">Book</button>
            <button class="btn btn-danger btn-sm" onclick="toggleWishlist(${ev.id})">Remove</button>
          </div>
        </div>
      `).join("");
    }
  }

  const wsGrid = document.getElementById("workspaceWishlistGrid");
  if (wsGrid) {
    if (!savedEvents.length) {
      wsGrid.innerHTML = '<div class="empty-state-box"><h3>Your Wishlist is Empty</h3><p>Explore events on the Home Portal and tap the heart icon to save events here.</p></div>';
    } else {
      wsGrid.innerHTML = savedEvents.map(ev => buildEventCardHtml(ev)).join("");
    }
  }
}

/* ═══════════════════════════════════════════════════════════
   HOME PAGE: HERO, FEATURED, EXPLORE, STATS
   ═══════════════════════════════════════════════════════════ */
function scrollToSection(id, e) {
  if (e && e.preventDefault) e.preventDefault();
  document.getElementById("homeNavLinks")?.classList.remove("open");
  const el = document.getElementById(id);
  if (el) el.scrollIntoView({ behavior: "smooth", block: "start" });
}

function toggleHomeMobileMenu() {
  document.getElementById("homeNavLinks")?.classList.toggle("open");
}

function syncHeroSearch() {
  const val = document.getElementById("heroSearchInput")?.value || "";
  document.getElementById("heroSearchClear")?.classList.toggle("hidden", !val);
  const exp = document.getElementById("exploreSearch");
  if (exp) exp.value = val;
  renderExploreEvents();
}

function clearHeroSearch() {
  const heroIn = document.getElementById("heroSearchInput");
  if (heroIn) heroIn.value = "";
  syncHeroSearch();
}

function runHeroSearch() {
  syncHeroSearch();
  scrollToSection("explore-events");
}

function filterHomeByCategory(category, e) {
  if (e && e.preventDefault) e.preventDefault();
  const sel = document.getElementById("exploreCategory");
  if (sel) sel.value = category;
  renderCategoryQuickGrid();
  renderExploreEvents();
  scrollToSection("explore-events");
}

function setExploreView(mode) {
  state.exploreView = mode;
  document.getElementById("viewGridBtn")?.classList.toggle("active", mode === "grid");
  document.getElementById("viewListBtn")?.classList.toggle("active", mode === "list");
  document.getElementById("exploreEventsGrid")?.classList.toggle("list-view", mode === "list");
}

function clearExploreSearch() {
  const el = document.getElementById("exploreSearch");
  if (el) el.value = "";
  const heroIn = document.getElementById("heroSearchInput");
  if (heroIn) heroIn.value = "";
  document.getElementById("heroSearchClear")?.classList.add("hidden");
  renderExploreEvents();
}

function resetExploreFilters() {
  clearExploreSearch();
  document.getElementById("exploreCategory").value = "all";
  if (document.getElementById("exploreLocation")) document.getElementById("exploreLocation").value = "all";
  document.getElementById("exploreDateFilter").value = "all";
  if (document.getElementById("explorePriceFilter")) document.getElementById("explorePriceFilter").value = "";
  if (document.getElementById("exploreAvailFilter")) document.getElementById("exploreAvailFilter").value = "all";
  document.getElementById("exploreSort").value = "upcoming";
  renderCategoryQuickGrid();
  fetchFilteredEvents();
}

function populateExploreLocations() {
  const sel = document.getElementById("exploreLocation");
  if (!sel) return;
  const cur = sel.value || "all";
  const cities = Array.from(new Set(state.events.map(e => e.location).filter(Boolean))).sort();
  sel.innerHTML = '<option value="all">All Cities</option>' +
    cities.map(c => `<option value="${escapeHtml(c)}">${escapeHtml(c)}</option>`).join("");
  if (cur === "all" || cities.includes(cur)) sel.value = cur;
}

let exploreFetchTimer = null;
function scheduleExploreFetch() {
  const q = document.getElementById("exploreSearch")?.value || "";
  document.getElementById("exploreClearBtn")?.classList.toggle("hidden", !q);
  clearTimeout(exploreFetchTimer);
  exploreFetchTimer = setTimeout(() => fetchFilteredEvents(), 160);
}

async function fetchFilteredEvents(silent = false) {
  if (!state.serverConnected) {
    renderExploreEvents();
    return;
  }
  const params = new URLSearchParams();
  const q = (document.getElementById("exploreSearch")?.value || "").trim();
  const cat = document.getElementById("exploreCategory")?.value || "all";
  const loc = document.getElementById("exploreLocation")?.value || "all";
  const dateP = document.getElementById("exploreDateFilter")?.value || "all";
  const maxP = document.getElementById("explorePriceFilter")?.value || "";
  const avail = document.getElementById("exploreAvailFilter")?.value || "all";
  const sort = document.getElementById("exploreSort")?.value || "upcoming";
  if (q) params.set("q", q);
  if (cat !== "all") params.set("category", cat);
  if (loc !== "all") params.set("location", loc);
  if (dateP !== "all") params.set("datePreset", dateP);
  if (maxP) params.set("maxPrice", maxP);
  if (avail !== "all") params.set("availability", avail);
  if (sort) params.set("sort", sort);

  const skel = document.getElementById("exploreLoadingSkeleton");
  const grid = document.getElementById("exploreEventsGrid");
  if (!silent && skel && grid) {
    skel.classList.remove("hidden");
    grid.classList.add("hidden");
  }
  try {
    const res = await apiRequest("GET", `/api/events?${params.toString()}`);
    state.filteredEvents = res.events || [];
    if (Array.isArray(res.recommendedEvents)) state.recommendedEvents = res.recommendedEvents;
    renderExploreEvents(state.filteredEvents);
  } catch {
    renderExploreEvents();
  } finally {
    if (skel && grid) {
      skel.classList.add("hidden");
      grid.classList.remove("hidden");
    }
  }
}

function renderCategoryQuickGrid() {
  const container = document.getElementById("categoryQuickGrid");
  if (!container) return;
  const activeCat = document.getElementById("exploreCategory")?.value || "all";

  container.innerHTML = CATEGORIES.map(cat => {
    const count = state.events.filter(e => e.category === cat.name).length;
    return `
      <div class="cat-tile ${activeCat === cat.name ? "active" : ""}" onclick="filterHomeByCategory('${escapeHtml(cat.name)}')">
        <div class="cat-tile-icon">${cat.icon}</div>
        <div class="cat-tile-name">${escapeHtml(cat.name)}</div>
        <div class="cat-tile-count">${count} event${count !== 1 ? "s" : ""}</div>
      </div>`;
  }).join("");
}

function getEventStatusClass(statusStr) {
  if (statusStr === "Sold Out") return "ev-status-soldout";
  if (statusStr === "Filling Fast") return "ev-status-fast";
  return "ev-status-available";
}

function buildEventCardHtml(ev, extraBadge = "") {
  const avail = getEventAvailableCount(ev);
  const saved = isWishlisted(ev.id);
  const statusStr = ev.eventStatus || (avail === 0 ? "Sold Out" : avail <= 10 ? "Filling Fast" : "Available");
  return `
    <article class="ev-card">
      <div class="ev-media">
        ${getEventArtworkSvg(ev)}
        <span class="ev-cat-float">${escapeHtml(ev.category)}</span>
        <span class="ev-status-pill ${getEventStatusClass(statusStr)}">${escapeHtml(statusStr)}</span>
        <button type="button" class="ev-wish-btn ${saved ? "saved" : ""}" onclick="toggleWishlist(${ev.id}, event)" title="${saved ? "Remove from Wishlist" : "Save to Wishlist"}">
          ${saved ? "♥" : "♡"}
        </button>
      </div>
      <div class="ev-body">
        ${extraBadge ? `<div class="ev-rec-tag">${escapeHtml(extraBadge)}</div>` : ""}
        <h3 class="ev-title">${escapeHtml(ev.name)}</h3>
        <div class="ev-meta">
          <span>📅 ${escapeHtml(ev.date)} · ${escapeHtml(ev.time)}</span>
          <span>📍 ${escapeHtml(ev.venue)}, ${escapeHtml(ev.location)}</span>
        </div>
        <div class="ev-price-row">
          <div class="ev-price">
            <span>Starting from</span>
            <strong>${formatINR(getEventPrice(ev, "General"))}</strong>
          </div>
          <span class="ev-seats-tag">${avail} seats open</span>
        </div>
        <div class="ev-actions">
          <button type="button" class="btn btn-ghost btn-sm" onclick="openEventDetails(${ev.id})">View Details</button>
          <button type="button" class="btn btn-primary btn-sm" onclick="bookEventDirectly(${ev.id})">${avail === 0 ? "Join Waitlist" : "Book Now"}</button>
        </div>
      </div>
    </article>`;
}

function renderTrendingEvents() {
  const grid = document.getElementById("trendingEventsGrid");
  if (!grid) return;
  const ranked = [...state.events]
    .sort((a, b) => (b.popularityScore || 0) - (a.popularityScore || 0) || (b.featured ? 1 : 0) - (a.featured ? 1 : 0) || a.id - b.id)
    .slice(0, 3);
  grid.innerHTML = ranked.map(ev => {
    const badge = ev.bookingsCount > 0 ? `🔥 ${ev.bookingsCount} booked` : "🔥 High Interest";
    return buildEventCardHtml(ev, badge);
  }).join("");
}

function renderFeaturedEvents() {
  const grid = document.getElementById("featuredEventsGrid");
  if (!grid) return;
  const featured = state.events.filter(e => e.featured).slice(0, 3);
  const list = featured.length ? featured : state.events.slice(0, 3);
  grid.innerHTML = list.map(ev => buildEventCardHtml(ev)).join("");
}

function renderRecommendedEvents() {
  const grid = document.getElementById("recommendedEventsGrid");
  if (!grid) return;
  const recs = (state.recommendedEvents && state.recommendedEvents.length)
    ? state.recommendedEvents.slice(0, 3)
    : state.events.slice(0, 3);
  grid.innerHTML = recs.map(ev => buildEventCardHtml(ev, ev.recommendReason || "Recommended for you")).join("");
}

function renderExploreEvents(serverFiltered = null) {
  const grid = document.getElementById("exploreEventsGrid");
  if (!grid) return;

  const query = (document.getElementById("exploreSearch")?.value || "").trim().toLowerCase();
  const category = document.getElementById("exploreCategory")?.value || "all";
  const loc = (document.getElementById("exploreLocation")?.value || "all").toLowerCase();
  const dateFilt = document.getElementById("exploreDateFilter")?.value || "all";
  const maxPriceRaw = document.getElementById("explorePriceFilter")?.value || "";
  const maxPrice = maxPriceRaw ? parseInt(maxPriceRaw, 10) : null;
  const availFilt = document.getElementById("exploreAvailFilter")?.value || "all";
  const sortMode = document.getElementById("exploreSort")?.value || "upcoming";

  document.getElementById("exploreClearBtn")?.classList.toggle("hidden", !query);

  let results = Array.isArray(serverFiltered) ? serverFiltered : state.events.filter(ev => {
    const matchesQuery = !query ||
      ev.name.toLowerCase().includes(query) ||
      ev.category.toLowerCase().includes(query) ||
      ev.venue.toLowerCase().includes(query) ||
      ev.location.toLowerCase().includes(query);
    const matchesCat = category === "all" || ev.category === category;
    const matchesLoc = loc === "all" || (ev.location || "").toLowerCase() === loc;
    const matchesDate = dateFilt === "all"
      || (dateFilt === "this-month" && ev.date.startsWith("2026-12"))
      || (dateFilt === "next-month" && ev.date.startsWith("2027-01"))
      || (dateFilt === "later" && ev.date >= "2027-02");
    const matchesPrice = maxPrice === null || getEventPrice(ev, "General") <= maxPrice;
    const avail = getEventAvailableCount(ev);
    const matchesAvail = availFilt === "all"
      || (availFilt === "available" && avail > 0)
      || (availFilt === "low" && avail >= 1 && avail <= 15)
      || (availFilt === "soldout" && avail === 0);
    return matchesQuery && matchesCat && matchesLoc && matchesDate && matchesPrice && matchesAvail;
  });

  if (!Array.isArray(serverFiltered)) {
    results = [...results];
    if (sortMode === "price_asc") results.sort((a, b) => a.price - b.price);
    else if (sortMode === "price_desc") results.sort((a, b) => b.price - a.price);
    else if (sortMode === "popularity") results.sort((a, b) => (b.popularityScore || 0) - (a.popularityScore || 0));
    else if (sortMode === "name") results.sort((a, b) => a.name.localeCompare(b.name));
    else results.sort((a, b) => a.date.localeCompare(b.date));
  }

  const countEl = document.getElementById("exploreResultCount");
  if (countEl) countEl.textContent = `Showing ${results.length} of ${state.events.length} events`;

  if (!results.length) {
    grid.innerHTML = `
      <div class="empty-state-box">
        <div style="font-size:2rem">🔍</div>
        <h3>No Matching Events Found</h3>
        <p>Try adjusting your search keywords, category, city, price, or date filters.</p>
        <button class="btn btn-primary btn-sm" style="margin-top:14px" onclick="resetExploreFilters()">Reset All Filters</button>
      </div>`;
    return;
  }

  grid.innerHTML = results.map(ev => buildEventCardHtml(ev)).join("");
}

function updateHomeMetrics() {
  const avail = state.events.reduce((sum, ev) => sum + getEventAvailableCount(ev), 0);

  const setTxt = (id, val) => { const el = document.getElementById(id); if (el) el.textContent = val; };
  setTxt("heroLiveEvents", state.events.length);
  setTxt("heroAvailSeats", avail);
  setTxt("heroWaitCount", state.waitQueue.length);
}

function renderAllEventSurfaces() {
  populateEventSelects();
  populateExploreLocations();
  renderCategoryQuickGrid();
  renderTrendingEvents();
  renderFeaturedEvents();
  renderRecommendedEvents();
  renderExploreEvents(state.filteredEvents || null);
  renderEventsShowcase();
  renderWishlistModal();
  updateHomeMetrics();
}

/* ═══════════════════════════════════════════════════════════
   FEATURE 1: EVENT DETAILS VIEW
   ═══════════════════════════════════════════════════════════ */
async function openEventDetails(eventId) {
  let ev = state.events.find(x => x.id === eventId);
  if (!ev) return;
  if (state.serverConnected) {
    try {
      const detail = await apiRequest("GET", `/api/events/${eventId}`);
      if (detail.event) ev = detail.event;
    } catch { }
  }
  state.activeDetailId = eventId;

  const avail = getEventAvailableCount(ev);
  const cap = ev.totalCapacity || TOTAL_SEATS;
  const statusStr = ev.eventStatus || (avail === 0 ? "Sold Out" : avail <= 10 ? "Filling Fast" : "Available");

  document.getElementById("edBanner").innerHTML = getEventArtworkSvg(ev);
  document.getElementById("edCategory").textContent = ev.category;
  const edStat = document.getElementById("edStatus");
  if (edStat) {
    edStat.textContent = statusStr;
    edStat.className = `badge ${statusStr === "Sold Out" ? "badge-danger" : statusStr === "Filling Fast" ? "badge-warning" : "badge-success"}`;
  }
  document.getElementById("edTitle").textContent = ev.name;
  document.getElementById("edDescription").textContent = ev.description;
  document.getElementById("edDateTime").textContent = `${ev.date} · ${ev.time}`;
  document.getElementById("edVenue").textContent = ev.venueAddress || `${ev.venue}, ${ev.location}`;
  const edOrg = document.getElementById("edOrganizer");
  if (edOrg) edOrg.textContent = `${ev.organizerName || "VenueVault Organizer"}${ev.organizerEmail ? ` (${ev.organizerEmail})` : ""}`;
  document.getElementById("edAvail").textContent = `${avail} / ${cap} seats free`;

  document.getElementById("edPriceGen").textContent = formatINR(getEventPrice(ev, "General"));
  document.getElementById("edPriceVip").textContent = formatINR(getEventPrice(ev, "VIP"));
  document.getElementById("edPricePre").textContent = formatINR(getEventPrice(ev, "Premium"));
  if (document.getElementById("edAvailGen")) document.getElementById("edAvailGen").textContent = `${ev.categories?.General?.available ?? "—"} free`;
  if (document.getElementById("edAvailVip")) document.getElementById("edAvailVip").textContent = `${ev.categories?.VIP?.available ?? "—"} free`;
  if (document.getElementById("edAvailPre")) document.getElementById("edAvailPre").textContent = `${ev.categories?.Premium?.available ?? "—"} free`;

  if (document.getElementById("edRules")) document.getElementById("edRules").textContent = ev.rulesText || "Valid ID and QR e-pass required at entry.";
  if (document.getElementById("edCancelPolicy")) document.getElementById("edCancelPolicy").textContent = ev.cancellationPolicy || "Free cancellation prior to check-in.";
  if (document.getElementById("edBookInst")) document.getElementById("edBookInst").textContent = ev.bookingInstructions || "Choose a category and select up to 10 seats.";

  const edBtn = document.getElementById("edBookBtn");
  edBtn.textContent = avail === 0 ? "Join Waitlist →" : "Book Tickets →";
  edBtn.onclick = () => {
    closeEventDetails();
    bookEventDirectly(ev.id);
  };

  updateDetailsWishlistBtn();

  const related = state.events.filter(x => x.id !== ev.id && (x.category === ev.category || true)).slice(0, 2);
  document.getElementById("edRelatedGrid").innerHTML = related.map(r => `
    <div class="ed-related-card" onclick="openEventDetails(${r.id})">
      <div style="font-size:.72rem;color:var(--accent-cyan)">${escapeHtml(r.category)}</div>
      <strong style="font-size:.94rem">${escapeHtml(r.name)}</strong>
      <div style="font-size:.76rem;color:var(--text-muted)">${escapeHtml(r.date)} · From ${formatINR(r.price)}</div>
    </div>
  `).join("");

  document.getElementById("eventDetailsModal").classList.remove("hidden");
}

function updateDetailsWishlistBtn() {
  const btn = document.getElementById("edWishlistBtn");
  if (!btn || !state.activeDetailId) return;
  const saved = isWishlisted(state.activeDetailId);
  btn.textContent = saved ? "♥ Saved" : "♡ Save";
}

function toggleWishlistFromDetails() {
  if (state.activeDetailId) toggleWishlist(state.activeDetailId);
}

function closeEventDetails() {
  document.getElementById("eventDetailsModal").classList.add("hidden");
}

/* ═══════════════════════════════════════════════════════════
   AUTH, HOME <-> WORKSPACE NAVIGATION
   ═══════════════════════════════════════════════════════════ */
function showAuthError(msg) {
  const box = document.getElementById("authErrorBox");
  if (!box) return;
  if (!msg) {
    box.textContent = "";
    box.classList.add("hidden");
  } else {
    box.textContent = msg;
    box.classList.remove("hidden");
  }
}

function switchAuthTab(mode = "login") {
  const isReg = mode === "register";
  document.getElementById("tabSignInBtn")?.classList.toggle("active", !isReg);
  document.getElementById("tabRegisterBtn")?.classList.toggle("active", isReg);
  document.getElementById("authLoginPane")?.classList.toggle("hidden", isReg);
  document.getElementById("authRegisterPane")?.classList.toggle("hidden", !isReg);
  const titleEl = document.getElementById("authModalTitle");
  if (titleEl) titleEl.textContent = isReg ? "Create VenueVault Account" : "Sign In to VenueVault";
  showAuthError("");
  if (isReg) document.getElementById("reg-first")?.focus();
  else document.getElementById("login-email")?.focus();
}

function toggleRegOrgField() {
  const role = document.getElementById("reg-role")?.value || "Customer";
  document.getElementById("regOrgGroup")?.classList.toggle("hidden", role !== "Organizer");
}

function openAuthModal(mode = "login") {
  switchAuthTab(mode);
  document.getElementById("authModal").classList.remove("hidden");
}

function closeAuthModal() {
  document.getElementById("authModal").classList.add("hidden");
  showAuthError("");
}

function enterWorkspace(targetPage = "dashboard") {
  if (!state.loggedIn || !state.currentUser) {
    openAuthModal("login");
    return;
  }
  closeAuthModal();
  document.getElementById("landing-screen").style.display = "none";
  document.getElementById("app-screen").classList.remove("hidden");

  applyRbacVisibility();
  syncProfileInputs();
  refreshAllViews();
  navigateTo(targetPage);
  window.scrollTo(0, 0);
}

function openWorkspacePage(page, e) {
  if (e && e.preventDefault) e.preventDefault();
  document.getElementById("homeNavLinks")?.classList.remove("open");
  if (!state.loggedIn) {
    state.pendingAction = () => enterWorkspace(page);
    toast("Please sign in to access your workspace", "info");
    openAuthModal("login");
    return;
  }
  enterWorkspace(page);
}

function returnToHome(scrollTarget) {
  toggleMobileSidebar(false);
  document.getElementById("app-screen").classList.add("hidden");
  document.getElementById("landing-screen").style.display = "";
  applyRbacVisibility();
  updateHomeMetrics();
  renderAllEventSurfaces();
  if (scrollTarget) scrollToSection(scrollTarget);
  else window.scrollTo(0, 0);
}

function bookEventDirectly(eventId) {
  if (!state.loggedIn) {
    state.pendingAction = () => bookEventDirectly(eventId);
    toast("Please sign in to reserve seats", "info");
    openAuthModal("login");
    return;
  }
  const ev = state.events.find(x => x.id === eventId);
  state.selectedEventId = eventId;
  enterWorkspace("book");
  if (ev) {
    const sel = document.getElementById("b-event");
    if (sel) sel.value = String(ev.id);
    onBookEventChange();
  }
}

async function doLogin() {
  const email = document.getElementById("login-email").value.trim();
  const password = document.getElementById("login-pass").value;
  showAuthError("");

  if (!email || !password) {
    showAuthError("Please enter your email and password.");
    return;
  }
  if (!/^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/.test(email)) {
    showAuthError("Please enter a valid email address.");
    return;
  }

  const btn = document.getElementById("loginSubmitBtn");
  if (btn) btn.disabled = true;
  try {
    const res = await apiRequest("POST", "/api/auth/login", { email, password });
    hydrateFromServerState(res.state);
    document.getElementById("login-pass").value = "";
    toast(`Welcome back, ${state.currentUser.name}`, "success");
    const pending = state.pendingAction;
    state.pendingAction = null;
    if (typeof pending === "function") pending();
    else enterWorkspace("dashboard");
  } catch (err) {
    showAuthError(err.message);
  } finally {
    if (btn) btn.disabled = false;
  }
}

async function doRegister() {
  const firstName = document.getElementById("reg-first")?.value.trim() || "";
  const lastName = document.getElementById("reg-last")?.value.trim() || "";
  const email = document.getElementById("reg-email")?.value.trim() || "";
  const role = document.getElementById("reg-role")?.value || "Customer";
  const organizationName = document.getElementById("reg-org")?.value.trim() || "";
  const password = document.getElementById("reg-pass")?.value || "";
  showAuthError("");

  if (!firstName) { showAuthError("First name is required."); return; }
  if (!/^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/.test(email)) { showAuthError("Please enter a valid email address."); return; }
  if (role === "Organizer" && !organizationName) { showAuthError("Organization name is required for Organizers."); return; }
  if (password.length < 8 || !/[A-Z]/.test(password) || !/[a-z]/.test(password) || !/[0-9]/.test(password)) {
    showAuthError("Password must be 8+ chars and include uppercase, lowercase, and a number.");
    return;
  }

  const btn = document.getElementById("registerSubmitBtn");
  if (btn) btn.disabled = true;
  try {
    const res = await apiRequest("POST", "/api/auth/register", {
      firstName, lastName, email, role, organizationName, password,
    });
    hydrateFromServerState(res.state);
    document.getElementById("reg-pass").value = "";
    toast(`Account created! Signed in as ${state.currentUser.name}`, "success");
    const pending = state.pendingAction;
    state.pendingAction = null;
    if (typeof pending === "function") pending();
    else enterWorkspace("dashboard");
  } catch (err) {
    showAuthError(err.message);
  } finally {
    if (btn) btn.disabled = false;
  }
}

async function doLogout() {
  try {
    if (state.serverConnected) await apiRequest("POST", "/api/auth/logout");
  } catch { /* ignore */ }

  state.loggedIn = false;
  state.currentUser = null;
  state.tickets = [];
  state.waitQueue = [];
  state.wishlist = [];
  state.notifications = [];
  state.activity = [];
  state.selectedSeats.clear();

  if (state.serverConnected) {
    try {
      const pub = await apiRequest("GET", "/api/public/events");
      if (Array.isArray(pub.events) && pub.events.length) state.events = pub.events;
    } catch { /* ignore */ }
  }

  document.getElementById("login-email").value = "";
  document.getElementById("login-pass").value = "";
  returnToHome();
  toast("Signed out securely", "info");
}

function updateSidebarUser() {
  const user = state.currentUser;
  const name = user?.name || "Visitor";
  const email = user?.email || "Not signed in";
  const role = user?.role || "Guest";
  const init = name.charAt(0).toUpperCase();
  document.getElementById("su-avatar").textContent = init;
  document.getElementById("su-name").textContent = name;
  document.getElementById("su-email").textContent = email;
  const suRole = document.getElementById("su-role");
  if (suRole) suRole.textContent = role;
  document.getElementById("profileAvatar").textContent = init;
  document.getElementById("profileName").textContent = name;
  document.getElementById("profileEmail").textContent = email;
  const pRole = document.getElementById("profileRoleBadge");
  if (pRole) pRole.textContent = role;
  const metaLine = document.getElementById("profileMetaLine");
  if (metaLine) {
    metaLine.textContent = [state.profile.city || "City not set", state.profile.phone].filter(Boolean).join(" · ");
  }
  if (state.profile.avatarTheme) {
    document.getElementById("profileAvatar").style.background = state.profile.avatarTheme;
    document.getElementById("su-avatar").style.background = state.profile.avatarTheme;
  }
}

function setAvatarTheme(gradient) {
  state.profile.avatarTheme = gradient;
  updateSidebarUser();
  if (state.serverConnected && state.loggedIn) {
    apiRequest("PUT", "/api/profile", {
      firstName: state.profile.first || state.currentUser?.firstName || "User",
      lastName: state.profile.last || "",
      phone: state.profile.phone || "",
      city: state.profile.city || "",
      bio: state.profile.bio || "",
      avatarTheme: gradient,
    }).catch(() => { });
  }
  toast("Avatar style updated!", "success");
}

function syncProfileInputs() {
  const p = state.profile;
  document.getElementById("pf-first").value = p.first || "";
  document.getElementById("pf-last").value = p.last || "";
  document.getElementById("pf-email").value = p.email || state.currentUser?.email || "";
  document.getElementById("pf-phone").value = p.phone || "";
  document.getElementById("pf-city").value = p.city || "";
  document.getElementById("pf-bio").value = p.bio || "";

  const name = state.currentUser?.name || "";
  const email = state.currentUser?.email || "";
  ["b-name", "q-name"].forEach(id => { const el = document.getElementById(id); if (el) el.value = name; });
  ["b-email", "q-email"].forEach(id => { const el = document.getElementById(id); if (el) el.value = email; });
}

/* ═══════════════════════════════════════════════════════════
   WORKSPACE NAVIGATION & THEME
   ═══════════════════════════════════════════════════════════ */
function navigateTo(page) {
  const role = state.currentUser?.role || "Guest";
  if (page.startsWith("org-") && role !== "Organizer" && role !== "Admin") {
    toast("Access denied: Organizer or Admin role required.", "error");
    page = "dashboard";
  }
  if (page.startsWith("admin-") && role !== "Admin") {
    toast("Access denied: Admin role required.", "error");
    page = "dashboard";
  }
  if (page !== "org-scanner" && typeof stopQrScanner === "function") {
    stopQrScanner();
  }

  document.querySelectorAll(".sidebar .nav-item[data-page]").forEach(n => {
    n.classList.toggle("active", n.dataset.page === page);
  });
  document.querySelectorAll(".page").forEach(p => p.classList.remove("active"));
  document.getElementById("page-" + page)?.classList.add("active");

  if (page === "book") {
    fetchEventSeats(getActiveBookEventId()).then(() => { renderSeatMap(); updatePricePreview(); });
  }
  if (page === "statistics") updateStats();
  if (page === "mytickets") renderTickets();
  if (page === "queue") renderQueue();
  if (page === "dashboard") updateDashboard();
  if (page === "wishlist") renderWishlistModal();
  if (page === "profile") { syncProfileInputs(); updateSidebarUser(); }
  if (typeof handlePhase3Navigation === "function") handlePhase3Navigation(page);
  if (typeof handlePhase4Navigation === "function") handlePhase4Navigation(page);

  window.scrollTo(0, 0);
  toggleMobileSidebar(false);
}

function toggleMobileSidebar(force) {
  const sidebar = document.getElementById("sidebar");
  const backdrop = document.getElementById("sidebarBackdrop");
  if (!sidebar || !backdrop) return;
  const open = typeof force === "boolean" ? force : !sidebar.classList.contains("open");
  sidebar.classList.toggle("open", open);
  backdrop.classList.toggle("hidden", !open);
}

function applyTheme(isLight) {
  state.lightMode = isLight;
  document.body.classList.toggle("light", isLight);
  ["themeToggle", "homeThemeToggle"].forEach(id => {
    const btn = document.getElementById(id);
    if (btn) btn.textContent = isLight ? "☀️" : "🌙";
  });
}

function toggleTheme() {
  applyTheme(!state.lightMode);
  saveState();
  if (state.serverConnected) {
    apiRequest("PATCH", "/api/preferences", { lightMode: state.lightMode }).catch(() => { });
  }
}

function getActiveBookEventId() {
  const selVal = parseInt(document.getElementById("b-event")?.value || "", 10);
  if (!Number.isNaN(selVal) && selVal > 0) return selVal;
  return state.selectedEventId || state.events[0]?.id || 1;
}

function getActiveBookEvent() {
  const id = getActiveBookEventId();
  return state.events.find(e => e.id === id) || state.events[0] || null;
}

function populateEventSelects() {
  const bSel = document.getElementById("b-event");
  const qSel = document.getElementById("q-event");
  const prevB = bSel?.value || String(state.selectedEventId || "");
  const prevQ = qSel?.value;

  if (bSel) {
    bSel.innerHTML = state.events.map(ev => `<option value="${ev.id}">${escapeHtml(ev.name)} (${escapeHtml(ev.date)})</option>`).join("");
    if (prevB && state.events.some(e => String(e.id) === String(prevB))) bSel.value = String(prevB);
    else if (state.events[0]) bSel.value = String(state.events[0].id);
  }
  if (qSel) {
    qSel.innerHTML = state.events.map(ev => `<option value="${ev.id}">${escapeHtml(ev.name)} (${escapeHtml(ev.date)})</option>`).join("");
    if (prevQ && state.events.some(e => String(e.id) === String(prevQ))) qSel.value = String(prevQ);
    else if (state.events[0]) qSel.value = String(state.events[0].id);
  }
  updateCategoryDropdownLabels();
  updateQueueRuleDisplay();
}

function updateCategoryDropdownLabels() {
  const ev = getActiveBookEvent();
  const bSeat = document.getElementById("b-seat");
  if (bSeat && ev) {
    const cur = bSeat.value || "General";
    bSeat.innerHTML = ["General", "VIP", "Premium"].map(c => {
      const avail = ev.categories?.[c]?.available ?? "—";
      return `<option value="${c}">${c} (${formatINR(getEventPrice(ev, c))} · ${avail} free)</option>`;
    }).join("");
    bSeat.value = cur;
  }
  const qEv = state.events.find(e => String(e.id) === String(document.getElementById("q-event")?.value)) || ev;
  const qSeat = document.getElementById("q-seat");
  if (qSeat && qEv) {
    const curQ = qSeat.value || "General";
    qSeat.innerHTML = ["General", "VIP", "Premium"].map(c =>
      `<option value="${c}">${c} (${formatINR(getEventPrice(qEv, c))})</option>`
    ).join("");
    qSeat.value = curQ;
  }
}

async function onBookEventChange() {
  const evId = getActiveBookEventId();
  state.selectedEventId = evId;
  state.selectedSeats.clear();
  const ev = getActiveBookEvent();
  const dt = document.getElementById("b-date");
  if (dt && ev) dt.value = ev.date;
  const ruleEl = document.getElementById("b-waitlist-rule");
  if (ruleEl && ev) {
    ruleEl.textContent = formatPriorityRuleLabel(ev.priorityRuleMode);
  }
  updateCategoryDropdownLabels();
  await fetchEventSeats(evId);
  renderSeatMap();
  updatePricePreview();
}

function formatPriorityRuleLabel(mode) {
  if (mode === "strict_fifo") return "Strict FIFO · Accessibility priority verified server-side";
  if (mode === "loyalty_first") return "Loyalty Rule · Returning attendees & verified accessibility";
  return "Organizer Tiers · Verified Member / VIP & Premium / Returning";
}

function refreshAllViews() {
  populateEventSelects();
  const ev = getActiveBookEvent();
  const dt = document.getElementById("b-date");
  if (dt && ev) dt.value = ev.date;
  const ruleEl = document.getElementById("b-waitlist-rule");
  if (ruleEl && ev) ruleEl.textContent = formatPriorityRuleLabel(ev.priorityRuleMode);

  updateSidebarUser();
  syncProfileInputs();
  renderAllEventSurfaces();
  renderSeatMap();
  updatePricePreview();
  renderTickets();
  renderQueue();
  renderNotifications();
  updateDashboard();
  updateStats();
}

/* ═══════════════════════════════════════════════════════════
   FEATURE 8: INTERACTIVE ARENA SEAT MAP (PER-EVENT)
   ═══════════════════════════════════════════════════════════ */
function renderSeatMap() {
  const map = document.getElementById("seatMapBook");
  if (!map) return;

  const ev = getActiveBookEvent();
  const evSeats = state.eventSeats[ev?.id] || [];
  const titleEl = document.getElementById("arena-event-title");
  if (titleEl && ev) titleEl.textContent = `${ev.name} · ${ev.venue}`;

  const activeCategory = document.getElementById("b-seat")?.value || "";
  const seatByNum = new Map(evSeats.map(s => [s.seatNumber, s]));

  Array.from(state.selectedSeats).forEach(s => {
    const info = seatByNum.get(s);
    if (!info || (info.status !== "available" && info.status !== "held_by_me")) state.selectedSeats.delete(s);
  });

  const rows = [
    { label: "A", start: 1, end: 10 },
    { label: "B", start: 11, end: 20 },
    { label: "C", start: 21, end: 30 },
    { label: "D", start: 31, end: 40 },
    { label: "E", start: 41, end: 50 },
  ];

  map.innerHTML = "";
  let availCount = 0;
  rows.forEach(row => {
    const rowEl = document.createElement("div");
    rowEl.className = "seat-row-line";

    const tag = document.createElement("span");
    tag.className = "seat-row-tag";
    tag.textContent = row.label;
    rowEl.appendChild(tag);

    for (let i = row.start; i <= row.end; i++) {
      const seatObj = seatByNum.get(i);
      const st = seatObj?.status || "available";
      const isBooked = st === "booked";
      const isHeldOther = st === "held_by_other";
      const isHeldMe = st === "held_by_me";
      const unavailable = isBooked || isHeldOther;
      if (st === "available" || isHeldMe) availCount++;

      const selected = state.selectedSeats.has(i);
      const tier = seatObj?.category || seatTierById(i);
      const price = seatObj?.price ?? getEventPrice(ev, tier);
      const tierMismatch = Boolean(activeCategory && tier !== activeCategory);
      const tierCls = tier === "Premium" ? "seat-premium" : tier === "VIP" ? "seat-vip" : "seat-general";

      const btn = document.createElement("button");
      btn.type = "button";
      btn.disabled = unavailable;
      btn.className = `seat-btn-full ${isBooked ? "seat-booked" : isHeldOther ? "seat-held-other" : tierCls} ${isHeldMe ? "seat-held-me" : ""} ${selected ? "seat-selected" : ""} ${(!unavailable && tierMismatch) ? "seat-dimmed" : ""}`;
      btn.textContent = i;
      btn.title = isBooked
        ? `Seat #${i} (${tier}) — Booked`
        : isHeldOther
          ? `Seat #${i} (${tier}) — Temporarily Held`
          : `Seat #${i} · ${tier} (${formatINR(price)})`;

      btn.addEventListener("mouseenter", () => {
        const tip = document.getElementById("seatHoverInfo");
        if (!tip) return;
        if (isBooked) {
          tip.textContent = seatObj?.isMine
            ? `Seat #${i} (${tier}) · Booked by you for ${ev?.name || "this event"}`
            : `Seat #${i} (${tier}) · Booked for ${ev?.name || "this event"}`;
        } else if (isHeldOther) {
          tip.textContent = `Seat #${i} (${tier}) · Temporarily held by another customer`;
        } else if (tierMismatch) {
          tip.textContent = `Row ${row.label} · Seat #${i} · ${tier} — Switch category filter to ${tier} to select`;
        } else {
          tip.textContent = `Row ${row.label} · Seat #${i} · ${tier} (${formatINR(price)}) — Click to ${selected ? "deselect" : "select"}`;
        }
      });

      if (!unavailable) btn.addEventListener("click", () => toggleSeatSelection(i, tier));
      rowEl.appendChild(btn);
    }
    map.appendChild(rowEl);
  });

  const el = document.getElementById("avail-summary");
  if (el) el.textContent = `${availCount} seat${availCount !== 1 ? "s" : ""} available`;
}

function toggleSeatSelection(seatId, tierOverride) {
  const ev = getActiveBookEvent();
  const seatObj = (state.eventSeats[ev?.id] || []).find(s => s.seatNumber === seatId);
  if (seatObj && seatObj.status !== "available" && seatObj.status !== "held_by_me") return;
  const tier = tierOverride || seatObj?.category || seatTierById(seatId);
  const currentCat = document.getElementById("b-seat")?.value || tier;

  if (state.selectedSeats.has(seatId)) {
    state.selectedSeats.delete(seatId);
  } else {
    if (tier !== currentCat) {
      toast(`Category filter active: switch Seat Category to ${tier} or pick only ${currentCat} seats.`, "error");
      return;
    }
    if (state.selectedSeats.size >= 10) { toast("Maximum 10 seats per booking", "error"); return; }
    state.selectedSeats.add(seatId);
  }

  if (state.selectedSeats.size > 0) {
    document.getElementById("b-qty").value = state.selectedSeats.size;
  }

  renderSeatMap();
  updatePricePreview();
}

function removeSelectedSeat(seatId) {
  state.selectedSeats.delete(seatId);
  if (state.selectedSeats.size > 0) document.getElementById("b-qty").value = state.selectedSeats.size;
  renderSeatMap();
  updatePricePreview();
}

function clearSelectedSeats() {
  state.selectedSeats.clear();
  if (state.serverConnected && state.loggedIn) {
    apiRequest("DELETE", `/api/events/${getActiveBookEventId()}/holds`).catch(() => { });
  }
  renderSeatMap();
  updatePricePreview();
}

function calcCheckoutPreview(subtotal) {
  const platformFee = Math.round(subtotal * 0.02);
  const taxAmount = Math.round(platformFee * 0.18);
  return { subtotal, platformFee, taxAmount, totalAmount: subtotal + platformFee + taxAmount };
}

function updatePricePreview() {
  const ev = getActiveBookEvent();
  const seatType = document.getElementById("b-seat")?.value || "General";
  const qty = Math.max(1, parseInt(document.getElementById("b-qty")?.value, 10) || 1);
  const evSeats = state.eventSeats[ev?.id] || [];
  const priceByNum = new Map(evSeats.map(s => [s.seatNumber, s.price]));

  let subtotal = 0;
  let breakdown = "";
  const picked = Array.from(state.selectedSeats).sort((a, b) => a - b);
  if (picked.length > 0) {
    subtotal = picked.reduce((sum, s) => sum + (priceByNum.get(s) ?? getEventPrice(ev, seatType)), 0);
    const prev = calcCheckoutPreview(subtotal);
    breakdown = `${picked.length} × ${seatType} (${formatINR(subtotal)} + ${formatINR(prev.platformFee + prev.taxAmount)} fee/GST)`;
  } else {
    const unit = getEventPrice(ev, seatType);
    subtotal = unit * qty;
    const prev = calcCheckoutPreview(subtotal);
    breakdown = `${qty} × ${seatType} (${formatINR(subtotal)} + ${formatINR(prev.platformFee + prev.taxAmount)} fee/GST)`;
  }

  const prev = calcCheckoutPreview(subtotal);
  const el = document.getElementById("price-val");
  const sub = document.getElementById("price-breakdown");
  const chipsEl = document.getElementById("selectedSeatsChips");
  if (el) el.textContent = formatINR(prev.totalAmount);
  if (sub) sub.textContent = breakdown;
  if (chipsEl) {
    chipsEl.innerHTML = picked.map(s => `<span class="seat-chip-rm" onclick="removeSelectedSeat(${s})" title="Remove seat #${s}">#${s} ✕</span>`).join("");
  }
}

/* ─── Intelligent Seat Recommendation & Holds & Checkout ─── */
function syncRecommendCategory() {
  const recCat = document.getElementById("rec-category")?.value;
  if (recCat && document.getElementById("b-seat")) {
    document.getElementById("b-seat").value = recCat;
    state.selectedSeats.clear();
    renderSeatMap();
    updatePricePreview();
  }
}

async function requestSeatRecommendation() {
  const eventId = getActiveBookEventId();
  const category = document.getElementById("rec-category")?.value || document.getElementById("b-seat")?.value || "General";
  const qty = Math.max(1, Math.min(10, parseInt(document.getElementById("rec-qty")?.value, 10) || 1));
  const maxBudget = document.getElementById("rec-budget")?.value || "";
  const preferAdjacent = Boolean(document.getElementById("rec-adjacent")?.checked);

  const box = document.getElementById("recResultBox");
  const btn = document.getElementById("btnRecommendSeats");
  if (btn) btn.disabled = true;
  try {
    const res = await apiRequest("POST", `/api/events/${eventId}/recommend-seats`, {
      category, qty, maxBudget, preferAdjacent,
    });
    state.lastRecommendation = res;
    if (!box) return;
    box.classList.remove("hidden");
    const seats = res.recommendedSeats || [];
    if (seats.length > 0) {
      box.innerHTML = `
        <div><strong>${res.exactMatch ? "✅ Best Match Found" : "ℹ️ Closest Alternative"}</strong></div>
        <div style="margin:4px 0 8px;color:var(--text-muted)">${escapeHtml(res.explanation)}</div>
        <div style="display:flex;gap:8px;flex-wrap:wrap">
          <button type="button" class="btn btn-primary btn-sm" onclick="applyRecommendedSeats()">Select Seat(s): ${seats.map(s => "#" + s).join(", ")}</button>
          <button type="button" class="btn btn-ghost btn-sm" onclick="dismissSeatRecommendation()">Dismiss</button>
        </div>`;
    } else {
      box.innerHTML = `
        <div><strong>⚠️ No Valid Match</strong></div>
        <div style="margin-top:4px;color:var(--text-muted)">${escapeHtml(res.explanation)}</div>
        <button type="button" class="btn btn-ghost btn-sm" style="margin-top:8px" onclick="dismissSeatRecommendation()">Close</button>`;
    }
  } catch (err) {
    toast(err.message, "error");
  } finally {
    if (btn) btn.disabled = false;
  }
}

function applyRecommendedSeats() {
  const rec = state.lastRecommendation;
  if (!rec || !Array.isArray(rec.recommendedSeats) || !rec.recommendedSeats.length) return;
  document.getElementById("b-seat").value = rec.category;
  state.selectedSeats = new Set(rec.recommendedSeats);
  document.getElementById("b-qty").value = rec.recommendedSeats.length;
  renderSeatMap();
  updatePricePreview();
  toast(`Applied recommended ${rec.category} seats: #${rec.recommendedSeats.join(", #")}`, "success");
}

function dismissSeatRecommendation() {
  document.getElementById("recResultBox")?.classList.add("hidden");
}

async function holdSelectedSeats() {
  if (!state.loggedIn) {
    toast("Please sign in to hold seats temporarily", "info");
    openAuthModal("login");
    return;
  }
  const eventId = getActiveBookEventId();
  const category = document.getElementById("b-seat")?.value || "General";
  const seatNumbers = Array.from(state.selectedSeats).sort((a, b) => a - b);
  if (seatNumbers.length === 0) {
    toast("Select seats on the arena map first to place a 5-minute hold", "info");
    return;
  }
  try {
    const res = await apiRequest("POST", `/api/events/${eventId}/holds`, { seatNumbers, category });
    state.eventSeats[eventId] = res.seats || [];
    syncActiveEventSeatSets();
    renderSeatMap();
    toast(`Temporarily held ${seatNumbers.length} seat(s) for 5 minutes!`, "success");
  } catch (err) {
    toast(err.message, "error");
  }
}

function openCheckoutModal() {
  if (!state.loggedIn) {
    toast("Please sign in to proceed to checkout", "error");
    openAuthModal("login");
    return;
  }
  const eventId = getActiveBookEventId();
  const ev = getActiveBookEvent();
  const category = document.getElementById("b-seat").value || "General";
  let qty = Math.max(1, parseInt(document.getElementById("b-qty").value, 10) || 1);
  const manualPicked = Array.from(state.selectedSeats).sort((a, b) => a - b);

  if (!eventId || !ev) { toast("Please select an event", "error"); return; }
  if (qty < 1 || qty > 10) { toast("Quantity must be between 1 and 10", "error"); return; }

  const evSeats = state.eventSeats[eventId] || [];
  if (manualPicked.length > 0) {
    const mismatch = manualPicked.filter(num => {
      const s = evSeats.find(x => x.seatNumber === num);
      return (s?.category || seatTierById(num)) !== category;
    });
    if (mismatch.length > 0) {
      toast(`Selected seat(s) #${mismatch.join(", #")} do not match category ${category}.`, "error");
      return;
    }
    qty = manualPicked.length;
  }

  const priceMap = new Map(evSeats.map(s => [s.seatNumber, s.price]));
  const subtotal = manualPicked.length > 0
    ? manualPicked.reduce((sum, s) => sum + (priceMap.get(s) ?? getEventPrice(ev, category)), 0)
    : getEventPrice(ev, category) * qty;
  const totals = calcCheckoutPreview(subtotal);

  document.getElementById("coEventTitle").textContent = ev.name;
  document.getElementById("coEventMeta").textContent = `${ev.date} · ${ev.venue}`;
  document.getElementById("coCustomer").textContent = `${state.currentUser?.name || ""} (${state.currentUser?.email || ""})`;
  document.getElementById("coCategory").textContent = category;
  document.getElementById("coQty").textContent = qty;
  document.getElementById("coSeats").textContent = manualPicked.length > 0 ? manualPicked.map(s => "#" + s).join(", ") : `Auto-assign next ${qty} free`;
  document.getElementById("coSubtotal").textContent = formatINR(totals.subtotal);
  document.getElementById("coFee").textContent = formatINR(totals.platformFee);
  document.getElementById("coTax").textContent = formatINR(totals.taxAmount);
  document.getElementById("coTotal").textContent = formatINR(totals.totalAmount);

  document.getElementById("checkoutModal").classList.remove("hidden");
}

function closeCheckoutModal() {
  document.getElementById("checkoutModal")?.classList.add("hidden");
}

async function confirmCheckoutBooking() {
  const btn = document.getElementById("btnConfirmCheckout");
  if (btn) btn.disabled = true;
  try {
    await bookTicket();
    closeCheckoutModal();
  } finally {
    if (btn) btn.disabled = false;
  }
}

/* ═══════════════════════════════════════════════════════════
   BOOK TICKET  (Transactional Per-Event & Category Validated)
   ═══════════════════════════════════════════════════════════ */
async function bookTicket() {
  if (!state.loggedIn) {
    toast("Please sign in to confirm your booking", "error");
    openAuthModal("login");
    return;
  }

  const eventId = getActiveBookEventId();
  const ev = getActiveBookEvent();
  const category = document.getElementById("b-seat").value || "General";
  let qty = Math.max(1, parseInt(document.getElementById("b-qty").value, 10) || 1);
  const accessibilityNeed = Boolean(document.getElementById("b-accessibility")?.checked);
  const manualPicked = Array.from(state.selectedSeats).sort((a, b) => a - b);

  if (!eventId || !ev) { toast("Please select an event", "error"); return; }
  if (qty < 1 || qty > 10) { toast("Quantity must be between 1 and 10", "error"); return; }

  if (manualPicked.length > 0) {
    const evSeats = state.eventSeats[eventId] || [];
    const mismatch = manualPicked.filter(num => {
      const s = evSeats.find(x => x.seatNumber === num);
      return (s?.category || seatTierById(num)) !== category;
    });
    if (mismatch.length > 0) {
      toast(`Selected seat(s) #${mismatch.join(", #")} do not match category ${category}.`, "error");
      return;
    }
    qty = manualPicked.length;
  }

  const idempotencyKey = `bk-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
  try {
    const res = await apiRequest("POST", "/api/bookings", {
      eventId,
      category,
      qty,
      manualSeats: manualPicked,
      autoWaitlist: true,
      accessibilityNeed,
      idempotencyKey,
    });
    state.selectedSeats.clear();
    hydrateFromServerState(res.state);
    if (res.waitlisted) {
      logTrace(`enqueue_wait(ev=${eventId}, "${category}", pri=${res.priority}) -> ${res.priorityReason}`, "warn");
      toast(`Insufficient ${category} seats for ${ev.name}. Added to priority waitlist (${res.priorityReason}).`, "info");
    } else {
      logTrace(`book_ticket(ev=${eventId}, "${category}", qty=${qty}) -> Booking #${res.bookingId}`, "success");
      document.getElementById("b-qty").value = "1";
      toast(`Booking ${res.bookingCode || "#" + res.bookingId} confirmed!`, "success");
      openPassModal(res.bookingId, true);
    }
  } catch (err) {
    toast(err.message, "error");
  }
}

/* ═══════════════════════════════════════════════════════════
   MY BOOKING HISTORY & CONFIRMATION / QR PASS
   ═══════════════════════════════════════════════════════════ */
function setTicketStatusFilter(status, btn) {
  state.ticketFilter = status;
  document.querySelectorAll("#ticketStatusFilter .filter-pill").forEach(p => p.classList.remove("active"));
  if (btn) btn.classList.add("active");
  filterTickets();
}

function renderTickets(filter = "") {
  const confirmed = state.tickets.filter(t => t.status === "Confirmed");
  const cancelled = state.tickets.filter(t => t.status === "Cancelled");
  const spend = confirmed.reduce((s, t) => s + (t.price || 0), 0);
  const todayStr = new Date().toISOString().slice(0, 10);

  const setTxt = (id, val) => { const el = document.getElementById(id); if (el) el.textContent = val; };
  setTxt("histTotalCount", state.tickets.length);
  setTxt("histConfirmedCount", confirmed.length);
  setTxt("histCancelledCount", cancelled.length);
  setTxt("histSpendTotal", formatINR(spend));

  const tbody = document.getElementById("ticketTable");
  if (!tbody) return;

  const q = filter.toLowerCase();
  const filtered = state.tickets.filter(t => {
    const isCompleted = t.status === "Confirmed" && t.date < todayStr;
    const isUpcoming = t.status === "Confirmed" && t.date >= todayStr;
    const statusMatch = state.ticketFilter === "all"
      || (state.ticketFilter === "upcoming" && isUpcoming)
      || (state.ticketFilter === "completed" && isCompleted)
      || (state.ticketFilter === t.status);
    const codeStr = (t.bookingCode || "#" + String(t.id).padStart(4, "0")).toLowerCase();
    const textMatch = !q ||
      t.name.toLowerCase().includes(q) ||
      t.event.toLowerCase().includes(q) ||
      t.status.toLowerCase().includes(q) ||
      t.seatNums.toLowerCase().includes(q) ||
      codeStr.includes(q);
    return statusMatch && textMatch;
  });

  if (!filtered.length) {
    tbody.innerHTML = '<tr><td colspan="8" style="color:var(--text-muted);text-align:center;padding:32px">No matching bookings found</td></tr>';
    return;
  }

  tbody.innerHTML = filtered.slice().reverse().map(t => {
    const refLabel = t.bookingCode || `#${String(t.id).padStart(4, "0")}`;
    const isCompleted = t.status === "Confirmed" && t.date < todayStr;
    const badgeCls = t.status === "Cancelled" ? "badge-danger" : isCompleted ? "badge-info" : "badge-success";
    const statusText = isCompleted ? "Completed" : t.status;
    return `
    <tr>
      <td><span class="badge badge-info">${escapeHtml(refLabel)}</span><div style="font-size:.7rem;color:var(--text-muted);margin-top:3px">${escapeHtml(t.bookedDate || "")}</div></td>
      <td><strong>${escapeHtml(t.name)}</strong><br><span style="font-size:.76rem;color:var(--text-muted)">${escapeHtml(t.email)}</span></td>
      <td>${escapeHtml(t.event)}<div style="font-size:.72rem;color:var(--text-muted)">${escapeHtml(t.venue || "")}</div></td>
      <td>${escapeHtml(t.date)}</td>
      <td><strong>${escapeHtml(t.seat)}</strong><br><span style="font-size:.75rem;color:var(--accent-cyan)">Seat ${escapeHtml(t.seatNums)}</span></td>
      <td><strong>${formatINR(t.price)}</strong><br><span style="font-size:.74rem;color:var(--text-muted)">${t.qty} seat${t.qty > 1 ? "s" : ""}</span></td>
      <td><span class="badge ${badgeCls}">${escapeHtml(statusText)}</span></td>
      <td>
        <div style="display:flex;gap:6px;flex-wrap:wrap">
          <button class="btn btn-ghost btn-sm" onclick="openBookingDetailModal(${t.id})">Details</button>
          ${t.status === "Confirmed" ? `<button class="btn btn-ghost btn-sm" onclick="openPassModal(${t.id}, false)">QR Pass</button>` : ""}
          ${t.status === "Confirmed" ? `<button class="btn btn-ghost btn-sm" onclick="downloadTicketPass(${t.id})">Download</button>` : ""}
          ${t.status === "Confirmed" ? `<button class="btn btn-danger btn-sm" onclick="cancelTicket(${t.id})">Cancel</button>` : ""}
        </div>
      </td>
    </tr>`;
  }).join("");
}

async function openBookingDetailModal(bookingId) {
  const body = document.getElementById("bookingDetailBody");
  if (!body) return;
  try {
    const res = await apiRequest("GET", `/api/bookings/${bookingId}`);
    const b = res.booking;
    body.innerHTML = `
      <div class="checkout-summary-box">
        <div class="mini-stat"><span>Booking Reference</span><strong>${escapeHtml(b.booking_code)}</strong></div>
        <div class="mini-stat"><span>Event</span><strong>${escapeHtml(b.event_title)}</strong></div>
        <div class="mini-stat"><span>Schedule</span><strong>${escapeHtml(b.event_date)} · ${escapeHtml(b.event_time)}</strong></div>
        <div class="mini-stat"><span>Venue</span><strong>${escapeHtml(b.venue_name)}, ${escapeHtml(b.location)}</strong></div>
        <div class="mini-stat"><span>Category &amp; Qty</span><strong>${escapeHtml(b.category)} × ${b.qty}</strong></div>
        <div class="mini-stat"><span>Seats</span><strong style="color:var(--accent-cyan)">${b.tickets.map(x => "#" + x.seat_number).join(", ")}</strong></div>
        <div class="mini-stat"><span>Payment Ref</span><strong>${escapeHtml(b.transaction_ref || "N/A")} (${escapeHtml(b.payment_status || b.status)})</strong></div>
        <div class="mini-stat"><span>Subtotal / Fee+GST</span><strong>${formatINR(b.subtotal_amount || b.total_amount)} + ${formatINR((b.fee_amount || 0) + (b.tax_amount || 0))}</strong></div>
        <div class="mini-stat"><span>Total Paid</span><strong style="color:var(--accent-green)">${formatINR(b.total_amount)}</strong></div>
      </div>
      <div style="font-size:.76rem;color:var(--text-muted);margin-bottom:12px">${escapeHtml(b.cancellation_policy || "")}</div>
      <div style="display:flex;justify-content:flex-end;gap:8px">
        ${b.status === "Confirmed" ? `<button class="btn btn-primary btn-sm" onclick="closeBookingDetailModal(); openPassModal(${b.id}, false)">View QR Pass</button>` : ""}
        <button class="btn btn-ghost btn-sm" onclick="closeBookingDetailModal()">Close</button>
      </div>`;
    document.getElementById("bookingDetailModal").classList.remove("hidden");
  } catch (err) {
    toast(err.message, "error");
  }
}

function closeBookingDetailModal() {
  document.getElementById("bookingDetailModal")?.classList.add("hidden");
}

function downloadTicketPass(bookingId) {
  const t = state.tickets.find(x => x.id === bookingId);
  if (!t) return;
  const content = [
    "=========================================",
    "       VENUEVAULT DIGITAL E-TICKET       ",
    "=========================================",
    `Booking Ref : ${t.bookingCode || "#" + t.id}`,
    `Event       : ${t.event}`,
    `Date & Time : ${t.date} ${t.time || ""}`,
    `Venue       : ${t.venue || ""}, ${t.location || ""}`,
    `Attendee    : ${t.name} (${t.email})`,
    `Category    : ${t.seat}`,
    `Seats (${t.qty})  : ${t.seatNums}`,
    `Total Paid  : INR ${t.price}`,
    `Status      : ${t.tickets?.[0]?.displayStatus || t.status}`,
    `Ticket ID   : ${t.tickets?.[0]?.ticketCode || t.bookingCode || t.id}`,
    `QR Payload  : ${t.tickets?.[0]?.qrPayload || t.tickets?.[0]?.ticketCode || t.id}`,
    "=========================================",
  ].join("\n");
  const blob = new Blob([content], { type: "text/plain;charset=utf-8" });
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = `VenueVault-Ticket-${t.bookingCode || t.id}.txt`;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
}

function filterTickets() {
  renderTickets(document.getElementById("searchTickets")?.value || "");
}

function generateQrSvg(seedText) {
  if (window.VenueVaultQR && typeof window.VenueVaultQR.renderQrSvg === "function") {
    return window.VenueVaultQR.renderQrSvg(seedText);
  }
  return "";
}

let activePassBooking = null;
let activePassTicketIdx = 0;

function renderActivePassTicket(idx = 0) {
  const t = activePassBooking;
  if (!t) return;
  const tickets = Array.isArray(t.tickets) && t.tickets.length ? t.tickets : [];
  activePassTicketIdx = Math.max(0, Math.min(idx, Math.max(0, tickets.length - 1)));
  const tk = tickets[activePassTicketIdx];
  const code = t.bookingCode || `#${String(t.id).padStart(4, "0")}`;
  const ticketCode = tk?.ticketCode || `VV-${String(t.id).padStart(4, "0")}`;
  const qrPayload = tk?.qrPayload || ticketCode;
  const dispStatus = tk?.displayStatus || (t.status === "Cancelled" ? "Cancelled" : "Valid");

  const statusBadge = document.getElementById("passStatusBadge");
  if (statusBadge) {
    statusBadge.textContent = dispStatus;
    statusBadge.className = "badge " + (
      dispStatus === "Valid" ? "badge-success" :
        dispStatus === "Used" ? "badge-info" :
          dispStatus === "Cancelled" ? "badge-danger" : "badge-warning"
    );
  }

  document.getElementById("passEvent").textContent = t.event;
  document.getElementById("passIdBadge").textContent = code;
  document.getElementById("passName").textContent = t.name;
  document.getElementById("passDate").textContent = `${t.date} · ${t.time || ""}`.trim();
  const passVenueEl = document.getElementById("passVenue");
  if (passVenueEl) passVenueEl.textContent = `${t.venue || ""}${t.location ? ", " + t.location : ""}`;
  document.getElementById("passTier").textContent = tk?.category || t.seat;
  document.getElementById("passSeats").textContent = tk ? `#${tk.seatNumber} (of ${t.seatNums})` : t.seatNums;
  document.getElementById("passPrice").textContent = formatINR(t.price);
  document.getElementById("passToken").textContent = `${ticketCode} · ${code}`;
  document.getElementById("passEmail").textContent = t.email;
  document.getElementById("passQty").textContent = `${t.qty} Seat${t.qty > 1 ? "s" : ""} Booked`;
  document.getElementById("passQrBox").innerHTML = generateQrSvg(qrPayload);

  const tabsEl = document.getElementById("passSeatTabs");
  if (tabsEl) {
    if (tickets.length > 1) {
      tabsEl.classList.remove("hidden");
      tabsEl.innerHTML = tickets.map((item, i) => `
        <button type="button" class="pass-seat-tab ${i === activePassTicketIdx ? "active" : ""}"
          onclick="renderActivePassTicket(${i})">Seat #${item.seatNumber}</button>
      `).join("");
    } else {
      tabsEl.classList.add("hidden");
      tabsEl.innerHTML = "";
    }
  }
}

function openPassModal(ticketId, isFreshConfirmation = false) {
  const t = state.tickets.find(x => x.id === ticketId);
  if (!t) return;
  activePassBooking = t;
  document.getElementById("bookingSuccessBanner")?.classList.toggle("hidden", !isFreshConfirmation);
  renderActivePassTicket(0);
  document.getElementById("ticketPassModal").classList.remove("hidden");
}

function downloadActiveTicketPng() {
  const t = activePassBooking;
  if (!t || !window.VenueVaultQR) return;
  const tk = (t.tickets && t.tickets[activePassTicketIdx]) || {};
  const ticketCode = tk.ticketCode || t.bookingCode || `VV-${t.id}`;
  const qrPayload = tk.qrPayload || ticketCode;
  const dispStatus = tk.displayStatus || (t.status === "Cancelled" ? "Cancelled" : "Valid");

  const canvas = document.createElement("canvas");
  canvas.width = 900;
  canvas.height = 420;
  const ctx = canvas.getContext("2d");

  ctx.fillStyle = "#0b1120";
  ctx.fillRect(0, 0, 900, 420);
  ctx.strokeStyle = "#22d3ee";
  ctx.lineWidth = 3;
  ctx.strokeRect(14, 14, 872, 392);

  ctx.fillStyle = "#22d3ee";
  ctx.font = "bold 14px sans-serif";
  ctx.fillText("VENUEVAULT · VERIFIED DIGITAL E-PASS", 40, 52);

  ctx.fillStyle = "#f8fafc";
  ctx.font = "bold 28px sans-serif";
  ctx.fillText(String(t.event).slice(0, 40), 40, 92);

  ctx.fillStyle = "#94a3b8";
  ctx.font = "16px sans-serif";
  ctx.fillText(`Attendee: ${t.name}`, 40, 140);
  ctx.fillText(`Date & Time: ${t.date} ${t.time || ""}`, 40, 172);
  ctx.fillText(`Venue: ${t.venue || ""}, ${t.location || ""}`, 40, 204);
  ctx.fillText(`Category: ${tk.category || t.seat}   |   Seat: #${tk.seatNumber || t.seatNums}`, 40, 236);
  ctx.fillText(`Booking Ref: ${t.bookingCode || "#" + t.id}   |   Ticket ID: ${ticketCode}`, 40, 268);
  ctx.fillText(`Status: ${dispStatus}   |   Seats Booked: ${t.qty}`, 40, 300);

  ctx.fillStyle = "#10b981";
  ctx.font = "bold 18px sans-serif";
  ctx.fillText(`Simulated Total: INR ${t.price}`, 40, 348);

  window.VenueVaultQR.drawQrToCanvas(ctx, qrPayload, 635, 75, 220, "#070b13", "#ffffff");
  ctx.fillStyle = "#cbd5e1";
  ctx.font = "bold 13px monospace";
  ctx.fillText(ticketCode, 675, 322);

  const a = document.createElement("a");
  a.href = canvas.toDataURL("image/png");
  a.download = `VenueVault-${ticketCode}.png`;
  a.click();
}

function closePassModal() {
  document.getElementById("ticketPassModal").classList.add("hidden");
}

function viewTicketsFromModal() {
  closePassModal();
  navigateTo("mytickets");
}

function printPass() { window.print(); }

/* ─── Cancel Ticket (Mirrors cancel_ticket() in C) ────────── */
let cancelId = null;

function cancelTicket(id) {
  const t = state.tickets.find(x => x.id === id);
  if (!t) return;
  cancelId = id;
  document.getElementById("cancelInfo").textContent =
    `#${String(t.id).padStart(4, "0")} · "${t.event}" — ${t.name} (Seat ${t.seatNums})`;
  document.getElementById("cancelModal").classList.remove("hidden");
}

function confirmCancel() {
  const targetId = cancelId;
  closeModal();
  if (!targetId) return;
  apiRequest("POST", `/api/bookings/${targetId}/cancel`)
    .then(res => {
      logTrace(`cancel_ticket(#${targetId}) -> SQLite transaction committed`, "warn");
      hydrateFromServerState(res.state);
      toast(`Booking #${String(targetId).padStart(4, "0")} cancelled. Seat(s) released.`, "info");
      (res.promoted || []).forEach(p => {
        toast(`🔔 ${p.name} promoted from ${p.category} waitlist (Seat ${p.seats})!`, "success");
      });
    })
    .catch(err => toast(err.message, "error"));
}

function closeModal() {
  document.getElementById("cancelModal").classList.add("hidden");
  cancelId = null;
}

/* ═══════════════════════════════════════════════════════════
   FEATURE 6: EVENT+CATEGORY PRIORITY WAITING LIST
   ═══════════════════════════════════════════════════════════ */
function updateQueueRuleDisplay() {
  const evId = parseInt(document.getElementById("q-event")?.value || "", 10);
  const ev = state.events.find(e => e.id === evId) || state.events[0];
  const ruleEl = document.getElementById("q-rule-info");
  if (ruleEl && ev) {
    ruleEl.textContent = formatPriorityRuleLabel(ev.priorityRuleMode);
  }
}

function joinQueue(e) {
  if (e && e.preventDefault) e.preventDefault();
  if (!state.loggedIn) {
    toast("Please sign in to join a waitlist", "error");
    openAuthModal("login");
    return;
  }
  const eventId = parseInt(document.getElementById("q-event")?.value || "", 10);
  const category = document.getElementById("q-seat")?.value || "General";
  const qty = Math.max(1, parseInt(document.getElementById("q-qty")?.value, 10) || 1);
  const accessibilityNeed = Boolean(document.getElementById("q-accessibility")?.checked);
  const ev = state.events.find(x => x.id === eventId);

  if (!eventId || !ev) { toast("Please select an event", "error"); return; }

  apiRequest("POST", "/api/waitlist", {
    eventId, category, qty, accessibilityNeed,
  })
    .then(res => {
      hydrateFromServerState(res.state);
      logTrace(`enqueue_wait(ev=${eventId}, "${category}", pri=${res.priority}) -> ${res.priorityReason}`, "warn");
      toast(`Joined ${ev.name} (${category}) waitlist · ${res.priorityReason}`, "success");
    })
    .catch(err => toast(err.message, "error"));
}

function leaveQueue(id) {
  apiRequest("DELETE", `/api/waitlist/${id}`)
    .then(res => {
      hydrateFromServerState(res.state);
      logTrace(`remove_from_wait(id=${id}) -> SQLite`, "muted");
      toast("Removed from waiting list", "info");
    })
    .catch(err => toast(err.message, "error"));
}

function processQueueManual() {
  apiRequest("POST", "/api/waitlist/promote", {})
    .then(res => {
      hydrateFromServerState(res.state);
      if (!res.promoted || res.promoted.length === 0) {
        toast("No eligible waitlist requests can be fulfilled right now.", "info");
        return;
      }
      res.promoted.forEach(p => {
        toast(`🔔 ${p.name} promoted to ${p.event} (${p.category} Seat ${p.seats})!`, "success");
      });
    })
    .catch(err => toast(err.message, "error"));
}

function renderQueue() {
  const list = document.getElementById("queueList");
  const nextLabel = document.getElementById("queueNextLabel");
  if (nextLabel) nextLabel.textContent = `Waiting: ${state.waitQueue.length}`;
  if (!list) return;

  if (!state.waitQueue.length) {
    list.innerHTML = '<p style="color:var(--text-muted);text-align:center;padding:32px">No active waitlist entries</p>';
    return;
  }
  const priLabel = p => p === PRIORITY.URGENT ? "Urgent" : p === PRIORITY.HIGH ? "High" : "Normal";
  const priClass = p => p === PRIORITY.URGENT ? "badge-danger" : p === PRIORITY.HIGH ? "badge-warning" : "badge-info";

  list.innerHTML = state.waitQueue.map(q => `
    <div class="queue-item">
      <div style="display:flex;align-items:center;gap:12px">
        <div class="queue-pos">#${q.queuePosition || 1}</div>
        <div>
          <div style="font-weight:600">${escapeHtml(q.name)} <span style="color:var(--text-muted);font-weight:400">(${q.qty} × ${escapeHtml(q.seat)})</span></div>
          <div style="font-size:.77rem;color:var(--text-muted)">${escapeHtml(q.event)} · ${escapeHtml(q.priorityReason || "Organizer FIFO")}</div>
          <div style="font-size:.73rem;color:var(--accent-cyan);margin-top:2px">Queue Slot #${q.queuePosition || 1} in (${escapeHtml(q.event)} · ${escapeHtml(q.seat)}) · ${escapeHtml(q.time)}</div>
        </div>
      </div>
      <div style="display:flex;align-items:center;gap:8px">
        <span class="badge ${priClass(q.priority)}">${priLabel(q.priority)}</span>
        <button class="btn btn-danger btn-sm" onclick="leaveQueue(${q.id})">Leave</button>
      </div>
    </div>
  `).join("");
}

/* ═══════════════════════════════════════════════════════════
   FEATURE 9: PROFILE ENHANCEMENT
   ═══════════════════════════════════════════════════════════ */
function saveProfile() {
  const payload = {
    firstName: document.getElementById("pf-first").value.trim(),
    lastName: document.getElementById("pf-last").value.trim(),
    phone: document.getElementById("pf-phone").value.trim(),
    city: document.getElementById("pf-city").value.trim(),
    bio: document.getElementById("pf-bio").value.trim(),
    avatarTheme: state.profile.avatarTheme || "",
  };
  if (!payload.firstName) { toast("First name cannot be empty", "error"); return; }

  apiRequest("PUT", "/api/profile", payload)
    .then(res => {
      hydrateFromServerState(res.state);
      toast("Profile saved to SQLite!", "success");
    })
    .catch(err => toast(err.message, "error"));
}

/* ═══════════════════════════════════════════════════════════
   DASHBOARD & ANALYTICS
   ═══════════════════════════════════════════════════════════ */
function renderEventsShowcase() {
  const container = document.getElementById("eventsShowcase");
  if (!container) return;

  const counts = {};
  state.tickets.filter(t => t.status === "Confirmed")
    .forEach(t => { counts[t.event] = (counts[t.event] || 0) + t.qty; });

  container.innerHTML = state.events.map(ev => `
    <div class="event-card" onclick="bookEventDirectly(${ev.id})">
      <div class="event-card-top">
        <span class="badge badge-info">${escapeHtml(ev.category)}</span>
        <span>${escapeHtml(ev.date)}</span>
      </div>
      <div class="event-card-title">${escapeHtml(ev.name)}</div>
      <div style="font-size:.77rem;color:var(--text-muted)">${escapeHtml(ev.venue)} · ${counts[ev.name] || 0} booked</div>
      <div class="event-card-foot">
        <span>From ${formatINR(ev.price)}</span>
        <span>Book →</span>
      </div>
    </div>
  `).join("");
}

function updateDashboard() {
  const ev = getActiveBookEvent();
  const totalAvailAll = state.events.reduce((s, e) => s + getEventAvailableCount(e), 0);
  const totalCapAll = state.events.reduce((s, e) => s + (e.totalCapacity || TOTAL_SEATS), 0) || TOTAL_SEATS;
  const totalBookedAll = Math.max(0, totalCapAll - totalAvailAll);
  const evAvail = ev ? getEventAvailableCount(ev) : state.availableSeats.length;
  const evCap = ev?.totalCapacity || TOTAL_SEATS;
  const evBooked = Math.max(0, evCap - evAvail);

  const confirmedTickets = state.tickets.filter(t => t.status === "Confirmed");
  const cancelledTickets = state.tickets.filter(t => t.status === "Cancelled");
  const revenue = confirmedTickets.reduce((sum, t) => sum + (t.price || 0), 0);
  const pct = evCap ? Math.round((evBooked / evCap) * 100) : 0;
  const el = id => document.getElementById(id);

  el("d-available").textContent = totalAvailAll;
  el("d-booked").textContent = totalBookedAll;
  el("d-waiting").textContent = state.waitQueue.length;
  el("d-users").textContent = new Set(state.tickets.map(t => t.email)).size;
  el("p-booked").textContent = confirmedTickets.length;
  el("p-cancelled").textContent = cancelledTickets.length;
  el("p-queue").textContent = state.waitQueue.length;
  el("p-spent").textContent = formatINR(revenue);

  el("d-avail-foot").textContent = `${Math.round((totalAvailAll / totalCapAll) * 100)}% capacity across ${state.events.length} events`;
  el("d-revenue-foot").textContent = `Spend/Revenue: ${formatINR(revenue)}`;
  const front = queuePeek(state.waitQueue);
  el("d-next-wait").textContent = front ? `Next: ${front.name} (${front.seat})` : "Queue is clear";
  el("d-tickets-foot").textContent = `${confirmedTickets.length} confirmed booking${confirmedTickets.length !== 1 ? "s" : ""}`;

  el("nav-avail-pill").textContent = totalAvailAll;
  el("nav-tickets-pill").textContent = confirmedTickets.length;
  el("nav-queue-pill").textContent = state.waitQueue.length;
  if (el("mobileAvailPill")) el("mobileAvailPill").textContent = `${totalAvailAll} free`;

  const circ = 2 * Math.PI * 64;
  const fill = el("dashGaugeFill");
  if (fill) fill.style.strokeDashoffset = circ * (1 - pct / 100);
  el("dashGaugePct").textContent = `${pct}%`;
  el("dashNextSeat").textContent = state.availableSeats.length ? `#${state.availableSeats[0]}` : "FULL";
  el("dashFrontWait").textContent = front ? `${front.name} (${front.qty})` : "None";
  el("dashRevenue").textContent = formatINR(revenue);

  renderActivityLog();
}

function addActivity(action, user, event, details = "") {
  state.activity.unshift({ action, user, event, details, time: new Date().toLocaleTimeString() });
  if (state.activity.length > 25) state.activity.pop();
  renderActivityLog();
}

function renderActivityLog() {
  const tbody = document.getElementById("activityLog");
  if (!tbody) return;
  if (!state.activity.length) {
    tbody.innerHTML = '<tr><td colspan="5" style="color:var(--text-muted);text-align:center;padding:32px">No activity yet — book a ticket or join a waitlist to get started.</td></tr>';
    return;
  }
  tbody.innerHTML = state.activity.slice(0, 10).map(a => {
    const cls = a.action.includes("Cancelled") ? "badge-danger"
      : a.action.includes("Queued") ? "badge-warning"
        : "badge-success";
    return `<tr>
      <td><span class="badge ${cls}">${escapeHtml(a.action)}</span></td>
      <td>${escapeHtml(a.user)}</td>
      <td>${escapeHtml(a.event)}</td>
      <td style="color:var(--text-muted);font-size:.82rem">${escapeHtml(a.details || "—")}</td>
      <td>${escapeHtml(a.time)}</td>
    </tr>`;
  }).join("");
}

function updateStats() {
  const counts = {};
  const confirmed = state.tickets.filter(t => t.status === "Confirmed");
  confirmed.forEach(t => { counts[t.event] = (counts[t.event] || 0) + t.qty; });

  const barsContainer = document.getElementById("eventBarsContainer");
  const barColors = ["#00d4ff", "#a855f7", "#f59e0b", "#ec4899", "#22d470", "#38bdf8"];
  if (barsContainer) {
    const max = Math.max(...state.events.map(e => counts[e.name] || 0), 1);
    barsContainer.innerHTML = state.events.map((ev, idx) => {
      const val = counts[ev.name] || 0;
      const pct = (val / max) * 100;
      return `
        <div class="stat-bar-wrap">
          <div class="stat-bar-label"><span>${escapeHtml(ev.name)}</span><span>${val}</span></div>
          <div class="stat-bar-bg"><div class="stat-bar-fill" style="width:${pct}%;background:${barColors[idx % barColors.length]}"></div></div>
        </div>`;
    }).join("");
  }

  const totalCap = state.events.reduce((s, e) => s + (e.totalCapacity || TOTAL_SEATS), 0) || TOTAL_SEATS;
  const totalAvail = state.events.reduce((s, e) => s + getEventAvailableCount(e), 0);
  const booked = confirmed.reduce((s, t) => s + (t.qty || 0), 0);
  const revenue = confirmed.reduce((s, t) => s + (t.price || 0), 0);
  const el = id => document.getElementById(id);

  el("s-booked").textContent = booked;
  el("s-avail").textContent = totalAvail;
  el("s-wait").textContent = state.waitQueue.length;
  el("s-rate").textContent = Math.round(((totalCap - totalAvail) / totalCap) * 100) + "%";
  el("s-cancel").textContent = state.tickets.filter(t => t.status === "Cancelled").length;
  el("s-revenue").textContent = formatINR(revenue);

  const seatTypes = { General: 0, VIP: 0, Premium: 0 };
  confirmed.forEach(t => {
    const cat = t.category || t.seat || "General";
    if (seatTypes[cat] !== undefined) seatTypes[cat] += (t.qty || 1);
  });

  el("st-general").textContent = seatTypes.General;
  el("st-vip").textContent = seatTypes.VIP;
  el("st-premium").textContent = seatTypes.Premium;

  const totalSeats = seatTypes.General + seatTypes.VIP + seatTypes.Premium;
  el("st-total").textContent = totalSeats;

  const C = 2 * Math.PI * 52;
  const genLen = totalSeats ? (seatTypes.General / totalSeats) * C : 0;
  const vipLen = totalSeats ? (seatTypes.VIP / totalSeats) * C : 0;
  const preLen = totalSeats ? (seatTypes.Premium / totalSeats) * C : 0;

  const segGen = el("seg-general");
  const segVip = el("seg-vip");
  const segPre = el("seg-premium");
  if (segGen && segVip && segPre) {
    segGen.style.strokeDasharray = `${genLen} ${C}`;
    segGen.style.strokeDashoffset = "0";
    segVip.style.strokeDasharray = `${vipLen} ${C}`;
    segVip.style.strokeDashoffset = `${-genLen}`;
    segPre.style.strokeDasharray = `${preLen} ${C}`;
    segPre.style.strokeDashoffset = `${-(genLen + vipLen)}`;
  }
}

/* ─── Toast ──────────────────────────────────────────────── */
function toast(msg, type = "info") {
  const container = document.getElementById("toastContainer");
  if (!container) return;
  const el = document.createElement("div");
  el.className = `toast ${type}`;
  const icon = type === "success" ? "✅" : type === "error" ? "❌" : "ℹ️";
  el.innerHTML = `<span>${icon}</span><span>${escapeHtml(msg)}</span>`;
  container.appendChild(el);
  setTimeout(() => {
    el.style.animation = "slideIn .3s ease reverse";
    setTimeout(() => el.remove(), 280);
  }, 3600);
}

/* ═══════════════════════════════════════════════════════════
   SCROLL REVEAL & BOOTSTRAP
   ═══════════════════════════════════════════════════════════ */
function initScrollReveal() {
  const items = document.querySelectorAll(".reveal");
  if (typeof IntersectionObserver === "undefined") {
    items.forEach(el => el.classList.add("revealed"));
    return;
  }
  const obs = new IntersectionObserver(entries => {
    entries.forEach(entry => {
      if (entry.isIntersecting) {
        entry.target.classList.add("revealed");
        obs.unobserve(entry.target);
      }
    });
  }, { threshold: 0.08 });
  items.forEach(el => obs.observe(el));
}

document.addEventListener("DOMContentLoaded", () => {
  loadState();
  applyTheme(state.lightMode);
  initScrollReveal();

  const bDate = document.getElementById("b-date");
  if (bDate && !bDate.value) bDate.value = "2026-12-12";

  ["login-email", "login-pass"].forEach(id => {
    document.getElementById(id)?.addEventListener("keydown", e => { if (e.key === "Enter") doLogin(); });
  });

  ["reg-first", "reg-last", "reg-email", "reg-org", "reg-pass"].forEach(id => {
    document.getElementById(id)?.addEventListener("keydown", e => { if (e.key === "Enter") doRegister(); });
  });

  document.querySelectorAll(".sidebar .nav-item[data-page]").forEach(item => {
    item.addEventListener("click", () => navigateTo(item.dataset.page));
  });

  document.getElementById("themeToggle")?.addEventListener("click", toggleTheme);

  ["b-seat", "b-qty"].forEach(id => {
    const el = document.getElementById(id);
    if (el) {
      el.addEventListener("change", () => {
        state.selectedSeats.clear();
        renderSeatMap();
        updatePricePreview();
      });
      el.addEventListener("input", updatePricePreview);
    }
  });

  [
    ["cancelModal", closeModal],
    ["ticketPassModal", closePassModal],
    ["authModal", closeAuthModal],
    ["eventDetailsModal", closeEventDetails],
    ["wishlistModal", closeWishlistDrawer],
    ["checkoutModal", closeCheckoutModal],
    ["bookingDetailModal", closeBookingDetailModal],
  ].forEach(([id, fn]) => {
    document.getElementById(id)?.addEventListener("click", e => { if (e.target === e.currentTarget) fn(); });
  });

  document.addEventListener("keydown", e => {
    if (e.key === "Escape") {
      closeModal();
      closePassModal();
      closeAuthModal();
      closeEventDetails();
      closeWishlistDrawer();
      closeCheckoutModal();
      closeBookingDetailModal();
      toggleNotificationPanel(false);
      toggleMobileSidebar(false);
    }
  });

  applyRbacVisibility();
  refreshAllViews();
  initDatabaseConnection();
});
