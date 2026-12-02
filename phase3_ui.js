/**
 * VenueVault — Phase 3 Frontend Controller
 * Organizer Dashboard, QR Ticket Scanner, and Admin Dashboard.
 */
"use strict";

let p3OrgEvents = [];
let scannerStream = null;
let scannerRaf = null;
let scannerBusy = false;

function handlePhase3Navigation(page) {
  if (page === "org-overview" || page === "org-events") loadOrganizerDashboard();
  if (page === "org-bookings") loadOrganizerDashboard().then(loadOrganizerBookings);
  if (page === "org-analytics") loadOrganizerDashboard().then(loadOrganizerEventAnalytics);
  if (page === "org-scanner") loadOrganizerDashboard().then(loadScannerCheckins);
  if (page === "admin-overview" || page === "admin-reports") loadAdminDashboard();
  if (page === "admin-users") loadAdminUsers();
  if (page === "admin-events") loadAdminEvents();
}

/* ─── ORGANIZER DASHBOARD ────────────────────────────────── */
async function loadOrganizerDashboard() {
  try {
    const res = await apiRequest("GET", "/api/organizer/dashboard");
    const s = res.stats;
    p3OrgEvents = res.events || [];

    const kpiGrid = document.getElementById("orgStatsGrid");
    if (kpiGrid) {
      const cards = [
        { label: "Total Events", val: s.totalEvents, sub: `${s.upcomingEvents} upcoming` },
        { label: "Tickets Sold", val: s.ticketsSold, sub: `${s.confirmedBookings} confirmed bookings` },
        { label: "Available Seats", val: s.availableSeats, sub: "Across active events" },
        { label: "Total Check-Ins", val: s.totalCheckins, sub: `${s.waitlistCount} waiting in queue` },
      ];
      if (s.hasPaymentRecords) {
        cards.push({ label: "Revenue (Simulated)", val: formatINR(s.simulatedRevenue), sub: "Demo checkout ledger" });
      }
      kpiGrid.innerHTML = cards.map(c => `
        <div class="stat-card">
          <div class="stat-label">${c.label}</div>
          <div class="stat-value">${c.val}</div>
          <div class="stat-foot">${c.sub}</div>
        </div>
      `).join("");
    }

    const ovTbody = document.getElementById("orgOverviewEventsTbody");
    if (ovTbody) {
      ovTbody.innerHTML = p3OrgEvents.length ? p3OrgEvents.map(ev => {
        const sold = Math.max(0, (ev.totalCapacity || 0) - (ev.availableSeatsCount || 0));
        return `<tr>
          <td><strong>${escapeHtml(ev.title)}</strong><div style="font-size:.75rem;color:var(--text-muted)">${escapeHtml(ev.category)}</div></td>
          <td>${escapeHtml(ev.date)}<div style="font-size:.75rem;color:var(--text-muted)">${escapeHtml(ev.venue)}, ${escapeHtml(ev.location)}</div></td>
          <td>${sold} / ${ev.totalCapacity}</td>
          <td>${ev.checkinsCount || 0}</td>
          <td>${ev.waitlistCount || 0}</td>
          <td><span class="badge ${ev.lifecycleStatus === "active" ? "badge-success" : "badge-danger"}">${escapeHtml(ev.eventStatus)}</span></td>
          <td>
            <button class="btn btn-ghost btn-sm" onclick="openOrgEventAnalyticsFor(${ev.id})">Analytics</button>
            <button class="btn btn-ghost btn-sm" onclick="openOrgScannerFor(${ev.id})">Scan</button>
          </td>
        </tr>`;
      }).join("") : `<tr><td colspan="7" style="text-align:center;color:var(--text-muted);padding:24px">No events created yet. Click + Create Event to get started.</td></tr>`;
    }

    const evTbody = document.getElementById("orgEventsTbody");
    if (evTbody) {
      evTbody.innerHTML = p3OrgEvents.length ? p3OrgEvents.map(ev => {
        const gTot = ev.categories?.General?.total ?? "-";
        const vTot = ev.categories?.VIP?.total ?? "-";
        const pTot = ev.categories?.Premium?.total ?? "-";
        return `<tr>
          <td><strong>${escapeHtml(ev.title)}</strong></td>
          <td><span class="badge badge-info">${escapeHtml(ev.category)}</span></td>
          <td>${escapeHtml(ev.date)}<div style="font-size:.75rem;color:var(--text-muted)">${escapeHtml(ev.time)}</div></td>
          <td>${escapeHtml(ev.venue)}<div style="font-size:.75rem;color:var(--text-muted)">${escapeHtml(ev.location)}</div></td>
          <td>${gTot} / ${vTot} / ${pTot} <span style="color:var(--text-muted);font-size:.75rem">(${ev.availableSeatsCount} free)</span></td>
          <td><span class="badge ${ev.lifecycleStatus === "active" ? "badge-success" : "badge-danger"}">${escapeHtml(ev.eventStatus)}</span></td>
          <td style="display:flex;gap:6px;flex-wrap:wrap">
            <button class="btn btn-ghost btn-sm" onclick="openOrgEventModal(${ev.id})">Edit</button>
            ${ev.lifecycleStatus === "active" ? `<button class="btn btn-ghost btn-sm" onclick="cancelOrDeleteOrgEvent(${ev.id}, 'cancel')">Cancel</button>` : ""}
            <button class="btn btn-ghost btn-sm" style="color:var(--accent-rose)" onclick="cancelOrDeleteOrgEvent(${ev.id}, 'delete')">Delete</button>
          </td>
        </tr>`;
      }).join("") : `<tr><td colspan="7" style="text-align:center;color:var(--text-muted);padding:24px">No events yet.</td></tr>`;
    }

    // Populate event dropdowns across Organizer tabs
    const opts = p3OrgEvents.map(e => `<option value="${e.id}">${escapeHtml(e.title)} (${escapeHtml(e.date)})</option>`).join("");
    const bkSel = document.getElementById("orgBkEventFilter");
    if (bkSel) {
      const prev = bkSel.value;
      bkSel.innerHTML = `<option value="0">All Events</option>${opts}`;
      if (prev) bkSel.value = prev;
    }
    ["orgAnalyticsEventSelect", "scannerEventSelect"].forEach(id => {
      const sel = document.getElementById(id);
      if (sel) {
        const prev = sel.value;
        sel.innerHTML = opts || `<option value="0">No events</option>`;
        if (prev && p3OrgEvents.some(e => String(e.id) === String(prev))) sel.value = prev;
      }
    });
  } catch (err) {
    toast(err.message, "error");
  }
}

