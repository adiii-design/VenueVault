/**
 * VenueVault — Phase 5 Interactive DSA Lab & Performance Benchmark UI
 * Sample sandbox visualizers (isolated from real bookings) + live backend benchmarks.
 */
"use strict";

let dsaActiveViz = "circular";
let dsaSteps = [];
let dsaStepIdx = 0;
let dsaTimer = null;
let dsaSpeedMs = 650;

const DSA_META = {
  circular: {
    title: "Circular Array Queue (Seat Inventory Pool)",
    desc: "Used by VenueVault to manage available seat IDs per (event, category) with O(1) enqueue/dequeue wraparound and overflow/underflow guards.",
    complexity: "Time: O(1) enqueue / dequeue · Space: O(Capacity)",
  },
  priority: {
    title: "Priority Queue (Partitioned Waiting List)",
    desc: "Orders waitlist entries by Organizer-verified Priority (Urgent > High > Normal) while preserving strict FIFO arrival order within equal priorities.",
    complexity: "Time: O(log n) insert / promote · Space: O(n)",
  },
  hashmap: {
    title: "Chained Hash Map (Fast Booking / Ticket / Seat Lookup)",
    desc: "Maps Booking IDs, Ticket IDs, and Seat numbers to records using polynomial hashing and separate chaining for collision resolution.",
    complexity: "Time: O(1) average lookup / insert / delete, O(n) worst-case · Space: O(n)",
  },
  sorting: {
    title: "Merge Sort & Quick Sort (Event Discovery Sorting)",
    desc: "VenueVault uses Merge Sort for stable multi-key event sorting (date, price, popularity, name) and Quick Sort for high-speed numerical sorting.",
    complexity: "Merge Sort: O(n log n) worst-case · Quick Sort: O(n log n) avg, O(n²) worst",
  },
  greedy: {
    title: "Greedy Sliding-Window Seat Allocation",
    desc: "Scans sorted available seats row-by-row to greedily pick the earliest contiguous block of N adjacent seats, or closest alternatives if split.",
    complexity: "Time: O(S) over available seats S · Space: O(S)",
  },
};

function initDsaLab() {
  selectDsaViz(dsaActiveViz);
}

function selectDsaViz(viz) {
  dsaPause();
  dsaActiveViz = viz;
  document.querySelectorAll("#dsaLabTabs .dsa-tab").forEach(b => {
    b.classList.toggle("active", b.dataset.viz === viz);
  });
  const m = DSA_META[viz];
  const metaEl = document.getElementById("dsaVizMeta");
  if (metaEl) {
    metaEl.innerHTML = `<strong>${escapeHtml(m.title)}</strong> — ${escapeHtml(m.desc)} <div style="margin-top:4px;color:var(--accent-cyan)"><strong>Complexity:</strong> ${escapeHtml(m.complexity)}</div>`;
  }
  buildVisualizerScenario(viz);
  renderDsaStep();
}

