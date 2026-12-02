/**
 * VenueVault — Phase 4 AI Frontend Controller
 * Smart Natural-Language Search, Personalized Recommendations,
 * Grounded AI Event Assistant, Demand Prediction & Organizer Insights.
 */
"use strict";

const aiChatHistory = [
  {
    role: "bot",
    text: "Hi! I'm the VenueVault AI Assistant. Ask me about upcoming events, budgets (e.g. under ₹500), VIP seat availability, ticket downloads, or cancellation policies.",
  },
];

function handlePhase4Navigation(page) {
  if (page === "ai-hub") loadAiHub();
  if (page === "org-ai-insights") loadOrganizerAiInsights();
}

/* ─── SMART NATURAL-LANGUAGE SEARCH ──────────────────────── */
function formatParsedFilterChips(parsed) {
  const chips = [];
  if (parsed.categories && parsed.categories.length) chips.push(`Categories: ${parsed.categories.join(", ")}`);
  if (parsed.location) chips.push(`City: ${parsed.location}`);
  if (parsed.maxPrice !== null && parsed.maxPrice !== undefined) chips.push(`Max Price: ₹${parsed.maxPrice}`);
  if (parsed.minPrice !== null && parsed.minPrice !== undefined) chips.push(`Min Price: ₹${parsed.minPrice}`);
  if (parsed.tier) chips.push(`Tier Available: ${parsed.tier}`);
  if (parsed.datePreset) chips.push(`Date: ${parsed.datePreset.replace("_", " ")}`);
  if (parsed.studentFriendly) chips.push("Audience: Student-friendly");
  if (parsed.keywords && parsed.keywords.length) chips.push(`Keywords: ${parsed.keywords.join(" ")}`);
  return chips;
}

async function runSmartSearch() {
  const q = (document.getElementById("smartSearchInput")?.value || "").trim();
  if (!q) return resetSmartSearch();
  try {
    const res = await apiRequest("POST", "/api/ai/search", { query: q });
    const chipsEl = document.getElementById("smartSearchChips");
    const resetBtn = document.getElementById("smartSearchResetBtn");
    resetBtn?.classList.remove("hidden");

    const chips = formatParsedFilterChips(res.parsedFilters || {});
    if (chipsEl) {
      chipsEl.classList.remove("hidden");
      chipsEl.innerHTML = chips.length
        ? chips.map(c => `<span class="ai-chip">${escapeHtml(c)}</span>`).join("")
        : `<span class="ai-chip">Query: ${escapeHtml(q)}</span>`;
    }

    state.filteredEvents = res.events || [];
    renderExploreEvents(state.filteredEvents);
    if (!state.filteredEvents.length && res.suggestions?.length) {
      toast(res.suggestions[0], "info");
    }
  } catch (err) {
    toast(err.message, "error");
  }
}

function resetSmartSearch() {
  const inp = document.getElementById("smartSearchInput");
  if (inp) inp.value = "";
  document.getElementById("smartSearchChips")?.classList.add("hidden");
  document.getElementById("smartSearchResetBtn")?.classList.add("hidden");
  state.filteredEvents = null;
  renderExploreEvents();
}

async function runHubSmartSearch() {
  const q = (document.getElementById("hubSmartSearchInput")?.value || "").trim();
  if (!q) return;
  try {
    const res = await apiRequest("POST", "/api/ai/search", { query: q });
    const meta = document.getElementById("hubSmartSearchMeta");
    const grid = document.getElementById("hubSmartSearchResults");
    const chips = formatParsedFilterChips(res.parsedFilters || {});
    if (meta) {
      meta.classList.remove("hidden");
      meta.innerHTML = chips.map(c => `<span class="ai-chip">${escapeHtml(c)}</span>`).join("") || `<span class="ai-chip">${escapeHtml(q)}</span>`;
    }
    if (grid) {
      const evs = res.events || [];
      grid.innerHTML = evs.length
        ? evs.map(ev => buildEventCardHtml(ev, "AI Search Match")).join("")
        : `<div style="color:var(--text-muted);padding:12px">${escapeHtml((res.suggestions || ["No matching events found."]).join(" "))}</div>`;
    }
  } catch (err) {
    toast(err.message, "error");
  }
}

/* ─── AI HUB & PERSONALIZED RECOMMENDATIONS ──────────────── */
async function loadAiHub() {
  try {
    const res = await apiRequest("GET", "/api/ai/recommendations?limit=6");
    const badge = document.getElementById("hubRecModeBadge");
    if (badge) {
      badge.textContent = res.hasPersonalHistory ? "Personalized (Bookings & Wishlist)" : "Popular & Upcoming Fallback";
    }
    const grid = document.getElementById("hubRecGrid");
    if (grid) {
      const recs = res.recommendations || [];
      grid.innerHTML = recs.length
        ? recs.map(ev => buildEventCardHtml(ev, ev.recommendReason || "Recommended")).join("")
        : `<div style="color:var(--text-muted);padding:12px">No upcoming available events to recommend right now.</div>`;
    }
  } catch (err) {
    toast(err.message, "error");
  }
}

/* ─── FLOATING AI EVENT ASSISTANT ────────────────────────── */
function toggleAiDrawer(force) {
  const drawer = document.getElementById("aiChatDrawer");
  if (!drawer) return;
  const shouldOpen = typeof force === "boolean" ? force : drawer.classList.contains("hidden");
  drawer.classList.toggle("hidden", !shouldOpen);
  if (shouldOpen) {
    renderAiChatMessages();
    document.getElementById("aiChatInput")?.focus();
  }
}

function clearAiChat() {
  aiChatHistory.length = 0;
  aiChatHistory.push({ role: "bot", text: "Chat cleared. How can I help you discover or manage events?" });
  renderAiChatMessages();
}

