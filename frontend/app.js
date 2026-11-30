const state = {
  connections: [],
  selectedConnectionIds: new Set(),
  lastResults: { columns: [], rows: [] },
  lastQueries: [],
  activeQueryTab: 0,
  activeAllowlistConnId: null,
  auditLogs: [],
  auditFilter: "all",
};

const PIPELINE_STAGES = [
  { id: "guard", label: "Input screened", nodes: ["guard"] },
  { id: "planner", label: "Plan made", nodes: ["planner", "schema"] },
  { id: "validator", label: "Query checked", nodes: ["sql_agent", "mongo_agent", "validator"] },
  { id: "executor", label: "Query run", nodes: ["executor"] },
  { id: "verifier", label: "Result verified", nodes: ["verifier"] },
  { id: "composer", label: "Answer written", nodes: ["composer", "output_guard"] },
];

const ENGINE_LABELS = {
  postgres: "PostgreSQL",
  mysql: "MySQL",
  sqlite: "SQLite",
  mongo: "MongoDB",
};

function escapeHtml(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

async function api(path, options = {}) {
  const res = await fetch(path, {
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
    ...options,
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail || "Request failed");
  }
  return res.json();
}

function switchView(viewName) {
  ["query-studio", "connections", "memory", "audit"].forEach((v) => {
    const el = document.getElementById(`view-${v}`);
    if (v === viewName) {
      el.classList.remove("hidden");
      el.classList.add("flex");
    } else {
      el.classList.add("hidden");
      el.classList.remove("flex");
    }
  });
  document.querySelectorAll(".nav-btn").forEach((btn) => {
    const active = btn.dataset.view === viewName;
    btn.className = active
      ? "nav-btn h-full flex items-center text-[13px] font-semibold text-[#111827] border-b-2 border-[#111827]"
      : "nav-btn h-full flex items-center text-[13px] font-medium text-[#6b7280] hover:text-[#111827] border-b-2 border-transparent";
  });
  if (viewName === "memory") loadMemory();
  if (viewName === "audit") loadAudit();
}

function renderPipelineTrace(trace = []) {
  const container = document.getElementById("pipeline-trace-bar");
  const byNode = {};
  trace.forEach((t) => {
    byNode[t.node] = t;
  });

  container.innerHTML = PIPELINE_STAGES.map((stage, idx) => {
    const items = stage.nodes.map((n) => byNode[n]).filter(Boolean);
    const hasBlocked = items.some((i) => i.status === "blocked");
    const hasWarn = items.some((i) => i.status !== "ok" && i.status !== "blocked");
    const allOk = items.length > 0 && !hasBlocked && !hasWarn;

    let iconHtml = `<span class="w-7 h-7 rounded-full bg-[#e5e7eb] text-[#6b7280] text-[11px] font-semibold flex items-center justify-center relative z-10">${idx + 1}</span>`;
    let subText = "Waiting";
    let subClass = "text-[#9ca3af]";

    if (hasBlocked) {
      iconHtml = `<span class="w-7 h-7 rounded-full bg-[#b91c1c] text-white text-xs font-bold flex items-center justify-center relative z-10">✕</span>`;
      const blockedItem = items.find((i) => i.status === "blocked");
      subText = blockedItem?.summary || "Blocked";
      subClass = "text-[#b91c1c]";
    } else if (hasWarn) {
      iconHtml = `<span class="w-7 h-7 rounded-full bg-[#b45309] text-white text-xs font-bold flex items-center justify-center relative z-10">!</span>`;
      const warnItem = items.find((i) => i.status !== "ok");
      subText = warnItem?.summary || "Caveat";
      subClass = "text-[#b45309]";
    } else if (allOk) {
      iconHtml = `<span class="w-7 h-7 rounded-full bg-[#111827] text-white text-xs font-bold flex items-center justify-center relative z-10">✓</span>`;
      const totalMs = items.reduce((acc, i) => acc + (i.duration_ms || 0), 0);
      const lastSummary = items[items.length - 1]?.summary || "Done";
      subText = `${lastSummary} (${totalMs.toFixed(0)}ms)`;
      subClass = "text-[#6b7280]";
    }

    return `
      <div class="flex flex-col items-start gap-1.5" title="${escapeHtml(subText)}">
        ${iconHtml}
        <div class="text-xs font-semibold text-[#111827] leading-tight">${stage.label}</div>
        <div class="text-[11px] ${subClass} leading-snug line-clamp-2">${escapeHtml(subText)}</div>
      </div>
    `;
  }).join("");

  const totalMs = trace.reduce((acc, t) => acc + (t.duration_ms || 0), 0);
  document.getElementById("pipeline-telemetry").textContent = trace.length
    ? `Total: ${totalMs.toFixed(1)}ms • ${trace.length} steps`
    : "Ready";
}

async function loadConnections() {
  state.connections = await api("/api/connections");
  if (state.selectedConnectionIds.size === 0 && state.connections.length > 0) {
    state.selectedConnectionIds.add(state.connections[0].connection_id);
  }
  renderSidebarConnections();
  renderAskingAcrossLine();
  renderConnectionsGrid();
  renderGlossaryConnSelect();
}

function renderAskingAcrossLine() {
  const line = document.getElementById("asking-across-line");
  line.textContent = `Asking across ${state.selectedConnectionIds.size} of ${state.connections.length} databases. Change this in the list on the left.`;
}

function renderSidebarConnections() {
  const el = document.getElementById("sidebar-connections");
  el.innerHTML = state.connections
    .map((c) => {
      const checked = state.selectedConnectionIds.has(c.connection_id);
      const engineLabel = ENGINE_LABELS[c.engine] || c.engine;
      const engineColor = c.engine === "mongo" ? "text-[#059669]" : "text-[#2563eb]";
      const unit = c.engine === "mongo" ? "collections" : "tables";
      const visibleCount = Object.keys(c.allowlist || {}).length;
      return `
        <label class="flex items-start gap-2.5 cursor-pointer select-none">
          <input type="checkbox" data-cid="${c.connection_id}" class="sidebar-conn-cb mt-0.5 rounded border-[#9ca3af] accent-[#111827]" ${checked ? "checked" : ""} />
          <div class="min-w-0 leading-snug">
            <div class="text-xs font-semibold text-[#111827] truncate">${escapeHtml(c.name)}</div>
            <div class="text-[11px] font-medium ${engineColor}">${engineLabel}</div>
            <div class="text-[11px] text-[#6b7280]">${visibleCount} ${unit} visible</div>
            <div class="text-[11px] text-[#374151] mt-0.5">${c.is_read_only ? "✓ Read-only login confirmed" : "! Write risk acknowledged"}</div>
          </div>
        </label>
      `;
    })
    .join("");

  el.querySelectorAll(".sidebar-conn-cb").forEach((cb) => {
    cb.addEventListener("change", () => {
      const cid = cb.dataset.cid;
      if (cb.checked) {
        state.selectedConnectionIds.add(cid);
      } else if (state.selectedConnectionIds.size > 1) {
        state.selectedConnectionIds.delete(cid);
      } else {
        cb.checked = true;
      }
      renderAskingAcrossLine();
    });
  });
}

function renderConnectionsGrid() {
  const grid = document.getElementById("connections-grid");
  grid.innerHTML = state.connections
    .map((c) => {
      const engineLabel = ENGINE_LABELS[c.engine] || c.engine.toUpperCase();
      return `
        <div class="bg-white border border-[#e5e7eb] rounded-lg p-4 flex flex-col gap-3">
          <div class="flex items-start justify-between gap-2">
            <div>
              <div class="text-sm font-semibold text-[#111827]">${escapeHtml(c.name)}</div>
              <div class="text-xs text-[#6b7280]">${engineLabel} • ${escapeHtml(c.database)}</div>
            </div>
            <span class="text-[11px] font-medium px-2 py-0.5 rounded-full ${
              c.is_read_only ? "bg-[#ecfdf5] text-[#059669]" : "bg-[#fef3c7] text-[#b45309]"
            }">
              ${c.is_read_only ? "Read-only" : "Write-ack"}
            </span>
          </div>
          <div class="text-[11px] text-[#6b7280] font-mono">
            Objects: ${c.discovered_objects.length} • Permitted: ${Object.keys(c.allowlist).length} • Hash: ${c.schema_hash}
          </div>
          <div class="flex items-center gap-2 pt-2 border-t border-[#f3f4f6]">
            <button data-cid="${c.connection_id}" class="edit-allowlist-btn px-2.5 py-1 rounded border border-[#d1d5db] bg-white hover:bg-[#f9fafb] text-xs font-medium text-[#111827]">Allowlist</button>
            <button data-cid="${c.connection_id}" class="test-conn-btn px-2.5 py-1 rounded border border-[#d1d5db] bg-white hover:bg-[#f9fafb] text-xs font-medium text-[#111827]">Test</button>
            <button data-cid="${c.connection_id}" class="del-conn-btn px-2.5 py-1 rounded border border-[#fecaca] bg-[#fef2f2] hover:bg-[#fee2e2] text-[#b91c1c] text-xs font-medium ml-auto">Delete</button>
          </div>
        </div>
      `;
    })
    .join("");

  grid.querySelectorAll(".edit-allowlist-btn").forEach((b) => {
    b.addEventListener("click", () => openAllowlistEditor(b.dataset.cid));
  });
  grid.querySelectorAll(".test-conn-btn").forEach((b) => {
    b.addEventListener("click", async () => {
      try {
        const res = await api(`/api/connections/${b.dataset.cid}/test`, { method: "POST" });
        alert(`Connection healthy! Schema hash: ${res.schema_hash}`);
      } catch (e) {
        alert(e.message);
      }
    });
  });
  grid.querySelectorAll(".del-conn-btn").forEach((b) => {
    b.addEventListener("click", async () => {
      await api(`/api/connections/${b.dataset.cid}`, { method: "DELETE" });
      state.selectedConnectionIds.delete(b.dataset.cid);
      await loadConnections();
    });
  });
}

function openAllowlistEditor(cid) {
  const conn = state.connections.find((c) => c.connection_id === cid);
  if (!conn) return;
  state.activeAllowlistConnId = cid;
  const panel = document.getElementById("allowlist-panel");
  panel.classList.remove("hidden");
  panel.classList.add("flex");
  document.getElementById("allowlist-title").textContent = `Allowlist: ${conn.name}`;

  const items = document.getElementById("allowlist-items");
  items.innerHTML = conn.discovered_objects
    .map((obj) => {
      const checked = Boolean(conn.allowlist[obj.name]);
      return `
        <label class="flex items-center gap-2 p-2.5 rounded-md bg-[#f9fafb] border border-[#e5e7eb] cursor-pointer text-xs">
          <input type="checkbox" class="allowlist-obj-cb accent-[#111827]" data-obj="${escapeHtml(obj.name)}" ${checked ? "checked" : ""} />
          <span class="font-mono text-[#111827] truncate">${escapeHtml(obj.name)}</span>
          <span class="text-[#6b7280] ml-auto font-mono text-[11px]">${obj.columns.length} cols</span>
        </label>
      `;
    })
    .join("");
}

function renderQueryTabs(queries = []) {
  state.lastQueries = queries;
  state.activeQueryTab = 0;
  const tabsEl = document.getElementById("query-tabs");
  const codeEl = document.getElementById("generated-query-code");
  const joinNote = document.getElementById("join-note");

  if (!queries.length) {
    tabsEl.innerHTML = "";
    codeEl.textContent = "-- No query generated";
    joinNote.classList.add("hidden");
    return;
  }

  joinNote.classList.toggle("hidden", queries.length < 2);

  tabsEl.innerHTML = queries
    .map((q, idx) => {
      const engine = ENGINE_LABELS[q.dialect || q._engine] || (q.sql ? "SQL" : "MongoDB");
      const active = idx === state.activeQueryTab;
      return `
        <button data-qidx="${idx}" class="qtab-btn pb-2 -mb-px font-medium ${
          active ? "text-[#111827] border-b-2 border-[#111827]" : "text-[#6b7280] hover:text-[#111827]"
        }">${engine}</button>
      `;
    })
    .join("");

  const showActiveQuery = () => {
    const q = state.lastQueries[state.activeQueryTab];
    if (!q) return;
    codeEl.textContent = q.sql ? q.sql : JSON.stringify(q, null, 2);
    tabsEl.querySelectorAll(".qtab-btn").forEach((btn, idx) => {
      const active = idx === state.activeQueryTab;
      btn.className = active
        ? "qtab-btn pb-2 -mb-px font-medium text-[#111827] border-b-2 border-[#111827]"
        : "qtab-btn pb-2 -mb-px font-medium text-[#6b7280] hover:text-[#111827]";
    });
  };

  tabsEl.querySelectorAll(".qtab-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.activeQueryTab = Number(btn.dataset.qidx);
      showActiveQuery();
    });
  });

  showActiveQuery();
}