function openOrgEventAnalyticsFor(eventId) {
  navigateTo("org-analytics");
  setTimeout(() => {
    const sel = document.getElementById("orgAnalyticsEventSelect");
    if (sel) { sel.value = String(eventId); loadOrganizerEventAnalytics(); }
  }, 100);
}

function openOrgScannerFor(eventId) {
  navigateTo("org-scanner");
  setTimeout(() => {
    const sel = document.getElementById("scannerEventSelect");
    if (sel) { sel.value = String(eventId); loadScannerCheckins(); }
  }, 100);
}

function openOrgEventModal(eventId = null) {
  const ev = eventId ? p3OrgEvents.find(x => x.id === eventId) : null;
  document.getElementById("orgEventModalTitle").textContent = ev ? "Edit Event" : "Create New Event";
  document.getElementById("orgEvId").value = ev ? String(ev.id) : "";
  document.getElementById("orgEvTitle").value = ev ? ev.title : "";
  document.getElementById("orgEvCategory").value = ev ? ev.category : "Technology";
  document.getElementById("orgEvDate").value = ev ? ev.date : "2026-12-28";
  document.getElementById("orgEvTime").value = ev ? ev.time : "10:00 AM";
  document.getElementById("orgEvVenue").value = ev ? ev.venue : "";
  document.getElementById("orgEvVenue").disabled = Boolean(ev);
  document.getElementById("orgEvLocation").value = ev ? ev.location : "";
  document.getElementById("orgEvGenPrice").value = ev ? (ev.prices?.General ?? ev.price) : 500;
  document.getElementById("orgEvVipPrice").value = ev ? (ev.prices?.VIP ?? 1500) : 1500;
  document.getElementById("orgEvPrePrice").value = ev ? (ev.prices?.Premium ?? 2500) : 2500;
  document.getElementById("orgEvPosterUrl").value = ev ? (ev.posterUrl || "") : "";
  document.getElementById("orgEvDesc").value = ev ? (ev.description || "") : "";
  document.getElementById("orgEvSeatLimitsRow")?.classList.toggle("hidden", Boolean(ev));
  document.getElementById("orgEventModal")?.classList.remove("hidden");
}