function buildVisualizerScenario(viz) {
  dsaSteps = [];
  dsaStepIdx = 0;

  if (viz === "circular") {
    const cap = 6;
    const steps = [];
    let slots = Array(cap).fill(null);
    let front = 0, rear = 0, size = 0;
    const snap = log => steps.push({ type: "circular", slots: [...slots], front, rear, size, cap, log });
    snap("Initialized empty Circular Queue (capacity = 6, front = 0, rear = 0).");
    for (const s of [101, 102, 103, 104]) {
      slots[rear] = s; rear = (rear + 1) % cap; size++;
      snap(`Enqueue Seat #${s} -> rear wraps to ${rear}, size = ${size}.`);
    }
    for (let i = 0; i < 2; i++) {
      const d = slots[front]; slots[front] = null; front = (front + 1) % cap; size--;
      snap(`Dequeue Seat #${d} (booked) -> front advances to ${front}, size = ${size}.`);
    }
    for (const s of [105, 106, 107]) {
      slots[rear] = s; rear = (rear + 1) % cap; size++;
      snap(`Enqueue Seat #${s} (circular wraparound!) -> rear = ${rear}, size = ${size}.`);
    }
    slots[rear] = 108; rear = (rear + 1) % cap; size++;
    snap(`Enqueue Seat #108 -> Queue FULL (size = ${size}/${cap}). Next enqueue triggers Overflow guard.`);
    dsaSteps = steps;
  } else if (viz === "priority") {
    const steps = [];
    let q = [];
    const snap = (log, highlightId = null) => steps.push({ type: "priority", q: q.map(x => ({ ...x })), highlightId, log });
    snap("Empty Waitlist Priority Queue.");
    const pushItem = (id, name, pri, qty) => {
      q.push({ id, name, pri, qty });
      q.sort((a, b) => b.pri - a.pri || a.id - b.id);
      snap(`Inserted ${name} (Priority=${pri}, Qty=${qty}) preserving priority DESC + FIFO order.`, id);
    };
    pushItem(1, "Alice", 0, 2);
    pushItem(2, "Bob", 2, 1);
    pushItem(3, "Carol", 0, 2);
    pushItem(4, "Dave", 1, 1);
    const top1 = q.shift();
    snap(`Promoted ${top1.name} (Priority=${top1.pri}) when seat freed.`, top1.id);
    const top2 = q.shift();
    snap(`Promoted ${top2.name} (Priority=${top2.pri}). Notice Alice remains ahead of Carol (FIFO).`, top2.id);
    dsaSteps = steps;
  } else if (viz === "hashmap") {
    const cap = 5;
    const buckets = Array.from({ length: cap }, () => []);
    const steps = [];
    const hashFn = k => String(k).split("").reduce((s, c) => s + c.charCodeAt(0), 0) % cap;
    const snap = (log, activeBucket = -1, activeKey = "") =>
      steps.push({ type: "hashmap", buckets: buckets.map(b => [...b]), cap, activeBucket, activeKey, log });
    snap("Initialized Chained Hash Map with 5 buckets: h(key) = sum(ASCII) % 5.");
    for (const [k, v] of [["VV-101", "Seat #12"], ["VV-106", "Seat #14"], ["VV-111", "Seat #19"], ["VV-204", "Seat #22"]]) {
      const idx = hashFn(k);
      const col = buckets[idx].length > 0;
      buckets[idx].push({ k, v });
      snap(`Insert (${k} -> ${v}) into bucket[${idx}]${col ? " [COLLISION handled via chaining!]" : ""}.`, idx, k);
    }
    const sk = "VV-106";
    const sIdx = hashFn(sk);
    snap(`Search(${sk}) -> hashes to bucket[${sIdx}], found in O(1) average time.`, sIdx, sk);
    buckets[sIdx] = buckets[sIdx].filter(x => x.k !== sk);
    snap(`Delete(${sk}) -> removed from bucket[${sIdx}].`, sIdx, "");
    dsaSteps = steps;
  } else if (viz === "sorting") {
    const steps = [];
    const arr = [650, 300, 950, 450, 1200, 350, 800, 500];
    const snap = (a, cmp = [], swp = [], log = "") => steps.push({ type: "sorting", arr: [...a], cmp, swp, log });
    snap(arr, [], [], "Initial unsorted ticket prices (Merge Sort / Quick Sort demo).");
    // Quick Sort step trace
    const a = [...arr];
    const qs = (lo, hi) => {
      if (lo >= hi) return;
      const pivot = a[hi];
      let i = lo;
      snap(a, [hi], [], `QuickSort pivot = ₹${pivot} at index ${hi}`);
      for (let j = lo; j < hi; j++) {
        snap(a, [j, hi], [], `Compare ₹${a[j]} with pivot ₹${pivot}`);
        if (a[j] <= pivot) {
          [a[i], a[j]] = [a[j], a[i]];
          snap(a, [], [i, j], `Swap index ${i} and ${j}`);
          i++;
        }
      }
      [a[i], a[hi]] = [a[hi], a[i]];
      snap(a, [], [i, hi], `Place pivot ₹${pivot} at sorted index ${i}`);
      qs(lo, i - 1);
      qs(i + 1, hi);
    };
    qs(0, a.length - 1);
    snap(a, [], [], "Sorting complete! All prices ordered ascending.");
    dsaSteps = steps;
  } else if (viz === "greedy") {
    const reserved = new Set([2, 3, 7, 11, 12]);
    const steps = [];
    const qty = 3;
    const snap = (win, rec, log) => steps.push({ type: "greedy", total: 16, reserved: [...reserved], win, rec, log });
    snap([], [], `Row A (1..8) & Row B (9..16): Greedily seeking ${qty} adjacent available seats.`);
    for (const rowStart of [1, 9]) {
      for (let start = rowStart; start <= rowStart + 8 - qty; start++) {
        const win = [start, start + 1, start + 2];
        const blocked = win.some(s => reserved.has(s));
        if (blocked) {
          snap(win, [], `Window [${win.join(", ")}] has reserved seat(s) -> slide window.`);
        } else {
          snap(win, win, `Greedy match found! Adjacent seats [${win.join(", ")}] recommended.`);
          break;
        }
      }
      if (steps[steps.length - 1].rec.length) break;
    }
    dsaSteps = steps;
  }
}