function renderVerifierPanel(verdict, safe) {
  const badge = document.getElementById("verifier-badge");
  const scoreNum = document.getElementById("verifier-score-number");
  const segmentsEl = document.getElementById("verifier-segments");
  const breakdownEl = document.getElementById("verifier-breakdown");
  const caveatBox = document.getElementById("verifier-caveat-box");

  if (!verdict) {
    badge.classList.remove("hidden");
    badge.textContent = safe ? "Completed" : "Blocked";
    badge.className = safe
      ? "text-[11px] font-medium px-2.5 py-0.5 rounded-full bg-[#f3f4f6] text-[#374151]"
      : "text-[11px] font-medium px-2.5 py-0.5 rounded-full bg-[#fef2f2] text-[#b91c1c]";
    scoreNum.textContent = "—";
    breakdownEl.innerHTML = `<div class="text-xs text-[#6b7280]">${safe ? "No verification score recorded." : "Stopped before execution."}</div>`;
    caveatBox.classList.add("hidden");
    return;
  }

  const score = Number(verdict.score || 0);
  scoreNum.textContent = score.toFixed(2);
  badge.classList.remove("hidden");
  if (verdict.ok && score >= 0.8) {
    badge.textContent = "Verified";
    badge.className = "text-[11px] font-medium px-2.5 py-0.5 rounded-full bg-[#ecfdf5] text-[#059669]";
  } else if (score >= 0.5) {
    badge.textContent = "Shown with a caveat";
    badge.className = "text-[11px] font-medium px-2.5 py-0.5 rounded-full bg-[#fef3c7] text-[#92400e]";
  } else {
    badge.textContent = "Low confidence";
    badge.className = "text-[11px] font-medium px-2.5 py-0.5 rounded-full bg-[#fef2f2] text-[#b91c1c]";
  }

  const labels = [
    { key: "intent_vs_query", title: "Question and query agree" },
    { key: "result_sanity", title: "Result has the right shape" },
    { key: "back_translation", title: "Plain-English read-back" },
    { key: "llm_judge", title: "Second opinion" },
  ];
  const shortTitles = ["Query", "Shape", "Read-back", "Second opinion"];
  const bd = verdict.breakdown || {};

  segmentsEl.innerHTML = labels
    .map((item, idx) => {
      const val = Number(bd[item.key] ?? score);
      const color = val >= 0.8 ? "bg-[#111827]" : val >= 0.5 ? "bg-[#b45309]" : "bg-[#b91c1c]";
      return `<div><div class="h-1.5 rounded-xs ${color}"></div><div class="text-[10px] text-[#6b7280] mt-1">${shortTitles[idx]}</div></div>`;
    })
    .join("");

  breakdownEl.innerHTML = labels
    .map((item) => {
      const val = Number(bd[item.key] ?? score);
      const ok = val >= 0.8;
      const icon = ok
        ? `<span class="w-4 h-4 rounded-full bg-[#111827] text-white text-[10px] flex items-center justify-center shrink-0 mt-0.5">✓</span>`
        : `<span class="w-4 h-4 rounded-full bg-[#b45309] text-white text-[10px] flex items-center justify-center shrink-0 mt-0.5">!</span>`;
      return `
        <div class="flex items-start gap-2.5">
          ${icon}
          <div>
            <div class="font-semibold text-[#111827]">${item.title}</div>
            <div class="text-[11px] text-[#6b7280]">Score: ${Math.round(val * 100)}%</div>
          </div>
        </div>
      `;
    })
    .join("");

  const reasons = verdict.reasons || [];
  if (reasons.length > 0 && (!verdict.ok || score < 0.85)) {
    caveatBox.classList.remove("hidden");
    caveatBox.textContent = reasons.join(" ");
  } else {
    caveatBox.classList.add("hidden");
  }
}

