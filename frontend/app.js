const state = {
  connections: [],
  selectedConnectionIds: new Set(),
  lastResults: { columns: [], rows: [] },
  activeAllowlistConnId: null,
};

const PIPELINE_NODES = [
  { id: "guard", label: "Input Guard" },
  { id: "planner", label: "Planner" },
  { id: "schema", label: "Schema RAG" },
  { id: "sql_agent", label: "SQL/Mongo Gen" },
  { id: "validator", label: "Validator" },
  { id: "executor", label: "Executor" },
  { id: "verifier", label: "Verifier" },
  { id: "composer", label: "Composer" },
  { id: "output_guard", label: "Output Guard" },
];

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
  document.getElementById("header-active-view").textContent = viewName;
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
      ? "nav-btn flex items-center gap-3 px-3 py-2 rounded text-left text-sm font-medium bg-surface-container-high text-on-surface"
      : "nav-btn flex items-center gap-3 px-3 py-2 rounded text-left text-sm text-on-surface-variant hover:bg-surface-container hover:text-on-surface transition-colors";
  });
  if (viewName === "memory") loadMemory();
  if (viewName === "audit") loadAudit();
}

function renderPipelineTrace(trace = []) {
  const container = document.getElementById("pipeline-trace-bar");
  const byNode = {};
  trace.forEach((t) => {
    const key = t.node === "mongo_agent" ? "sql_agent" : t.node;
    byNode[key] = t;
  });

  container.innerHTML = PIPELINE_NODES.map((n) => {
    const item = byNode[n.id];
    let border = "border-[#232f48]";
    let dot = "bg-outline-variant";
    let meta = "pending";
    if (item) {
      if (item.status === "ok") {
        border = "border-tertiary/40";
        dot = "bg-tertiary";
      } else if (item.status === "blocked") {
        border = "border-error/50";
        dot = "bg-error";
      } else {
        border = "border-amber-400/50";
        dot = "bg-amber-400";
      }
      meta = `${item.duration_ms}ms`;
    }
    return `
      <div class="p-2 rounded bg-surface-container-lowest border ${border} flex flex-col gap-1" title="${item ? item.summary : ""}">
        <div class="flex items-center justify-between">
          <span class="w-1.5 h-1.5 rounded-full ${dot}"></span>
          <span class="font-mono text-[10px] text-outline">${meta}</span>
        </div>
        <div class="font-mono text-[11px] text-on-surface truncate">${n.label}</div>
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
  renderConnectionPills();
  renderConnectionsGrid();
  renderGlossaryConnSelect();
}

function renderSidebarConnections() {
  document.getElementById("sidebar-conn-count").textContent = `${state.connections.length} Live`;
  const el = document.getElementById("sidebar-connections");
  el.innerHTML = state.connections.map((c) => `
    <div class="flex items-center justify-between p-2 rounded bg-surface-container-low border border-[#232f48]">
      <div class="min-w-0">
        <div class="font-mono text-xs text-on-surface truncate">${c.name}</div>
        <div class="font-mono text-[10px] text-outline-variant uppercase">${c.engine}</div>
      </div>
      <span class="w-2 h-2 rounded-full bg-tertiary shrink-0"></span>
    </div>
  `).join("");
}

function renderConnectionPills() {
  const el = document.getElementById("connection-selector-pills");
  el.innerHTML = `<span class="font-mono text-[11px] text-outline mr-1">Target DBs:</span>` + state.connections.map((c) => {
    const active = state.selectedConnectionIds.has(c.connection_id);
    return `
      <button data-cid="${c.connection_id}" class="conn-pill px-2.5 py-1 rounded font-mono text-[11px] border transition-colors ${
        active
          ? "bg-[#6366f1]/20 border-[#6366f1] text-primary"
          : "bg-surface-container-lowest border-[#232f48] text-outline hover:text-on-surface"
      }">
        ${c.name} (${c.engine})
      </button>
    `;
  }).join("");

  el.querySelectorAll(".conn-pill").forEach((btn) => {
    btn.addEventListener("click", () => {
      const cid = btn.dataset.cid;
      if (state.selectedConnectionIds.has(cid)) {
        if (state.selectedConnectionIds.size > 1) state.selectedConnectionIds.delete(cid);
      } else {
        state.selectedConnectionIds.add(cid);
      }
      renderConnectionPills();
    });
  });
}

function renderConnectionsGrid() {
  const grid = document.getElementById("connections-grid");
  grid.innerHTML = state.connections.map((c) => `
    <div class="bg-surface-container border border-[#232f48] rounded-lg p-4 flex flex-col gap-3">
      <div class="flex items-start justify-between">
        <div>
          <div class="text-sm font-semibold text-on-surface">${c.name}</div>
          <div class="font-mono text-[11px] text-outline">${c.engine.toUpperCase()} • ${c.database}</div>
        </div>
        <span class="font-mono text-[10px] px-2 py-0.5 rounded ${c.is_read_only ? "bg-tertiary/15 text-tertiary" : "bg-amber-400/15 text-amber-400"}">
          ${c.is_read_only ? "READ-ONLY" : "WRITE-ACK"}
        </span>
      </div>
      <div class="font-mono text-[11px] text-outline-variant">
        Objects: ${c.discovered_objects.length} • Permitted: ${Object.keys(c.allowlist).length} • Hash: ${c.schema_hash}
      </div>
      <div class="flex items-center gap-2 pt-2 border-t border-[#232f48]">
        <button data-cid="${c.connection_id}" class="edit-allowlist-btn px-2.5 py-1 rounded bg-surface-container-high hover:bg-[#2d3449] font-mono text-[11px]">Allowlist</button>
        <button data-cid="${c.connection_id}" class="test-conn-btn px-2.5 py-1 rounded bg-surface-container-low border border-[#232f48] font-mono text-[11px]">Test</button>
        <button data-cid="${c.connection_id}" class="del-conn-btn px-2.5 py-1 rounded bg-error-container/30 text-error font-mono text-[11px] ml-auto">Delete</button>
      </div>
    </div>
  `).join("");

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
  items.innerHTML = conn.discovered_objects.map((obj) => {
    const checked = Boolean(conn.allowlist[obj.name]);
    return `
      <label class="flex items-center gap-2 p-2 rounded bg-surface-container-lowest border border-[#232f48] cursor-pointer text-xs font-mono">
        <input type="checkbox" class="allowlist-obj-cb accent-[#4edea3]" data-obj="${obj.name}" ${checked ? "checked" : ""} />
        <span class="truncate">${obj.name}</span>
        <span class="text-outline-variant ml-auto">${obj.columns.length} cols</span>
      </label>
    `;
  }).join("");
}

async function runQuery() {
  const question = document.getElementById("query-input").value.trim();
  if (!question) return;
  const btn = document.getElementById("run-query-btn");
  btn.disabled = true;
  btn.textContent = "Running...";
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

    const badge = document.getElementById("verifier-badge");
    const breakdown = document.getElementById("verifier-breakdown");
    if (data.verdict) {
      badge.textContent = `Score ${data.verdict.score.toFixed(2)} (${data.verdict.ok ? "Verified" : "Unverified"})`;
      badge.className = data.verdict.ok
        ? "font-mono text-xs px-2 py-0.5 rounded bg-tertiary/20 text-tertiary"
        : "font-mono text-xs px-2 py-0.5 rounded bg-amber-400/20 text-amber-400";
      breakdown.classList.remove("hidden");
      breakdown.innerHTML = Object.entries(data.verdict.breakdown || {}).map(([k, v]) => `
        <div class="font-mono text-[11px] flex justify-between bg-surface-container-lowest px-2 py-1 rounded">
          <span class="text-outline">${k}</span>
          <span class="text-on-surface">${Math.round(v * 100)}%</span>
        </div>
      `).join("");
    } else {
      badge.textContent = data.safe ? "Completed" : "Blocked";
      breakdown.classList.add("hidden");
    }

    const qText = (data.queries || []).map((q) => q.sql ? q.sql : JSON.stringify(q, null, 2)).join("\n\n");
    document.getElementById("generated-query-code").textContent = qText || "-- No query generated";

    renderResultsTable(data.columns || [], data.rows || [], data.row_count || 0);
  } catch (e) {
    document.getElementById("answer-text").textContent = `Error: ${e.message}`;
  } finally {
    btn.disabled = false;
    btn.innerHTML = `<span class="material-symbols-outlined text-[16px]">play_arrow</span><span>Run Query</span>`;
  }
}

function renderResultsTable(columns, rows, rowCount) {
  state.lastResults = { columns, rows };
  document.getElementById("results-count-badge").textContent = `${rowCount} rows`;
  const thead = document.querySelector("#results-table thead");
  const tbody = document.querySelector("#results-table tbody");

  if (!columns.length) {
    thead.innerHTML = "";
    tbody.innerHTML = `<tr><td class="p-4 text-outline font-mono text-xs">No tabular rows to display.</td></tr>`;
    return;
  }

  thead.innerHTML = `<tr>${columns.map((c) => `<th class="p-2.5 whitespace-nowrap">${c}</th>`).join("")}</tr>`;
  tbody.innerHTML = rows.map((r) => `
    <tr class="hover:bg-[#1c263e]">
      ${columns.map((c) => `<td class="p-2.5 font-mono text-xs whitespace-nowrap">${r[c] ?? "<span class='text-outline-variant'>NULL</span>"}</td>`).join("")}
    </tr>
  `).join("");
}

function renderGlossaryConnSelect() {
  const sel = document.getElementById("glossary-conn-select");
  sel.innerHTML = state.connections.map((c) => `<option value="${c.connection_id}">${c.name}</option>`).join("");
}

async function loadMemory() {
  const [glossary, examples] = await Promise.all([api("/api/memory/glossary"), api("/api/memory/examples")]);
  document.getElementById("glossary-list").innerHTML = glossary.map((g) => `
    <div class="p-2.5 rounded bg-surface-container-lowest border border-[#232f48] flex items-center justify-between gap-2">
      <div>
        <div class="font-mono text-xs text-primary">${g.term}</div>
        <div class="font-mono text-[11px] text-on-surface-variant">${g.definition}</div>
      </div>
      <button data-id="${g.id}" class="del-glossary-btn text-error font-mono text-[11px]">Delete</button>
    </div>
  `).join("") || `<div class="text-xs text-outline">No glossary terms yet.</div>`;

  document.querySelectorAll(".del-glossary-btn").forEach((b) => {
    b.addEventListener("click", async () => {
      await api(`/api/memory/glossary/${b.dataset.id}`, { method: "DELETE" });
      loadMemory();
    });
  });

  document.getElementById("examples-list").innerHTML = examples.map((ex) => `
    <div class="p-3 rounded bg-surface-container-lowest border border-[#232f48] flex flex-col gap-2">
      <div class="flex items-center justify-between">
        <span class="font-mono text-[10px] px-1.5 py-0.5 rounded bg-surface-container-high text-secondary">${ex.status.toUpperCase()}</span>
        <span class="font-mono text-[11px] text-tertiary">Score: ${ex.verifier_score.toFixed(2)}</span>
      </div>
      <div class="text-xs text-on-surface">${ex.question}</div>
      <div class="flex gap-2">
        ${ex.status === "candidate" ? `<button data-id="${ex.id}" class="promote-ex-btn px-2 py-1 rounded bg-tertiary/20 text-tertiary font-mono text-[11px]">Approve</button>` : ""}
        ${ex.status === "candidate" ? `<button data-id="${ex.id}" class="reject-ex-btn px-2 py-1 rounded bg-error-container/30 text-error font-mono text-[11px]">Reject</button>` : ""}
      </div>
    </div>
  `).join("") || `<div class="text-xs text-outline">Run verified queries to populate candidate examples.</div>`;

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

async function loadAudit() {
  const logs = await api("/api/memory/audit");
  document.getElementById("audit-table-body").innerHTML = logs.map((l) => `
    <tr>
      <td class="p-2.5 text-outline">${new Date(l.created_at).toLocaleTimeString()}</td>
      <td class="p-2.5 text-secondary">${l.event_type}</td>
      <td class="p-2.5 text-primary">${l.agent}</td>
      <td class="p-2.5 text-on-surface">${l.summary}</td>
    </tr>
  `).join("");
}

document.addEventListener("DOMContentLoaded", async () => {
  document.querySelectorAll(".nav-btn").forEach((btn) => {
    btn.addEventListener("click", () => switchView(btn.dataset.view));
  });
  document.getElementById("run-query-btn").addEventListener("click", runQuery);
  document.getElementById("query-input").addEventListener("keydown", (e) => {
    if (e.key === "Enter") runQuery();
  });
  document.getElementById("copy-query-btn").addEventListener("click", () => {
    navigator.clipboard.writeText(document.getElementById("generated-query-code").textContent);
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

  const modal = document.getElementById("add-conn-modal");
  document.getElementById("open-add-conn-btn").addEventListener("click", () => {
    modal.classList.remove("hidden");
    modal.classList.add("flex");
  });
  ["close-add-conn-btn", "cancel-add-conn-btn"].forEach((id) => {
    document.getElementById(id).addEventListener("click", () => {
      modal.classList.add("hidden");
      modal.classList.remove("flex");
    });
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
      modal.classList.add("hidden");
      modal.classList.remove("flex");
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
  await loadConnections();
});