function closeOrgEventModal() {
  document.getElementById("orgEventModal")?.classList.add("hidden");
}

async function uploadEventPoster(input) {
  const file = input.files && input.files[0];
  if (!file) return;
  if (file.size > 2 * 1024 * 1024) {
    toast("Poster image must be under 2 MB.", "error");
    return;
  }
  const reader = new FileReader();
  reader.onload = async () => {
    try {
      const res = await apiRequest("POST", "/api/organizer/upload-poster", { dataUrl: reader.result });
      document.getElementById("orgEvPosterUrl").value = res.posterUrl;
      toast("Poster uploaded!", "success");
    } catch (err) {
      toast(err.message, "error");
    }
  };
  reader.readAsDataURL(file);
}

async function saveOrgEvent() {
  const eventId = Number(document.getElementById("orgEvId").value || 0);
  const payload = {
    title: document.getElementById("orgEvTitle").value.trim(),
    category: document.getElementById("orgEvCategory").value,
    date: document.getElementById("orgEvDate").value,
    time: document.getElementById("orgEvTime").value.trim(),
    venue: document.getElementById("orgEvVenue").value.trim(),
    location: document.getElementById("orgEvLocation").value.trim(),
    generalPrice: Number(document.getElementById("orgEvGenPrice").value || 0),
    vipPrice: Number(document.getElementById("orgEvVipPrice").value || 0),
    premiumPrice: Number(document.getElementById("orgEvPrePrice").value || 0),
    generalSeats: Number(document.getElementById("orgEvGenSeats").value || 25),
    vipSeats: Number(document.getElementById("orgEvVipSeats").value || 15),
    premiumSeats: Number(document.getElementById("orgEvPreSeats").value || 10),
    posterUrl: document.getElementById("orgEvPosterUrl").value.trim(),
    description: document.getElementById("orgEvDesc").value.trim(),
  };

  try {
    const res = eventId
      ? await apiRequest("PUT", `/api/organizer/events/${eventId}`, payload)
      : await apiRequest("POST", "/api/organizer/events", payload);
    closeOrgEventModal();
    if (res.state) hydrateFromServerState(res.state);
    await loadOrganizerDashboard();
    toast(eventId ? "Event updated." : "Event created and published!", "success");
  } catch (err) {
    toast(err.message, "error");
  }
}

async function cancelOrDeleteOrgEvent(eventId, mode) {
  const label = mode === "delete" ? "permanently delete" : "cancel (and refund simulated bookings for)";
  if (!confirm(`Are you sure you want to ${label} this event?`)) return;
  try {
    const res = mode === "delete"
      ? await apiRequest("DELETE", `/api/organizer/events/${eventId}`)
      : await apiRequest("POST", `/api/organizer/events/${eventId}/cancel`);
    if (res.state) hydrateFromServerState(res.state);
    await loadOrganizerDashboard();
    toast(mode === "delete" ? "Event deleted." : "Event cancelled and attendees notified.", "info");
  } catch (err) {
    toast(err.message, "error");
  }
}