async function runQuery() {
  const question = document.getElementById("query-input").value.trim();
  if (!question) return;
  const btn = document.getElementById("run-query-btn");
  btn.disabled = true;
  btn.textContent = "Asking...";
  try {
    const data = await api("/api/query", {
      method: "POST",
      body: JSON.stringify({
        question,
        connection_ids: Array.from(state.selectedConnectionIds),
        show_pii: document.getElementById("show-pii-toggle").checked,
      }),
    });
    renderPipelineTrace(data.trace || []);
    document.getElementById("answer-text").textContent = data.answer || "No answer returned.";
    renderVerifierPanel(data.verdict, data.safe);
    renderQueryTabs(data.queries || []);
    renderResultsTable(data.columns || [], data.rows || [], data.row_count || 0);
  } catch (e) {
    document.getElementById("answer-text").textContent = `Error: ${e.message}`;
  } finally {
    btn.disabled = false;
    btn.textContent = "Ask";
  }
}

function renderResultsTable(columns, rows, rowCount) {
  state.lastResults = { columns, rows };
  document.getElementById("results-count-badge").textContent = `${rowCount} rows`;
  const thead = document.querySelector("#results-table thead");
  const tbody = document.querySelector("#results-table tbody");

  if (!columns.length) {
    thead.innerHTML = "";
    tbody.innerHTML = `<tr><td class="py-4 text-[#6b7280] text-xs">No tabular rows to display.</td></tr>`;
    return;
  }

  thead.innerHTML = `<tr>${columns.map((c) => `<th class="py-2.5 pr-4 font-medium whitespace-nowrap">${escapeHtml(c)}</th>`).join("")}</tr>`;
  tbody.innerHTML = rows
    .map(
      (r) => `
    <tr class="hover:bg-[#f9fafb]">
      ${columns
        .map((c) => {
          const val = r[c];
          return `<td class="py-2.5 pr-4 whitespace-nowrap">${val === null || val === undefined ? "<span class='text-[#9ca3af]'>NULL</span>" : escapeHtml(val)}</td>`;
        })
        .join("")}
    </tr>
  `
    )
    .join("");
}