function renderDsaStep() {
  const step = dsaSteps[dsaStepIdx];
  const counter = document.getElementById("dsaStepCounter");
  if (counter) counter.textContent = `Step ${dsaSteps.length ? dsaStepIdx + 1 : 0} / ${dsaSteps.length}`;
  const stage = document.getElementById("dsaVizStage");
  const logEl = document.getElementById("dsaVizLog");
  if (!step || !stage) return;
  if (logEl) logEl.textContent = step.log;

  if (step.type === "circular") {
    stage.innerHTML = `<div class="dsa-slots-row">${step.slots.map((val, idx) => {
      const cls = [
        "dsa-slot",
        idx === step.front ? "front" : "",
        idx === step.rear ? "rear" : "",
        val !== null ? "highlight" : "",
      ].join(" ");
      const tags = [idx === step.front ? "F" : "", idx === step.rear ? "R" : ""].filter(Boolean).join("/");
      return `<div class="${cls}"><div style="font-size:.68rem;color:var(--text-muted)">[${idx}] ${tags}</div><strong>${val !== null ? "#" + val : "—"}</strong></div>`;
    }).join("")}</div>`;
  } else if (step.type === "priority") {
    stage.innerHTML = step.q.length
      ? `<div class="dsa-slots-row">${step.q.map((item, i) => `
          <div class="dsa-slot ${item.id === step.highlightId ? "highlight" : ""}">
            <div style="font-size:.68rem;color:var(--text-muted)">Pos #${i + 1} · P${item.pri}</div>
            <strong>${escapeHtml(item.name)}</strong>
            <div style="font-size:.7rem">Qty: ${item.qty}</div>
          </div>`).join("")}</div>`
      : `<div style="color:var(--text-muted)">Queue is empty.</div>`;
  } else if (step.type === "hashmap") {
    stage.innerHTML = step.buckets.map((b, idx) => `
      <div style="display:flex;align-items:center;gap:8px;margin-bottom:8px">
        <div class="dsa-slot ${idx === step.activeBucket ? "rear" : ""}" style="min-width:72px">bucket[${idx}]</div>
        <span>→</span>
        ${b.length ? b.map(item => `<div class="dsa-slot ${item.k === step.activeKey ? "highlight" : ""}"><strong>${escapeHtml(item.k)}</strong><div style="font-size:.7rem">${escapeHtml(item.v)}</div></div>`).join("<span>→</span>") : `<span style="color:var(--text-muted);font-size:.8rem">NULL</span>`}
      </div>
    `).join("");
  } else if (step.type === "sorting") {
    const maxV = Math.max(...step.arr);
    stage.innerHTML = `<div class="dsa-bars-wrap">${step.arr.map((v, i) => {
      const h = Math.max(24, Math.round((v / maxV) * 155));
      const cls = step.swp.includes(i) ? "swp" : step.cmp.includes(i) ? "cmp" : "";
      return `<div class="dsa-bar ${cls}" style="height:${h}px">₹${v}</div>`;
    }).join("")}</div>`;
  } else if (step.type === "greedy") {
    const cells = [];
    for (let s = 1; s <= step.total; s++) {
      const isRes = step.reserved.includes(s);
      const isRec = step.rec.includes(s);
      const isWin = step.win.includes(s);
      const cls = isRec ? "rec" : isRes ? "reserved" : "";
      cells.push(`<div class="dsa-seat-cell ${cls}" style="${isWin && !isRec ? "outline:2px solid #f59e0b" : ""}">S${s}</div>`);
    }
    stage.innerHTML = `<div class="dsa-seat-grid">${cells.join("")}</div>`;
  }
}

function dsaPlay() {
  dsaPause();
  if (dsaStepIdx >= dsaSteps.length - 1) dsaStepIdx = 0;
  dsaTimer = setInterval(() => {
    if (dsaStepIdx < dsaSteps.length - 1) {
      dsaStepIdx++;
      renderDsaStep();
    } else {
      dsaPause();
    }
  }, dsaSpeedMs);
}

function dsaPause() {
  if (dsaTimer) clearInterval(dsaTimer);
  dsaTimer = null;
}

function dsaNextStep() {
  dsaPause();
  if (dsaStepIdx < dsaSteps.length - 1) { dsaStepIdx++; renderDsaStep(); }
}

function dsaPrevStep() {
  dsaPause();
  if (dsaStepIdx > 0) { dsaStepIdx--; renderDsaStep(); }
}

function dsaReset() {
  dsaPause();
  dsaStepIdx = 0;
  renderDsaStep();
}

function dsaSetSpeed(val) {
  dsaSpeedMs = Number(val) || 650;
  if (dsaTimer) dsaPlay();
}

async function runDsaBenchmarkUi() {
  const n = Number(document.getElementById("dsaBenchSize")?.value || 500);
  const tbody = document.getElementById("dsaBenchTbody");
  const meta = document.getElementById("dsaBenchMeta");
  if (tbody) tbody.innerHTML = `<tr><td colspan="5" style="text-align:center;padding:18px">Running measured benchmarks (n=${n})…</td></tr>`;
  try {
    const res = await apiRequest("GET", `/api/dsa/benchmark?n=${n}`);
    if (meta) {
      meta.textContent = `Measured on live backend · Input size n=${res.n} · C Engine (ticket_queue.exe): ${res.cEngineAvailable ? "Available" : "Python Fallback"}`;
    }
    if (tbody) {
      tbody.innerHTML = (res.benchmarks || []).map(b => `<tr>
        <td><strong>${escapeHtml(b.operation)}</strong></td>
        <td>${escapeHtml(b.algorithm)}</td>
        <td>${b.n}</td>
        <td><strong style="color:var(--accent-cyan)">${b.timeMs} ms</strong></td>
        <td><code>${escapeHtml(b.complexity)}</code></td>
      </tr>`).join("");
    }
  } catch (err) {
    toast(err.message, "error");
  }
}