async function loadOrganizerBookings() {
  const q = encodeURIComponent(document.getElementById("orgBkSearch")?.value || "");
  const eventId = document.getElementById("orgBkEventFilter")?.value || "0";
  const category = encodeURIComponent(document.getElementById("orgBkCatFilter")?.value || "all");
  const status = encodeURIComponent(document.getElementById("orgBkStatusFilter")?.value || "all");
  const date = encodeURIComponent(document.getElementById("orgBkDateFilter")?.value || "");
  try {
    const res = await apiRequest("GET", `/api/organizer/bookings?eventId=${eventId}&category=${category}&status=${status}&date=${date}&q=${q}`);
    const tbody = document.getElementById("orgBookingsTbody");
    if (!tbody) return;
    tbody.innerHTML = (res.bookings || []).length ? res.bookings.map(b => `<tr>
      <td><strong>${escapeHtml(b.bookingCode)}</strong></td>
      <td>${escapeHtml(b.customerName)}<div style="font-size:.75rem;color:var(--text-muted)">${escapeHtml(b.customerEmail)}</div></td>
      <td>${escapeHtml(b.eventTitle)}<div style="font-size:.75rem;color:var(--text-muted)">${escapeHtml(b.eventDate)}</div></td>
      <td>${escapeHtml(b.category)} · Seats: <strong>${escapeHtml(b.seatNumbers)}</strong></td>
      <td><span class="badge ${b.bookingStatus === "Confirmed" ? "badge-success" : "badge-danger"}">${escapeHtml(b.bookingStatus)}</span></td>
      <td><span class="badge ${b.ticketStatus === "Used" ? "badge-info" : b.ticketStatus === "Cancelled" ? "badge-danger" : "badge-success"}">${escapeHtml(b.ticketStatus)}</span></td>
      <td>${escapeHtml(b.bookedAt.slice(0, 10))}</td>
    </tr>`).join("") : `<tr><td colspan="7" style="text-align:center;color:var(--text-muted);padding:24px">No matching bookings found.</td></tr>`;
  } catch (err) {
    toast(err.message, "error");
  }
}

async function loadOrganizerEventAnalytics() {
  const eventId = Number(document.getElementById("orgAnalyticsEventSelect")?.value || 0);
  if (!eventId) return;
  try {
    const res = await apiRequest("GET", `/api/organizer/events/${eventId}/analytics`);
    const a = res.analytics;
    document.getElementById("orgAnalyticsKpis").innerHTML = [
      { label: "Tickets Sold", val: a.ticketsSold, sub: `of ${a.totalCapacity} capacity` },
      { label: "Remaining Seats", val: a.remainingSeats, sub: "Available to book" },
      { label: "Check-In Count", val: a.checkinCount, sub: `${a.attendancePct}% attendance` },
      { label: "Revenue (Simulated)", val: formatINR(a.simulatedRevenue), sub: "Confirmed demo payments" },
    ].map(c => `<div class="stat-card"><div class="stat-label">${c.label}</div><div class="stat-value">${c.val}</div><div class="stat-foot">${c.sub}</div></div>`).join("");

    document.getElementById("orgAnalyticsCatBars").innerHTML = (a.categoryBreakdown || []).map(c => {
      const pct = c.total ? Math.round((c.sold / c.total) * 100) : 0;
      return `<div class="p3-bar-row">
        <div class="p3-bar-head"><span>${escapeHtml(c.category)}</span><span>${c.sold}/${c.total} sold · ${c.checkins} checked-in · ${formatINR(c.revenue)}</span></div>
        <div class="p3-bar-track"><div class="p3-bar-fill" style="width:${pct}%"></div></div>
      </div>`;
    }).join("");

    document.getElementById("orgAnalyticsTrends").innerHTML = (a.bookingTrends || []).length
      ? a.bookingTrends.map(t => `<div class="p3-bar-row"><div class="p3-bar-head"><span>${escapeHtml(t.date)}</span><span>${t.bookings} booking(s) · ${t.tickets} ticket(s)</span></div></div>`).join("")
      : `<div style="color:var(--text-muted);font-size:.85rem">No confirmed bookings yet for this event.</div>`;

    document.getElementById("orgAnalyticsAttendeesTbody").innerHTML = (a.attendees || []).length
      ? a.attendees.map(at => `<tr>
          <td><code>${escapeHtml(at.ticketCode)}</code></td>
          <td>${escapeHtml(at.customerName)}<div style="font-size:.72rem;color:var(--text-muted)">${escapeHtml(at.customerEmail)}</div></td>
          <td>${escapeHtml(at.category)} #${at.seatNumber}</td>
          <td><span class="badge ${at.status === "Used" ? "badge-info" : "badge-success"}">${escapeHtml(at.status)}</span></td>
        </tr>`).join("")
      : `<tr><td colspan="4" style="text-align:center;color:var(--text-muted);padding:18px">No attendees yet.</td></tr>`;

    document.getElementById("orgAnalyticsWaitlistTbody").innerHTML = (a.waitlist || []).length
      ? a.waitlist.map(w => `<tr><td>${escapeHtml(w.name)}</td><td>${escapeHtml(w.category)}</td><td>${w.qty}</td><td>${escapeHtml(w.priorityReason)}</td></tr>`).join("")
      : `<tr><td colspan="4" style="text-align:center;color:var(--text-muted);padding:18px">Waitlist is empty.</td></tr>`;
  } catch (err) {
    toast(err.message, "error");
  }
}