function renderGlossaryConnSelect() {
  const sel = document.getElementById("glossary-conn-select");
  sel.innerHTML = state.connections.map((c) => `<option value="${c.connection_id}">${escapeHtml(c.name)}</option>`).join("");
}

async function loadMemory() {
  const [glossary, examples] = await Promise.all([api("/api/memory/glossary"), api("/api/memory/examples")]);
  document.getElementById("glossary-list").innerHTML =
    glossary
      .map(
        (g) => `
    <div class="p-3 rounded-md bg-[#f9fafb] border border-[#e5e7eb] flex items-center justify-between gap-2">
      <div>
        <div class="font-mono text-xs font-semibold text-[#111827]">${escapeHtml(g.term)}</div>
        <div class="font-mono text-[11px] text-[#4b5563]">${escapeHtml(g.definition)}</div>
      </div>
      <button data-id="${g.id}" class="del-glossary-btn text-[#b91c1c] hover:underline text-xs font-medium">Delete</button>
    </div>
  `
      )
      .join("") || `<div class="text-xs text-[#6b7280]">No glossary terms yet.</div>`;

  document.querySelectorAll(".del-glossary-btn").forEach((b) => {
    b.addEventListener("click", async () => {
      await api(`/api/memory/glossary/${b.dataset.id}`, { method: "DELETE" });
      loadMemory();
    });
  });

  document.getElementById("examples-list").innerHTML =
    examples
      .map(
        (ex) => `
    <div class="p-3 rounded-md bg-[#f9fafb] border border-[#e5e7eb] flex flex-col gap-2">
      <div class="flex items-center justify-between">
        <span class="text-[11px] font-medium px-2 py-0.5 rounded-full bg-white border border-[#e5e7eb] text-[#374151]">${escapeHtml(ex.status.toUpperCase())}</span>
        <span class="font-mono text-[11px] text-[#059669]">Score: ${ex.verifier_score.toFixed(2)}</span>
      </div>
      <div class="text-xs text-[#111827]">${escapeHtml(ex.question)}</div>
      <div class="flex gap-2">
        ${ex.status === "candidate" ? `<button data-id="${ex.id}" class="promote-ex-btn px-2.5 py-1 rounded bg-[#111827] text-white text-[11px] font-medium">Approve</button>` : ""}
        ${ex.status === "candidate" ? `<button data-id="${ex.id}" class="reject-ex-btn px-2.5 py-1 rounded border border-[#fecaca] bg-[#fef2f2] text-[#b91c1c] text-[11px] font-medium">Reject</button>` : ""}
      </div>
    </div>
  `
      )
      .join("") || `<div class="text-xs text-[#6b7280]">Run verified queries to populate candidate examples.</div>`;

  document.querySelectorAll(".promote-ex-btn").forEach((b) => {
    b.addEventListener("click", async () => {
      try {
        await api(`/api/memory/examples/${b.dataset.id}/promote`, { method: "POST" });
        loadMemory();
      } catch (e) {
        alert(e.message);
      }
    });
  });
  document.querySelectorAll(".reject-ex-btn").forEach((b) => {
    b.addEventListener("click", async () => {
      await api(`/api/memory/examples/${b.dataset.id}/reject`, { method: "POST" });
      loadMemory();
    });
  });
}

