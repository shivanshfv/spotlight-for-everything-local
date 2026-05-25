(() => {
  "use strict";

  const $ = sel => document.querySelector(sel);
  const $$ = sel => Array.from(document.querySelectorAll(sel));

  const KIND_COLORS = {
    pdf: "#f0883e",
    note: "#7ee787",
    code: "#58a6ff",
    screenshot: "#a371f7",
    image: "#56d4dd",
    bookmark: "#d29922",
  };

  const state = {
    q: "",
    kinds: new Set(),
    tag: "",
    view: "list",
    debounceTimer: null,
  };

  // ---------- search ----------
  function scheduleSearch() {
    clearTimeout(state.debounceTimer);
    state.debounceTimer = setTimeout(runSearch, 140);
  }

  async function runSearch() {
    const q = state.q.trim();
    const empty = $("#empty");
    const results = $("#results");
    if (!q) { results.innerHTML = ""; empty.style.display = "block"; return; }
    empty.style.display = "none";

    const params = new URLSearchParams();
    params.set("q", q);
    state.kinds.forEach(k => params.append("kind", k));
    if (state.tag) params.set("tag", state.tag);

    try {
      const res = await fetch(`/api/search?${params.toString()}`);
      const data = await res.json();
      if (data.error) { results.innerHTML = `<div class="empty">FTS error: ${escapeHtml(data.error)}</div>`; return; }
      renderResults(data.results || []);
    } catch (err) {
      results.innerHTML = `<div class="empty">request failed: ${escapeHtml(err.message)}</div>`;
    }
  }

  function escapeHtml(s) {
    return String(s).replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;","\"":"&quot;","'":"&#39;"}[c]));
  }

  // FTS5 snippet has unescaped <mark> tags. Escape everything else, then unescape the marks.
  function renderSnippet(s) {
    if (!s) return "";
    return escapeHtml(s).replace(/&lt;mark&gt;/g, "<mark>").replace(/&lt;\/mark&gt;/g, "</mark>");
  }

  function fmtDate(ts) {
    if (!ts) return "";
    const d = new Date(ts * 1000);
    return d.toLocaleDateString(undefined, { year: "numeric", month: "short", day: "numeric" });
  }

  function renderResults(items) {
    const results = $("#results");
    if (items.length === 0) {
      results.innerHTML = `<div class="empty">No results for "<strong>${escapeHtml(state.q)}</strong>".</div>`;
      return;
    }
    results.innerHTML = items.map(r => `
      <div class="result" data-id="${r.id}" data-path="${escapeHtml(r.path)}">
        <h3>${escapeHtml(r.title || r.path)}</h3>
        <div class="meta">
          <span class="kind" style="color:${KIND_COLORS[r.kind] || '#e6edf3'}">${r.kind}</span>
          <span>${fmtDate(r.modified_at)}</span>
        </div>
        <div class="snippet">${renderSnippet(r.snippet)}</div>
        <div class="path">${escapeHtml(r.path)}</div>
        ${r.tags?.length ? `<div class="tags">${r.tags.map(t => `<span class="tag">${escapeHtml(t)}</span>`).join("")}</div>` : ""}
        <div class="actions">
          <button data-action="open">Open</button>
          <input data-action="tag-input" placeholder="add tag…" />
          <button data-action="add-tag">+ tag</button>
        </div>
      </div>
    `).join("");
  }

  // ---------- result actions ----------
  $("#results").addEventListener("click", async (e) => {
    const card = e.target.closest(".result");
    if (!card) return;
    const action = e.target.dataset.action;
    const id = card.dataset.id;
    const path = card.dataset.path;

    if (action === "open") {
      await fetch("/api/open", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ path }) });
    } else if (action === "add-tag") {
      const input = card.querySelector('input[data-action="tag-input"]');
      const tag = (input.value || "").trim();
      if (!tag) return;
      const res = await fetch(`/api/documents/${id}/tags`, {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ tag }),
      });
      const data = await res.json();
      input.value = "";
      const tagsDiv = card.querySelector(".tags") || (() => {
        const d = document.createElement("div"); d.className = "tags"; card.querySelector(".path").after(d); return d;
      })();
      tagsDiv.innerHTML = (data.tags || []).map(t => `<span class="tag">${escapeHtml(t)}</span>`).join("");
    } else if (action === "tag-input") {
      // allow Enter to submit
    }
  });

  $("#results").addEventListener("keydown", (e) => {
    if (e.key !== "Enter") return;
    if (e.target.dataset?.action === "tag-input") {
      e.preventDefault();
      const card = e.target.closest(".result");
      card.querySelector('button[data-action="add-tag"]').click();
    }
  });

  // ---------- filters ----------
  $("#q").addEventListener("input", e => { state.q = e.target.value; scheduleSearch(); });

  $$("#kind-filters input").forEach(cb => {
    cb.addEventListener("change", () => {
      if (cb.checked) state.kinds.add(cb.value);
      else state.kinds.delete(cb.value);
      runSearch();
    });
  });

  $$("#tag-filters input").forEach(r => {
    r.addEventListener("change", () => { state.tag = r.value; runSearch(); });
  });

  // ---------- view toggle ----------
  $$(".view-toggle button").forEach(b => {
    b.addEventListener("click", () => {
      $$(".view-toggle button").forEach(x => x.classList.remove("active"));
      b.classList.add("active");
      const v = b.dataset.view;
      state.view = v;
      $("#list-view").classList.toggle("active", v === "list");
      $("#graph-view").classList.toggle("active", v === "graph");
      if (v === "graph") loadGraph();
    });
  });

  // ---------- graph ----------
  let cy = null;
  async function loadGraph() {
    const res = await fetch("/api/graph?limit=200");
    const data = await res.json();
    const nodes = data.nodes.map(n => ({
      data: { id: String(n.id), label: n.title || n.path.split("/").pop(), kind: n.kind, path: n.path, color: KIND_COLORS[n.kind] || "#e6edf3" },
    }));
    const seen = new Set();
    const edges = data.edges
      .filter(e => {
        const key = `${e.source}-${e.target}`;
        if (seen.has(key)) return false;
        seen.add(key); return true;
      })
      .map(e => ({ data: { id: `e${e.source}-${e.target}`, source: String(e.source), target: String(e.target), kind: e.kind } }));

    if (cy) cy.destroy();
    cy = cytoscape({
      container: $("#graph-canvas"),
      elements: [...nodes, ...edges],
      style: [
        { selector: "node", style: {
          "background-color": "data(color)", "label": "data(label)",
          "color": "#e6edf3", "font-size": "10px", "font-family": "-apple-system, sans-serif",
          "text-valign": "bottom", "text-margin-y": 4,
          "text-outline-color": "#0e1116", "text-outline-width": 2,
          "width": 22, "height": 22,
        }},
        { selector: "edge", style: {
          "curve-style": "bezier", "width": 1, "line-color": "#3a4250",
          "opacity": 0.5,
        }},
        { selector: "edge[kind^='tag:']", style: { "line-color": "#a371f7", "opacity": 0.7 } },
        { selector: "edge[kind='sibling']", style: { "line-color": "#3a4250", "line-style": "dashed" } },
      ],
      layout: { name: "cose", animate: false, idealEdgeLength: 80, nodeRepulsion: 8000 },
    });

    cy.on("tap", "node", evt => {
      const p = evt.target.data("path");
      fetch("/api/open", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ path: p }) });
    });
  }

  // ---------- focus search on / ----------
  document.addEventListener("keydown", e => {
    if (e.key === "/" && document.activeElement.tagName !== "INPUT") {
      e.preventDefault();
      $("#q").focus();
    }
  });
})();