/* ─── QR TICKET SCANNER & CHECK-IN ───────────────────────── */
async function loadScannerCheckins() {
  const eventId = Number(document.getElementById("scannerEventSelect")?.value || 0);
  try {
    const res = await apiRequest("GET", `/api/organizer/checkins?eventId=${eventId}`);
    const tbody = document.getElementById("scannerHistoryTbody");
    if (!tbody) return;
    tbody.innerHTML = (res.checkins || []).length ? res.checkins.map(c => `<tr>
      <td><code>${escapeHtml(c.ticketCode)}</code></td>
      <td>${escapeHtml(c.customerName)}</td>
      <td>${escapeHtml(c.category)} #${c.seatNumber}</td>
      <td>${escapeHtml(c.gateLabel)}</td>
      <td>${escapeHtml(c.checkinTime.slice(11, 19))}</td>
    </tr>`).join("") : `<tr><td colspan="5" style="text-align:center;color:var(--text-muted);padding:18px">No check-ins recorded yet.</td></tr>`;
  } catch { /* ignore */ }
}

function renderScannerResult(ok, title, detailsHtml) {
  const box = document.getElementById("scannerResultBox");
  if (!box) return;
  box.className = `scanner-result-card ${ok ? "ok" : "err"}`;
  box.innerHTML = `<div style="font-weight:700;font-size:1rem;margin-bottom:8px">${ok ? "✅ " : "❌ "}${escapeHtml(title)}</div>${detailsHtml}`;
}

async function submitTicketVerification({ qrPayload = "", ticketCode = "", method = "qr" }) {
  if (scannerBusy) return;
  scannerBusy = true;
  const eventId = Number(document.getElementById("scannerEventSelect")?.value || 0);
  const gateLabel = document.getElementById("scannerGateInput")?.value.trim() || "Main Gate";
  try {
    const res = await apiRequest("POST", "/api/tickets/verify", { qrPayload, ticketCode, eventId, gateLabel, method });
    const v = res.verification;
    renderScannerResult(true, res.message, `
      <div style="font-size:.84rem;display:grid;gap:4px">
        <div><strong>Attendee:</strong> ${escapeHtml(v.customerName)} (${escapeHtml(v.customerEmail)})</div>
        <div><strong>Event:</strong> ${escapeHtml(v.eventTitle)}</div>
        <div><strong>Seat:</strong> ${escapeHtml(v.category)} #${v.seatNumber} · <strong>Ref:</strong> ${escapeHtml(v.bookingCode)}</div>
        <div><strong>Ticket ID:</strong> <code>${escapeHtml(v.ticketCode)}</code> · <strong>Gate:</strong> ${escapeHtml(v.gateLabel)}</div>
      </div>
    `);
    toast("Ticket verified and checked in!", "success");
    loadScannerCheckins();
  } catch (err) {
    renderScannerResult(false, "Verification Rejected", `<div style="font-size:.86rem">${escapeHtml(err.message)}</div>`);
    toast(err.message, "error");
  } finally {
    setTimeout(() => { scannerBusy = false; }, 1200);
  }
}

function verifyManualTicket() {
  const val = (document.getElementById("manualTicketInput")?.value || "").trim();
  if (!val) return toast("Enter a Ticket ID or QR payload.", "error");
  if (val.startsWith("VVQR|") || val.startsWith("{")) {
    submitTicketVerification({ qrPayload: val, method: "manual" });
  } else {
    submitTicketVerification({ ticketCode: val, method: "manual" });
  }
}