function classifyAuditOutcome(log) {
  const et = (log.event_type || "").toLowerCase();
  if (et.includes("block") || et.includes("reject") || et.includes("error")) return "blocked";
  if (et.includes("caveat") || et.includes("warn") || et.includes("retry")) return "caveat";
  return "ok";
}

function renderAuditTable() {
  const logs = state.auditLogs;
  const counts = { all: logs.length, ok: 0, caveat: 0, blocked: 0 };
  logs.forEach((l) => {
    counts[classifyAuditOutcome(l)] += 1;
  });

  const pillsEl = document.getElementById("audit-filter-pills");
  const filters = [
    { key: "all", label: `All ${counts.all}` },
    { key: "ok", label: `Verified ${counts.ok}` },
    { key: "caveat", label: `With caveat ${counts.caveat}` },
    { key: "blocked", label: `Blocked ${counts.blocked}` },
  ];
  pillsEl.innerHTML = filters
    .map((f) => {
      const active = state.auditFilter === f.key;
      return `<button data-af="${f.key}" class="audit-filter-btn px-3.5 py-1.5 rounded-full text-xs font-medium border transition-colors ${
        active ? "bg-[#111827] text-white border-[#111827]" : "bg-white text-[#374151] border-[#d1d5db] hover:bg-[#f9fafb]"
      }">${f.label}</button>`;
    })
    .join("");

  pillsEl.querySelectorAll(".audit-filter-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.auditFilter = btn.dataset.af;
      renderAuditTable();
    });
  });

  const filtered = state.auditFilter === "all" ? logs : logs.filter((l) => classifyAuditOutcome(l) === state.auditFilter);
  document.getElementById("audit-count-caption").textContent = `Showing ${filtered.length} of ${logs.length} events`;

  document.getElementById("audit-table-body").innerHTML =
    filtered
      .map((l) => {
        const outcome = classifyAuditOutcome(l);
        const badge =
          outcome === "blocked"
            ? `<span class="inline-flex items-center gap-1.5 text-[#b91c1c] font-medium"><span class="w-4 h-4 rounded-full bg-[#b91c1c] text-white text-[10px] inline-flex items-center justify-center">✕</span>${escapeHtml(l.event_type)}</span>`
            : outcome === "caveat"
            ? `<span class="inline-flex items-center gap-1.5 text-[#b45309] font-medium"><span class="w-4 h-4 rounded-full bg-[#b45309] text-white text-[10px] inline-flex items-center justify-center">!</span>${escapeHtml(l.event_type)}</span>`
            : `<span class="inline-flex items-center gap-1.5 text-[#111827] font-medium"><span class="w-4 h-4 rounded-full bg-[#111827] text-white text-[10px] inline-flex items-center justify-center">✓</span>${escapeHtml(l.event_type)}</span>`;
        return `
          <tr class="hover:bg-[#f9fafb]">
            <td class="py-3 px-4 text-[#6b7280] whitespace-nowrap">${new Date(l.created_at).toLocaleTimeString()}</td>
            <td class="py-3 px-4 text-[#111827]">${escapeHtml(l.summary)}</td>
            <td class="py-3 px-4 text-[#6b7280] font-mono text-[11px]">${escapeHtml(l.agent)}</td>
            <td class="py-3 px-4 whitespace-nowrap">${badge}</td>
          </tr>
        `;
      })
      .join("") || `<tr><td colspan="4" class="py-6 px-4 text-center text-xs text-[#6b7280]">No activity events yet.</td></tr>`;
}