function askSuggestedAi(text) {
  const inp = document.getElementById("aiChatInput");
  if (inp) inp.value = text;
  sendAiChatMessage();
}

function renderAiChatMessages() {
  const box = document.getElementById("aiChatMessages");
  if (!box) return;
  box.innerHTML = aiChatHistory.map(m => {
    let extra = "";
    if (m.action) {
      extra += `<div style="margin-top:8px"><button class="btn btn-primary btn-sm" onclick="executeAiAction(${escapeHtml(JSON.stringify(m.action))})">${escapeHtml(m.action.label || "Continue")}</button></div>`;
    }
    return `<div class="ai-msg ${m.role === "user" ? "user" : "bot"}">${escapeHtml(m.text)}${extra}</div>`;
  }).join("");
  box.scrollTop = box.scrollHeight;
}

function executeAiAction(action) {
  if (!action) return;
  if (action.type === "navigate" && action.page) {
    toggleAiDrawer(false);
    if (typeof enterWorkspace === "function") enterWorkspace(action.page);
    else navigateTo(action.page);
  } else if (action.type === "book_event" && action.eventId) {
    toggleAiDrawer(false);
    if (typeof bookEventDirectly === "function") bookEventDirectly(action.eventId);
  }
}

async function sendAiChatMessage() {
  const inp = document.getElementById("aiChatInput");
  const msg = (inp?.value || "").trim();
  if (!msg) return;
  inp.value = "";

  aiChatHistory.push({ role: "user", text: msg });
  aiChatHistory.push({ role: "bot", text: "Thinking…" });
  renderAiChatMessages();

  try {
    const res = await apiRequest("POST", "/api/ai/chat", {
      message: msg,
      eventId: typeof getActiveBookEventId === "function" ? getActiveBookEventId() : null,
    });
    aiChatHistory.pop(); // remove typing indicator
    const tag = document.getElementById("aiProviderTag");
    if (tag && res.provider) tag.textContent = res.provider === "gemini-grounded" ? "Gemini · Grounded Live Data" : "Grounded Live Catalog";
    aiChatHistory.push({
      role: "bot",
      text: res.reply || "No response.",
      action: res.suggestedAction || null,
    });
  } catch (err) {
    aiChatHistory.pop();
    aiChatHistory.push({ role: "bot", text: `Error: ${err.message}` });
  }
  renderAiChatMessages();
}

/* ─── ORGANIZER AI INSIGHTS & DEMAND PREDICTION ──────────── */
async function loadOrganizerAiInsights() {
  try {
    const [insRes, demRes] = await Promise.all([
      apiRequest("GET", "/api/ai/organizer-insights"),
      apiRequest("GET", "/api/ai/demand"),
    ]);

    const disc = document.getElementById("aiDemandDisclaimer");
    if (disc && demRes.disclaimer) {
      disc.innerHTML = `<strong>AI Estimate Notice:</strong> ${escapeHtml(demRes.disclaimer)}${demRes.insufficientPlatformData ? " <em>(Limited historical bookings in database — showing baseline category estimates.)</em>" : ""}`;
    }

    const insBox = document.getElementById("orgAiInsightsList");
    if (insBox) {
      insBox.innerHTML = (insRes.insights || []).map(i => `
        <div class="ai-insight-card ${escapeHtml(i.type)}">
          <div style="font-weight:700;font-size:.88rem;margin-bottom:3px">${escapeHtml(i.title)} · <span style="color:var(--accent-cyan)">${escapeHtml(i.eventTitle || "")}</span></div>
          <div style="font-size:.82rem;color:var(--text-muted)">${escapeHtml(i.message)}</div>
        </div>
      `).join("");
    }

    const catChart = document.getElementById("orgAiCategoryChart");
    if (catChart) {
      const cats = demRes.categoryComparison || [];
      const maxVal = Math.max(1, ...cats.map(c => Math.max(c.actualSold, c.estimatedDemand)));
      catChart.innerHTML = cats.map(c => `
        <div class="p3-bar-row">
          <div class="p3-bar-head"><span>${escapeHtml(c.category)}</span><span>Actual: ${c.actualSold} · Est. Total: ${c.estimatedDemand}</span></div>
          <div class="p3-bar-track"><div class="p3-bar-fill" style="width:${Math.round((c.estimatedDemand / maxVal) * 100)}%"></div></div>
        </div>
      `).join("");
    }

    const tbody = document.getElementById("orgAiDemandTbody");
    if (tbody) {
      const preds = demRes.predictions || [];
      tbody.innerHTML = preds.length ? preds.map(p => `<tr>
        <td><strong>${escapeHtml(p.eventTitle)}</strong><div style="font-size:.74rem;color:var(--text-muted)">${escapeHtml(p.category)}</div></td>
        <td>${p.daysRemaining}d</td>
        <td>${p.actualSold} / ${p.totalCapacity}</td>
        <td>+${p.estimatedAdditionalDemand} <span style="font-size:.72rem;color:var(--text-muted)">(Est.)</span></td>
        <td><strong>${p.projectedTotalDemand}</strong></td>
        <td><span class="badge ${p.demandLevel === "High" ? "badge-danger" : p.demandLevel === "Medium" ? "badge-warning" : "badge-info"}">${escapeHtml(p.demandLevel)}</span></td>
        <td>${escapeHtml(p.expectedTrend)}</td>
        <td>${p.shortageRisk ? '<span class="badge badge-danger">High Risk</span>' : '<span class="badge badge-success">Normal</span>'}</td>
      </tr>`).join("") : `<tr><td colspan="8" style="text-align:center;color:var(--text-muted);padding:20px">No events to forecast.</td></tr>`;
    }
  } catch (err) {
    toast(err.message, "error");
  }
}