async function startQrScanner() {
  const video = document.getElementById("scannerVideo");
  const placeholder = document.getElementById("scannerPlaceholder");
  const reticle = document.getElementById("scannerReticle");
  if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
    toast("Camera API unavailable in this browser. Use Upload QR Image or Manual Verification.", "warning");
    return;
  }
  try {
    scannerStream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: "environment" } });
    video.srcObject = scannerStream;
    await video.play();
    video.classList.remove("hidden");
    reticle?.classList.remove("hidden");
    placeholder?.classList.add("hidden");
    document.getElementById("startScannerBtn")?.classList.add("hidden");
    document.getElementById("stopScannerBtn")?.classList.remove("hidden");

    if (!("BarcodeDetector" in window)) {
      toast("Live camera active. Note: Browser lacks BarcodeDetector — use Upload QR Image or Manual ID if auto-scan doesn't trigger.", "info");
      return;
    }
    const detector = new window.BarcodeDetector({ formats: ["qr_code"] });
    const tick = async () => {
      if (!scannerStream) return;
      if (!scannerBusy && video.readyState >= 2) {
        try {
          const codes = await detector.detect(video);
          if (codes && codes.length > 0 && codes[0].rawValue) {
            await submitTicketVerification({ qrPayload: codes[0].rawValue, method: "qr" });
          }
        } catch { /* ignore frame error */ }
      }
      scannerRaf = requestAnimationFrame(tick);
    };
    scannerRaf = requestAnimationFrame(tick);
  } catch (err) {
    toast("Could not access camera: " + err.message, "error");
  }
}

function stopQrScanner() {
  if (scannerRaf) cancelAnimationFrame(scannerRaf);
  scannerRaf = null;
  if (scannerStream) {
    scannerStream.getTracks().forEach(t => t.stop());
    scannerStream = null;
  }
  const video = document.getElementById("scannerVideo");
  if (video) { video.srcObject = null; video.classList.add("hidden"); }
  document.getElementById("scannerReticle")?.classList.add("hidden");
  document.getElementById("scannerPlaceholder")?.classList.remove("hidden");
  document.getElementById("startScannerBtn")?.classList.remove("hidden");
  document.getElementById("stopScannerBtn")?.classList.add("hidden");
}

async function scanQrFromImageFile(input) {
  const file = input.files && input.files[0];
  if (!file) return;
  if (!("BarcodeDetector" in window)) {
    toast("Image QR decoding requires a Chromium browser with BarcodeDetector. Use Manual Ticket-ID verification.", "warning");
    return;
  }
  try {
    const bmp = await createImageBitmap(file);
    const detector = new window.BarcodeDetector({ formats: ["qr_code"] });
    const codes = await detector.detect(bmp);
    if (!codes.length) return toast("No QR code detected in the uploaded image.", "error");
    await submitTicketVerification({ qrPayload: codes[0].rawValue, method: "qr" });
  } catch (err) {
    toast("Failed to decode QR image: " + err.message, "error");
  }
}