async function loadAudit() {
  state.auditLogs = await api("/api/memory/audit");
  renderAuditTable();
}

document.addEventListener("DOMContentLoaded", async () => {
  document.querySelectorAll(".nav-btn").forEach((btn) => {
    btn.addEventListener("click", () => switchView(btn.dataset.view));
  });
  document.getElementById("sidebar-connect-btn").addEventListener("click", () => switchView("connections"));

  document.querySelectorAll(".example-q-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.getElementById("query-input").value = btn.dataset.q;
      runQuery();
    });
  });

  document.getElementById("run-query-btn").addEventListener("click", runQuery);
  document.getElementById("query-input").addEventListener("keydown", (e) => {
    if (e.key === "Enter") runQuery();
  });
  document.getElementById("copy-query-btn").addEventListener("click", () => {
    navigator.clipboard.writeText(document.getElementById("generated-query-code").textContent);
  });
  document.getElementById("copy-snippet-btn").addEventListener("click", () => {
    navigator.clipboard.writeText(document.getElementById("readonly-sql-snippet").textContent);
  });

  document.getElementById("export-csv-btn").addEventListener("click", () => {
    const { columns, rows } = state.lastResults;
    if (!columns.length) return;
    const csv = [columns.join(","), ...rows.map((r) => columns.map((c) => JSON.stringify(r[c] ?? "")).join(","))].join("\n");
    const blob = new Blob([csv], { type: "text/csv" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = "query_results.csv";
    a.click();
  });

  document.getElementById("save-allowlist-btn").addEventListener("click", async () => {
    const cid = state.activeAllowlistConnId;
    if (!cid) return;
    const allowlist = {};
    document.querySelectorAll(".allowlist-obj-cb:checked").forEach((cb) => {
      allowlist[cb.dataset.obj] = ["*"];
    });
    await api(`/api/connections/${cid}/allowlist`, {
      method: "PUT",
      body: JSON.stringify({ allowlist }),
    });
    await loadConnections();
  });

  document.getElementById("add-conn-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const fd = new FormData(e.target);
    const errEl = document.getElementById("add-conn-error");
    errEl.classList.add("hidden");
    try {
      await api("/api/connections", {
        method: "POST",
        body: JSON.stringify({
          name: fd.get("name"),
          engine: fd.get("engine"),
          host: fd.get("host") || null,
          port: fd.get("port") ? Number(fd.get("port")) : null,
          database: fd.get("database"),
          username: fd.get("username") || null,
          password: fd.get("password") || null,
        }),
      });
      e.target.reset();
      await loadConnections();
    } catch (err) {
      errEl.textContent = err.message;
      errEl.classList.remove("hidden");
    }
  });

  document.getElementById("glossary-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    await api("/api/memory/glossary", {
      method: "POST",
      body: JSON.stringify({
        connection_id: document.getElementById("glossary-conn-select").value,
        term: document.getElementById("glossary-term-input").value,
        definition: document.getElementById("glossary-def-input").value,
      }),
    });
    e.target.reset();
    loadMemory();
  });

  document.getElementById("refresh-audit-btn").addEventListener("click", loadAudit);

  renderPipelineTrace([]);
  renderVerifierPanel(null, true);
  await loadConnections();
});