/* ─── ADMIN DASHBOARD ────────────────────────────────────── */
async function loadAdminDashboard() {
  try {
    const res = await apiRequest("GET", "/api/admin/dashboard");
    const o = res.overview;
    const r = res.reports;

    const grid = document.getElementById("adminOverviewGrid");
    if (grid) {
      grid.innerHTML = [
        { label: "Registered Users", val: o.totalUsers, sub: `${o.activeUsers} active accounts` },
        { label: "Organizers", val: o.totalOrganizers, sub: "Verified & pending" },
        { label: "Total Events", val: o.totalEvents, sub: "Platform-wide" },
        { label: "Confirmed Bookings", val: o.totalBookings, sub: `${o.totalTicketsIssued} tickets issued` },
        { label: "Total Check-Ins", val: o.totalCheckins, sub: `${o.attendancePct}% overall attendance` },
        { label: "Simulated Volume", val: formatINR(o.simulatedRevenue), sub: "Demo checkout payments" },
      ].map(c => `<div class="stat-card"><div class="stat-label">${c.label}</div><div class="stat-value">${c.val}</div><div class="stat-foot">${c.sub}</div></div>`).join("");
    }

    const actTbody = document.getElementById("adminActivityTbody");
    if (actTbody) {
      actTbody.innerHTML = (r.platformActivity || []).map(a => `<tr>
        <td><span class="badge badge-info">${escapeHtml(a.action)}</span></td>
        <td>${escapeHtml(a.actor)}</td>
        <td>${escapeHtml(a.role)}</td>
        <td style="color:var(--text-muted);font-size:.82rem">${escapeHtml(a.details)}</td>
        <td>${escapeHtml(a.time)}</td>
      </tr>`).join("");
    }

    const catBox = document.getElementById("adminRepCategories");
    if (catBox) {
      const maxC = Math.max(1, ...(r.eventsByCategory || []).map(x => x.count));
      catBox.innerHTML = (r.eventsByCategory || []).map(x => `
        <div class="p3-bar-row">
          <div class="p3-bar-head"><span>${escapeHtml(x.category)}</span><strong>${x.count}</strong></div>
          <div class="p3-bar-track"><div class="p3-bar-fill" style="width:${Math.round((x.count / maxC) * 100)}%"></div></div>
        </div>
      `).join("");
    }

    const tsBox = document.getElementById("adminRepTicketSales");
    if (tsBox) {
      tsBox.innerHTML = (r.ticketSales || []).length ? r.ticketSales.map(x => {
        const pct = x.sold ? Math.round((x.checkins / x.sold) * 100) : 0;
        return `<div class="p3-bar-row">
          <div class="p3-bar-head"><span>${escapeHtml(x.category)}</span><span>${x.sold} sold · ${x.checkins} checked in (${pct}%)</span></div>
          <div class="p3-bar-track"><div class="p3-bar-fill" style="width:${pct}%"></div></div>
        </div>`;
      }).join("") : `<div style="color:var(--text-muted)">No ticket sales recorded yet.</div>`;
    }

    const mBox = document.getElementById("adminRepMonthly");
    if (mBox) {
      mBox.innerHTML = (r.monthlyBookings || []).length ? r.monthlyBookings.map(m => `
        <div class="p3-bar-row"><div class="p3-bar-head"><span>${escapeHtml(m.month)}</span><strong>${m.bookings} bookings (${m.tickets} tickets)</strong></div></div>
      `).join("") : `<div style="color:var(--text-muted)">No monthly bookings yet.</div>`;
    }

    const orgTbody = document.getElementById("adminRepOrgsTbody");
    if (orgTbody) {
      orgTbody.innerHTML = (r.organizerActivity || []).map(og => `<tr>
        <td>${escapeHtml(og.organizationName)}</td>
        <td><span class="badge ${og.verifiedStatus === "verified" ? "badge-success" : "badge-warning"}">${escapeHtml(og.verifiedStatus)}</span></td>
        <td>${og.eventsCount}</td>
        <td>${og.bookingsCount}</td>
        <td>${og.checkinsCount}</td>
      </tr>`).join("");
    }
  } catch (err) {
    toast(err.message, "error");
  }
}

async function loadAdminUsers() {
  const q = encodeURIComponent(document.getElementById("adminUserSearch")?.value || "");
  const role = encodeURIComponent(document.getElementById("adminUserRoleFilter")?.value || "all");
  const status = encodeURIComponent(document.getElementById("adminUserStatusFilter")?.value || "all");
  try {
    const res = await apiRequest("GET", `/api/admin/users?role=${role}&status=${status}&q=${q}`);
    const tbody = document.getElementById("adminUsersTbody");
    if (!tbody) return;
    tbody.innerHTML = (res.users || []).map(u => `<tr>
      <td><strong>${escapeHtml(u.name)}</strong></td>
      <td>${escapeHtml(u.email)}</td>
      <td><span class="badge badge-info">${escapeHtml(u.role)}</span></td>
      <td>${u.organizationName ? `${escapeHtml(u.organizationName)} <span class="badge ${u.organizerStatus === "verified" ? "badge-success" : "badge-warning"}">${escapeHtml(u.organizerStatus)}</span>` : "—"}</td>
      <td><span class="badge ${u.isActive ? "badge-success" : "badge-danger"}">${u.isActive ? "Active" : "Deactivated"}</span></td>
      <td style="display:flex;gap:6px;flex-wrap:wrap">
        <button class="btn btn-ghost btn-sm" onclick="toggleAdminUserStatus(${u.id}, ${!u.isActive})">${u.isActive ? "Deactivate" : "Activate"}</button>
        ${u.role === "Organizer" ? `
          <button class="btn btn-ghost btn-sm" onclick="setOrganizerPerm(${u.id}, '${u.organizerStatus === "verified" ? "suspended" : "verified"}')">
            ${u.organizerStatus === "verified" ? "Suspend Org" : "Verify Org"}
          </button>` : ""}
      </td>
    </tr>`).join("");
  } catch (err) {
    toast(err.message, "error");
  }
}

async function toggleAdminUserStatus(userId, isActive) {
  try {
    await apiRequest("PATCH", `/api/admin/users/${userId}/status`, { isActive });
    toast(`User ${isActive ? "activated" : "deactivated"}.`, "success");
    loadAdminUsers();
  } catch (err) {
    toast(err.message, "error");
  }
}

async function setOrganizerPerm(userId, verifiedStatus) {
  try {
    await apiRequest("PATCH", `/api/admin/users/${userId}/organizer`, { verifiedStatus });
    toast(`Organizer status updated to ${verifiedStatus}.`, "success");
    loadAdminUsers();
  } catch (err) {
    toast(err.message, "error");
  }
}

async function loadAdminEvents() {
  try {
    const res = await apiRequest("GET", "/api/admin/events");
    const tbody = document.getElementById("adminEventsTbody");
    if (!tbody) return;
    tbody.innerHTML = (res.events || []).map(ev => `<tr>
      <td><strong>${escapeHtml(ev.title)}</strong><div style="font-size:.75rem;color:var(--text-muted)">${escapeHtml(ev.category)}</div></td>
      <td>${escapeHtml(ev.organizerName)}</td>
      <td>${escapeHtml(ev.date)}<div style="font-size:.75rem;color:var(--text-muted)">${escapeHtml(ev.location)}</div></td>
      <td>${ev.bookingsCount || 0} / ${ev.totalCapacity} (${ev.checkinsCount || 0} in)</td>
      <td><span class="badge ${ev.approvalStatus === "approved" ? "badge-success" : ev.approvalStatus === "rejected" ? "badge-danger" : "badge-warning"}">${escapeHtml(ev.approvalStatus)}</span></td>
      <td><span class="badge ${ev.lifecycleStatus === "active" ? "badge-success" : "badge-danger"}">${escapeHtml(ev.lifecycleStatus)}</span></td>
      <td style="display:flex;gap:6px;flex-wrap:wrap">
        ${ev.approvalStatus !== "approved" ? `<button class="btn btn-ghost btn-sm" onclick="adminModerateEvent(${ev.id}, 'approved')">Approve</button>` : ""}
        ${ev.approvalStatus === "pending" ? `<button class="btn btn-ghost btn-sm" onclick="adminModerateEvent(${ev.id}, 'rejected')">Reject</button>` : ""}
        ${ev.lifecycleStatus === "active"
          ? `<button class="btn btn-ghost btn-sm" style="color:var(--accent-rose)" onclick="adminModerateEvent(${ev.id}, 'suspended')">Suspend</button>`
          : `<button class="btn btn-ghost btn-sm" onclick="adminModerateEvent(${ev.id}, 'reactivated')">Reactivate</button>`}
      </td>
    </tr>`).join("");
  } catch (err) {
    toast(err.message, "error");
  }
}

async function adminModerateEvent(eventId, decision) {
  try {
    await apiRequest("PATCH", `/api/admin/events/${eventId}/status`, { decision });
    toast(`Event ${decision}.`, "success");
    loadAdminEvents();
  } catch (err) {
    toast(err.message, "error");
  }
}
