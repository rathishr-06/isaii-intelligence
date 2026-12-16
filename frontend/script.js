/* Isaii Intelligence dashboard.
 *
 * Rules this file follows:
 *  - Every number shown comes from an API response. Nothing is simulated.
 *  - Stage status changes only when GET /api/runs/{id} reports it (polling).
 *  - All server text is inserted with textContent / DOM nodes, never innerHTML.
 */
"use strict";

// =========================================================== helpers
const $ = (id) => document.getElementById(id);
const SVGNS = "http://www.w3.org/2000/svg";

function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === null || v === undefined || v === false) continue;
    if (k === "class") node.className = v;
    else if (k === "text") node.textContent = v;
    else if (k.startsWith("on")) node.addEventListener(k.slice(2), v);
    else if (k === "dataset") Object.assign(node.dataset, v);
    else node.setAttribute(k, v === true ? "" : v);
  }
  for (const c of children.flat()) {
    if (c === null || c === undefined || c === false) continue;
    node.append(c instanceof Node ? c : document.createTextNode(String(c)));
  }
  return node;
}

function svgEl(tag, attrs = {}, ...children) {
  const node = document.createElementNS(SVGNS, tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v === null || v === undefined) continue;
    if (k === "text") node.textContent = v;
    else if (k.startsWith("on")) node.addEventListener(k.slice(2), v);
    else node.setAttribute(k, v);
  }
  children.flat().forEach((c) => c && node.append(c));
  return node;
}

function replace(node, ...children) {
  node.replaceChildren(...children.flat().filter((c) => c !== null && c !== undefined && c !== false));
}

async function api(path, options = {}) {
  const opts = { ...options };
  if (opts.json !== undefined) {
    opts.body = JSON.stringify(opts.json);
    opts.headers = { "Content-Type": "application/json", ...(opts.headers || {}) };
    delete opts.json;
  }
  let res;
  try {
    res = await fetch(path, opts);
  } catch (e) {
    throw new Error("Cannot reach the backend. Is the server running?");
  }
  let body = null;
  try { body = await res.json(); } catch (_) { /* non-JSON */ }
  if (!res.ok) {
    let msg = `HTTP ${res.status}`;
    if (body?.error?.message) msg = body.error.message;
    else if (typeof body?.detail === "string") msg = body.detail;
    else if (Array.isArray(body?.detail)) msg = body.detail.map((d) => `${(d.loc || []).slice(1).join(".")}: ${d.msg}`).join("; ");
    const err = new Error(msg);
    err.status = res.status;
    throw err;
  }
  return body;
}

const fmt = {
  ms(v) {
    if (v === null || v === undefined) return "—";
    if (v >= 1000) return `${(v / 1000).toFixed(2)} s`;
    if (v >= 100) return `${v.toFixed(0)} ms`;
    return `${v.toFixed(1)} ms`;
  },
  num(v, d = 0) { return v === null || v === undefined ? "—" : Number(v).toLocaleString(undefined, { maximumFractionDigits: d, minimumFractionDigits: d }); },
  bytes(b) {
    if (b === null || b === undefined) return "—";
    if (b < 1024) return `${b} B`;
    if (b < 1048576) return `${(b / 1024).toFixed(1)} KB`;
    return `${(b / 1048576).toFixed(2)} MB`;
  },
  score(v) { return v === null || v === undefined ? "—" : Number(v).toFixed(4); },
  time(iso) { return iso ? new Date(iso).toLocaleTimeString() : "—"; },
  pct(v) { return v === null || v === undefined ? "—" : `${(v * 100).toFixed(1)}%`; },
};

const ICONS = { completed: "✓", accepted: "✓", ok: "✓", failed: "✕", rejected: "✕", bad: "✕", running: "●",
  pending: "○", skipped: "–", warn: "!" };

function pill(status, label) {
  return el("span", { class: `pill ${status}` }, el("span", { class: "ic", "aria-hidden": "true", text: ICONS[status] || "•" }), label || status);
}

function tile(label, value, note, small) {
  return el("div", { class: "tile" },
    el("div", { class: "tile-label", text: label }),
    el("div", { class: `tile-value${small ? " small-val" : ""}`, text: value }),
    note ? el("div", { class: "tile-note", text: note }) : null);
}

function kv(obj) {
  const dl = el("dl", { class: "kv" });
  for (const [k, v] of Object.entries(obj)) {
    dl.append(el("dt", { text: k }), el("dd", { text: typeof v === "object" && v !== null ? JSON.stringify(v) : String(v ?? "—") }));
  }
  return dl;
}

function table(headers, rows, opts = {}) {
  const thead = el("thead", {}, el("tr", {}, headers.map((h) => el("th", { class: h.num ? "num" : null, text: h.label ?? h }))));
  const tbody = el("tbody");
  rows.forEach((r, i) => {
    const tr = el("tr", { class: opts.onRow ? "clickable" : null, tabindex: opts.onRow ? "0" : null });
    r.forEach((cell, j) => tr.append(el("td", { class: headers[j]?.num ? "num" : null }, cell instanceof Node ? cell : String(cell ?? "—"))));
    if (opts.onRow) {
      tr.addEventListener("click", () => opts.onRow(i, tr));
      tr.addEventListener("keydown", (e) => { if (e.key === "Enter") opts.onRow(i, tr); });
    }
    tbody.append(tr);
  });
  return el("div", { class: "table-wrap" }, el("table", {}, thead, tbody));
}

let toastTimer;
function toast(msg, isError = false) {
  const t = $("toast");
  t.textContent = msg;
  t.className = `toast${isError ? " error" : ""}`;
  t.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { t.hidden = true; }, isError ? 7000 : 3500);
}

const tooltip = {
  show(evt, title, lines) {
    const t = $("tooltip");
    replace(t, el("strong", { text: title }), ...lines.map((l) => el("div", { text: l })));
    t.hidden = false;
    this.move(evt);
  },
  move(evt) {
    const t = $("tooltip");
    const x = Math.min(evt.clientX + 14, window.innerWidth - t.offsetWidth - 8);
    const y = Math.min(evt.clientY + 14, window.innerHeight - t.offsetHeight - 8);
    t.style.left = `${x}px`;
    t.style.top = `${y}px`;
  },
  hide() { $("tooltip").hidden = true; },
};

function errBox(msg) { return el("div", { class: "err-box", role: "alert", text: msg }); }
function short(s, n = 60) { s = String(s ?? ""); return s.length > n ? `${s.slice(0, n - 1)}…` : s; }

async function pollRun(runId, onUpdate, intervalMs = 400) {
  // Polls the real run record until the backend reports it finished.
  for (;;) {
    const run = await api(`/api/runs/${runId}`);
    onUpdate(run);
    if (run.status !== "running") return run;
    await new Promise((r) => setTimeout(r, intervalMs));
  }
}

// =========================================================== stage metadata
const STAGE_LABELS = {
  extraction: "Document extraction", crawling: "Website crawling", preprocessing: "Text preprocessing",
  chunking: "Text chunking", embedding: "Embedding generation", vector_storage: "ChromaDB storage",
  question_received: "User question", input_validation: "Input validation",
  question_classification: "Question classification", query_embedding: "Query embedding",
  semantic_retrieval: "Semantic retrieval", relevance_filtering: "Relevance filtering",
  duplicate_filtering: "Duplicate filtering", context_construction: "Context construction",
  llm_generation: "LLM generation", citation_extraction: "Citation validation", final_answer: "Final answer",
};
const INGEST_STAGES = ["extraction", "preprocessing", "chunking", "embedding", "vector_storage"];
const QUERY_STAGES = ["question_received", "input_validation", "question_classification", "query_embedding",
  "semantic_retrieval", "relevance_filtering", "duplicate_filtering", "context_construction", "llm_generation",
  "citation_extraction", "final_answer"];
const label = (name) => STAGE_LABELS[name] || name.replace(/_/g, " ");

function stageSummary(st) {
  const o = st.output || {};
  if (st.status === "failed") return st.error || "failed";
  if (st.status === "skipped") return o.reason ? `Skipped: ${o.reason}` : "Skipped";
  if (st.status === "pending") return "Waiting";
  if (st.status === "running") return "Running…";
  switch (st.name) {
    case "extraction": return `${o.filename} · ${o.file_format?.toUpperCase()} · ${fmt.bytes(o.file_size_bytes)} · ${fmt.num(o.extracted_chars)} chars · pages: ${o.page_count ?? "n/a"}${o.duplicate ? " · DUPLICATE (already indexed)" : ""}`;
    case "crawling": return `${o.pages_fetched} page(s) fetched, ${o.pages_skipped} skipped (limit ${o.max_pages})`;
    case "preprocessing": return `${fmt.num(o.original_chars)} → ${fmt.num(o.cleaned_chars)} chars`;
    case "chunking": return `${o.total_chunks} chunks · avg ${fmt.num(o.avg_chunk_chars, 1)} chars · size ${o.config?.chunk_size} / overlap ${o.config?.chunk_overlap}`;
    case "embedding": return `${o.vectors_generated} vectors × ${o.dimensions} dims · ${o.model}`;
    case "vector_storage": return `${o.records_written} records written to "${o.collection}" (${o.collection_count_before} → ${o.collection_count_after})`;
    case "question_received": return `${o.chars} characters`;
    case "input_validation": return "Valid";
    case "question_classification": return `${o.category} (${o.method})`;
    case "query_embedding": return `${o.vector?.dimensions} dims · ${o.model}`;
    case "semantic_retrieval": return `${o.candidate_count} candidates (k=${o.k}) from ${o.collection_count} records`;
    case "relevance_filtering": return `${o.passed} ≥ ${o.threshold}, ${o.rejected} rejected`;
    case "duplicate_filtering": return `${o.accepted} accepted, ${o.rejected} rejected (max ${o.max_context_chunks})`;
    case "context_construction": return `${fmt.num(o.context_chars)} chars, ${(o.source_labels || []).length} source(s)${o.truncated ? ", truncated" : ""}`;
    case "llm_generation": return o.latency_ms !== undefined ? `${o.model} · ${fmt.ms(o.latency_ms)}${o.usage?.completion_tokens ? ` · ${o.usage.completion_tokens} tokens` : ""}` : `${o.model}`;
    case "citation_extraction": return `${o.valid_count} valid, ${o.invalid_count} invalid citation(s)`;
    case "final_answer": return `Outcome: ${o.outcome}`;
    default: return o.outcome ? `Outcome: ${o.outcome}${o.error ? ` (${o.error})` : ""}` : "";
  }
}

function renderStageList(container, run) {
  replace(container, run.stages.map((st, i) =>
    el("div", { class: `stage-row ${st.status}` },
      el("span", { class: "num", text: String(i + 1).padStart(2, "0") }),
      el("span", { class: "name", text: label(st.name) }),
      pill(st.status),
      el("span", { class: "dur", text: fmt.ms(st.duration_ms) }),
      el("span", { class: "detail", text: stageSummary(st) }))));
}

// =========================================================== state & routing
const state = {
  config: null,
  lastQuery: null,   // full run record of the current query
  lastIngest: null,  // full run record of the latest ingestion/crawl
  preview: null,     // last /debug/chunks or /api/preview/text response
  previewFile: null,
  selectedStage: null,
  selectedChunk: null,
  vsOffset: 0,
  vsLimit: 20,
};

const LOADERS = {
  overview: loadOverview, vectors: loadVectors, performance: loadPerformance, system: loadSystem,
  retrieval: renderRetrieval, context: renderContext, pipeline: renderPipeline,
};

function route() {
  const id = (location.hash || "#overview").slice(1);
  const section = document.getElementById(id);
  if (!section || !section.classList.contains("section")) { location.hash = "#overview"; return; }
  document.querySelectorAll(".section").forEach((s) => { s.hidden = s !== section; });
  document.querySelectorAll("nav a").forEach((a) => a.classList.toggle("active", a.dataset.section === id));
  $("sectionTitle").textContent = section.dataset.title;
  $("sidebar").classList.remove("open");
  const loader = LOADERS[id];
  if (loader) Promise.resolve(loader()).catch((e) => toast(e.message, true));
}

// =========================================================== top status
function backendNote(h, key) {
  const o = h?.model_backend || (h ? { ...h.ollama, label: "Ollama", provider: "ollama" } : null);
  if (!o) return "backend unreachable";
  if (!o.reachable) return `${o.label} unreachable`;
  if (o.provider === "gemini") return o[key] ? "available in the Gemini API" : "not listed by the Gemini API";
  return o[key] ? "available in Ollama" : "not pulled in Ollama";
}

async function refreshTopStatus() {
  try {
    const h = await api("/health");
    const o = h.model_backend || { ...h.ollama, label: "Ollama", provider: "ollama" };
    const missing = o.provider === "gemini" ? " not listed" : " not pulled";
    replace($("topStatus"),
      pill(o.reachable ? "ok" : "bad", o.reachable ? `${o.label} connected` : `${o.label} unreachable`),
      o.reachable ? pill(o.llm_model_present ? "ok" : "warn", `LLM ${h.models.llm}${o.llm_model_present ? "" : missing}`) : null,
      pill(h.vector_store.ok ? "ok" : "bad", `${fmt.num(h.vector_store.record_count)} vector records`));
    return h;
  } catch (e) {
    replace($("topStatus"), pill("bad", "Backend unreachable"));
    return null;
  }
}

// =========================================================== 1. overview
async function loadOverview() {
  const [h, stats, runs] = await Promise.all([refreshTopStatus(), api("/api/vectorstore/stats"), api("/api/runs?limit=8")]);
  const cfg = state.config;
  replace($("overviewTiles"),
    tile("Vector records", fmt.num(stats.record_count), `collection "${stats.collection_name}"`),
    tile("Indexed documents", fmt.num(stats.document_count), Object.entries(stats.records_by_source_type).map(([k, v]) => `${k}: ${v}`).join(" · ") || "none yet"),
    tile("Embedding dimensions", stats.embedding_dimensions ?? "—", stats.embedding_dimensions ? "read from a stored vector" : "no vectors stored yet"),
    tile("LLM", cfg?.llm_model ?? "—", backendNote(h, "llm_model_present"), true),
    tile("Embedding model", cfg?.embedding_model ?? "—", backendNote(h, "embedding_model_present"), true),
    tile("Relevance threshold", cfg ? cfg.relevance_threshold.toFixed(2) : "—", `top-k ${cfg?.retrieval_k}, max ${cfg?.max_context_chunks} chunks`));
  if (stats.embedding_models_in_store && Object.keys(stats.embedding_models_in_store).length > 1) {
    $("overviewTiles").append(el("div", { class: "warn-box", text: `Warning: the store contains vectors from more than one embedding model (${Object.keys(stats.embedding_models_in_store).join(", ")}). Similarity scores across models are meaningless.` }));
  }
  const steps = ["Document / Website", ...INGEST_STAGES.slice(1).map(label), "User query", ...QUERY_STAGES.slice(3).map(label)];
  replace($("overviewFlow"), steps.flatMap((s, i) => [i ? el("span", { class: "arr", text: "→" }) : null, el("span", { class: "step", text: s })]));
  renderRunsTable($("overviewRuns"), runs.runs);
}

function renderRunsTable(container, runs) {
  if (!runs.length) { replace(container, el("p", { class: "muted", text: "No runs yet since the server started." })); return; }
  replace(container, table(
    ["Time", "Kind", "Label", "Status", { label: "Duration", num: true }],
    runs.map((r) => [fmt.time(r.created_at), r.kind, short(r.label, 48), pill(r.status), fmt.ms(r.duration_ms)]),
    { onRow: (i) => openRun(runs[i]) }));
}

async function openRun(summary) {
  const run = await api(`/api/runs/${summary.run_id}`);
  if (run.kind === "query") { state.lastQuery = run; location.hash = "#pipeline"; renderPipeline(); }
  else if (run.kind === "ingestion" || run.kind === "crawl") { state.lastIngest = run; location.hash = "#ingestion"; renderIngestRun(run); }
  else if (run.kind === "evaluation") { location.hash = "#evaluation"; renderEvalRun(run); }
  else toast(`${run.kind} run: ${run.status}`);
}

// =========================================================== 2. ingestion
function renderIngestRun(run) {
  $("ingestRunLabel").textContent = `· ${run.kind} · ${short(run.label, 60)} · ${run.status}`;
  renderStageList($("ingestStages"), run);
  const box = $("ingestResult");
  if (run.status === "running") { replace(box); return; }
  if (run.status === "failed") { replace(box, errBox(run.error)); return; }
  const r = run.result || {};
  if (run.kind === "crawl") {
    replace(box, el("h3", { text: "Pages" }), table(["URL", "Title", "Status", { label: "Chunks", num: true }],
      (r.pages || []).map((p) => [p.url, short(p.title, 40), p.status, p.chunks ?? "—"])),
    (r.pages_skipped || []).length ? el("details", {}, el("summary", { text: `${r.pages_skipped.length} skipped URL(s)` }),
      table(["URL", "Reason"], r.pages_skipped.map((s) => [s.url, s.reason]))) : null);
  } else if (r.status === "duplicate") {
    replace(box, el("div", { class: "warn-box", text: r.message }));
  } else {
    const warnings = r.extraction?.warnings || [];
    replace(box,
      el("div", { class: "form-row" }, pill("ok", `Indexed ${r.chunks_indexed} chunks`), el("code", { text: r.document_id })),
      warnings.length ? el("div", { class: "warn-box" }, warnings.map((w) => el("div", { text: w }))) : null);
  }
}

async function startIngestRun(promise) {
  location.hash = "#ingestion";
  try {
    const { run_id } = await promise;
    const run = await pollRun(run_id, (r) => { state.lastIngest = r; renderIngestRun(r); });
    if (run.status === "completed") toast("Ingestion finished.");
    else toast(`Ingestion failed: ${run.error}`, true);
    refreshTopStatus();
  } catch (e) { toast(e.message, true); }
}

function setupIngestion() {
  $("uploadForm").addEventListener("submit", (e) => {
    e.preventDefault();
    const f = $("uploadFile").files[0];
    if (!f) return;
    const fd = new FormData();
    fd.append("file", f);
    startIngestRun(api("/api/runs/upload", { method: "POST", body: fd }));
  });
  $("crawlForm").addEventListener("submit", (e) => {
    e.preventDefault();
    startIngestRun(api("/api/runs/crawl", { method: "POST", json: { url: $("crawlUrl").value.trim(), max_pages: Number($("crawlPages").value) } }));
  });
  $("ingestKbBtn").addEventListener("click", async () => {
    const btn = $("ingestKbBtn");
    btn.disabled = true;
    replace($("ingestStages"), el("p", { class: "muted", text: "Indexing the knowledge folder (waiting for the backend)…" }));
    try {
      const r = await api("/ingest", { method: "POST" });
      $("ingestRunLabel").textContent = "· knowledge folder";
      replace($("ingestStages"), el("p", { text: `${r.files_found} supported file(s) found.` }));
      replace($("ingestResult"),
        r.results.length ? table(["File", "Status", { label: "Chunks", num: true }, "Document ID"],
          r.results.map((x) => [x.filename, x.status, x.chunks_indexed, x.document_id]),
          { onRow: (i) => openRun({ run_id: r.results[i].run_id }) }) : null,
        r.errors.map((x) => errBox(`${x.file}: ${x.error}`)));
      refreshTopStatus();
    } catch (err) { toast(err.message, true); } finally { btn.disabled = false; }
  });
}

// =========================================================== 3/4. preview (preprocessing + chunks)
async function runPreview({ file, text, size, overlap }) {
  let res;
  if (file) {
    const fd = new FormData();
    fd.append("file", file);
    if (size) fd.append("chunk_size", size);
    if (overlap !== "" && overlap !== null && overlap !== undefined) fd.append("chunk_overlap", overlap);
    res = await api("/debug/chunks", { method: "POST", body: fd });
  } else {
    res = await api("/api/preview/text", { method: "POST", json: { text, chunk_size: size ? Number(size) : null, chunk_overlap: overlap !== "" ? Number(overlap) : null } });
  }
  state.preview = res;
  state.previewFile = file || null;
  state.selectedChunk = null;
  renderPreprocessing();
  renderChunks();
  return res;
}

function renderPreprocessing() {
  const p = state.preview;
  $("preEmpty").hidden = !!p;
  $("preBody").hidden = !p;
  if (!p) return;
  const pre = p.preprocessing;
  replace($("preTiles"),
    tile("File", p.extraction.filename, `${p.extraction.file_format.toUpperCase()} · ${fmt.bytes(p.extraction.file_size_bytes)}`, true),
    tile("Pages", p.extraction.page_count ?? "n/a", p.extraction.page_count ? "from the PDF" : "format has no fixed pages"),
    tile("Characters before", fmt.num(pre.original_chars)),
    tile("Characters after", fmt.num(pre.cleaned_chars), `${fmt.num(pre.removed_chars)} removed`),
    tile("Extraction time", fmt.ms(p.extraction.duration_ms)),
    tile("Preprocessing time", fmt.ms(pre.duration_ms)));
  replace($("preOps"), table(["Operation", "What it does", { label: "Chars before", num: true }, { label: "Chars after", num: true }, "Effect"],
    pre.operations.map((o) => [o.name, o.description,
      o.chars_before !== undefined ? fmt.num(o.chars_before) : "—",
      o.chars_after !== undefined ? fmt.num(o.chars_after) : (o.pages_removed !== undefined ? `${o.pages_removed} page(s) dropped` : "—"),
      pill(o.changed ? "completed" : "skipped", o.changed ? "changed text" : "no change")])));
  $("preOriginal").textContent = pre.original_text;
  $("preCleaned").textContent = pre.cleaned_text;
  $("preTruncNote").hidden = !pre.text_truncated_for_display;
  if (p.extraction.warnings?.length) $("preOps").prepend(el("div", { class: "warn-box" }, p.extraction.warnings.map((w) => el("div", { text: w }))));
}

function renderChunks() {
  const p = state.preview;
  $("chunkEmpty").hidden = !!p;
  $("chunkBody").hidden = !p;
  if (!p) return;
  const s = p.chunking;
  const tokNote = s.tokenizer.available ? `${s.tokenizer.encoding} (approximate)` : "tokenizer unavailable";
  replace($("chunkTiles"),
    tile("Total chunks", fmt.num(s.total_chunks)),
    tile("Avg chunk size", `${fmt.num(s.avg_chunk_chars, 1)} chars`, `min ${s.min_chunk_chars} · max ${s.max_chunk_chars}`),
    tile("Total tokens", s.total_tokens === null ? "unavailable" : fmt.num(s.total_tokens), tokNote),
    tile("Avg tokens / chunk", s.avg_tokens === null ? "unavailable" : fmt.num(s.avg_tokens, 1), s.avg_tokens === null ? (s.tokenizer.error || "") : `min ${s.min_tokens} · max ${s.max_tokens}`),
    tile("Configured size / overlap", `${s.config.chunk_size} / ${s.config.chunk_overlap}`, `${s.config.length_unit}, ${s.config.source_type}`, true),
    tile("Measured avg overlap", `${fmt.num(s.avg_actual_overlap_chars, 1)} chars`, "from real start positions"),
    tile("Chunking time", fmt.ms(s.duration_ms)),
    tile("Already indexed?", p.already_indexed ? "Yes" : "No", "same file hash in ChromaDB", true));
  const pages = [...new Set(p.chunks.map((c) => c.page).filter((x) => x !== null))];
  replace($("chunkPage"), el("option", { value: "", text: "All pages" }), pages.map((pg) => el("option", { value: pg, text: `Page ${pg}` })));
  $("chunkPage").disabled = pages.length === 0;
  $("chunkIndexBtn").hidden = !state.previewFile || p.already_indexed;
  renderTimeline();
  renderChunkCards();
  renderChunkDetail();
}

function renderTimeline() {
  const chunks = state.preview.chunks.filter((c) => c.global_start !== null);
  const box = $("chunkTimeline");
  if (!chunks.length) { replace(box, el("p", { class: "muted", text: "No position data." })); return; }
  const total = Math.max(...chunks.map((c) => c.global_end));
  const width = Math.max(box.clientWidth || 900, Math.min(chunks.length * 26, 4000));
  const laneH = 18, gap = 6, top = 6, axisH = 22;
  const h = top + 2 * (laneH + gap) + axisH;
  const x = (v) => (v / total) * (width - 2);
  const s = svgEl("svg", { width, height: h, role: "img", "aria-label": `Timeline of ${chunks.length} chunks over ${total} characters` });
  // overlaps first (under the bars)
  chunks.forEach((c, i) => {
    const n = chunks[i + 1];
    if (n && c.overlap_with_next_chars > 0) {
      s.append(svgEl("rect", { x: x(n.global_start), y: top, width: Math.max(1, x(c.global_end) - x(n.global_start)), height: 2 * laneH + gap, fill: "rgba(251,179,21,0.22)" }));
    }
  });
  chunks.forEach((c, i) => {
    const lane = i % 2;
    const y = top + lane * (laneH + gap);
    const g = svgEl("g", { class: "row" });
    const sel = state.selectedChunk === c.chunk_index;
    g.append(svgEl("rect", { class: `bar${sel ? " sel" : ""}`, x: x(c.global_start) + 1, y, width: Math.max(2, x(c.global_end) - x(c.global_start) - 2), height: laneH, rx: 4 }));
    const hit = svgEl("rect", { class: "hit", x: x(c.global_start), y: y - 2, width: Math.max(6, x(c.global_end) - x(c.global_start)), height: laneH + 4, tabindex: 0 });
    hit.addEventListener("mousemove", (e) => tooltip.show(e, `Chunk #${c.chunk_index}`, [`chars ${c.global_start}–${c.global_end} (${c.char_count})`, `overlap prev ${c.overlap_with_prev_chars} · next ${c.overlap_with_next_chars}`, c.page !== null ? `page ${c.page}` : ""]));
    hit.addEventListener("mouseleave", () => tooltip.hide());
    hit.addEventListener("click", () => selectChunk(c.chunk_index));
    g.append(hit);
    s.append(g);
  });
  const axisY = top + 2 * (laneH + gap) + 2;
  s.append(svgEl("line", { class: "axis", x1: 0, x2: width, y1: axisY, y2: axisY }));
  for (let t = 0; t <= 4; t++) {
    const v = Math.round((total * t) / 4);
    s.append(svgEl("text", { x: Math.min(Math.max(x(v), 2), width - 40), y: axisY + 15, text: `${fmt.num(v)} ch` }));
  }
  replace(box, s, el("div", { class: "legend-row" },
    el("span", { class: "muted small", text: "Blue bars = chunks (alternating lanes) · shaded amber = measured overlap between neighbours · click to inspect" })));
}

function filteredChunks() {
  const q = $("chunkSearch").value.trim().toLowerCase();
  const pg = $("chunkPage").value;
  const sort = $("chunkSort").value;
  let list = state.preview.chunks.filter((c) => (!q || c.text.toLowerCase().includes(q)) && (pg === "" || String(c.page) === pg));
  const tok = (c) => c.token_count ?? -1;
  if (sort === "tokens_desc") list = [...list].sort((a, b) => tok(b) - tok(a));
  if (sort === "tokens_asc") list = [...list].sort((a, b) => tok(a) - tok(b));
  if (sort === "chars_desc") list = [...list].sort((a, b) => b.char_count - a.char_count);
  return list;
}

function renderChunkCards() {
  const list = filteredChunks();
  const max = state.preview.chunking.config.chunk_size;
  $("chunkCount").textContent = `${list.length} of ${state.preview.chunks.length} chunks`;
  replace($("chunkCards"), list.map((c) => {
    const bar = el("span");
    bar.style.width = `${Math.min(100, (c.char_count / max) * 100)}%`;
    return el("button", { class: `chunk-card${state.selectedChunk === c.chunk_index ? " selected" : ""}`, type: "button", onclick: () => selectChunk(c.chunk_index) },
      el("div", { class: "meta" }, el("span", { text: `#${c.chunk_index}` }), c.page !== null ? el("span", { text: `p.${c.page}` }) : null,
        el("span", { text: `${c.char_count} ch` }), el("span", { text: c.token_count === null ? "tokens n/a" : `${c.token_count} tok` })),
      el("div", { class: "preview", text: c.text }),
      el("div", { class: "sizebar", title: `${c.char_count} of ${max} max characters` }, bar));
  }));
}

function selectChunk(idx) {
  state.selectedChunk = idx;
  renderChunkCards();
  renderTimeline();
  renderChunkDetail();
}

function highlightOverlap(text, prevN, nextN, query) {
  // Returns DOM nodes: overlap with previous/next chunk wrapped in <mark class="ov">.
  const nodes = [];
  const head = text.slice(0, prevN);
  const tailStart = Math.max(prevN, text.length - nextN);
  const mid = text.slice(prevN, tailStart);
  const tail = text.slice(tailStart);
  if (head) nodes.push(el("mark", { class: "ov", title: "Overlaps the previous chunk", text: head }));
  nodes.push(...highlightQuery(mid, query));
  if (tail) nodes.push(el("mark", { class: "ov", title: "Overlaps the next chunk", text: tail }));
  return nodes;
}

function highlightQuery(text, q) {
  if (!q) return [document.createTextNode(text)];
  const out = [];
  const lower = text.toLowerCase();
  let i = 0;
  for (;;) {
    const j = lower.indexOf(q, i);
    if (j < 0) { out.push(document.createTextNode(text.slice(i))); break; }
    out.push(document.createTextNode(text.slice(i, j)), el("mark", { class: "hit", text: text.slice(j, j + q.length) }));
    i = j + q.length;
  }
  return out;
}

function renderChunkDetail() {
  const box = $("chunkDetail");
  const chunks = state.preview?.chunks || [];
  const c = chunks.find((x) => x.chunk_index === state.selectedChunk);
  if (!c) { replace(box, el("p", { class: "muted", text: "Select a chunk to inspect it." })); return; }
  const prev = chunks.find((x) => x.chunk_index === c.chunk_index - 1);
  const next = chunks.find((x) => x.chunk_index === c.chunk_index + 1);
  const q = $("chunkSearch").value.trim().toLowerCase();
  replace(box,
    el("div", { class: "form-row" },
      el("h2", { text: `Chunk #${c.chunk_index}` }),
      el("button", { class: "btn small", type: "button", disabled: !prev, onclick: () => selectChunk(c.chunk_index - 1) }, "← Prev"),
      el("button", { class: "btn small", type: "button", disabled: !next, onclick: () => selectChunk(c.chunk_index + 1) }, "Next →")),
    kv({ chunk_id: c.chunk_id, page: c.page ?? "n/a", characters: c.char_count, tokens: c.token_count ?? "unavailable",
      start_index_in_page: c.start_index ?? "not located", document_range: c.global_start !== null ? `${c.global_start}–${c.global_end}` : "—",
      overlap_with_previous: `${c.overlap_with_prev_chars} chars`, overlap_with_next: `${c.overlap_with_next_chars} chars` }),
    el("h3", { text: "Full text" }),
    el("pre", { class: "textbox" }, highlightOverlap(c.text, c.overlap_with_prev_chars, c.overlap_with_next_chars, q)),
    el("p", { class: "muted small", text: "Highlighted = text shared with the neighbouring chunk (the overlap)." }),
    prev ? el("div", {}, el("h3", { text: `Compare with previous (#${prev.chunk_index}): end of previous chunk` }),
      el("pre", { class: "textbox" }, highlightOverlap(prev.text.slice(-Math.max(200, c.overlap_with_prev_chars)), 0, c.overlap_with_prev_chars, ""))) : null,
    next ? el("div", {}, el("h3", { text: `Compare with next (#${next.chunk_index}): start of next chunk` }),
      el("pre", { class: "textbox" }, highlightOverlap(next.text.slice(0, Math.max(200, c.overlap_with_next_chars)), c.overlap_with_next_chars, 0, ""))) : null,
    el("h3", { text: "Metadata (as it would be stored in ChromaDB)" }),
    el("pre", { class: "textbox", text: JSON.stringify(c.metadata, null, 2) }));
}

function setupChunks() {
  document.querySelectorAll('input[name="chunkSrc"]').forEach((r) => r.addEventListener("change", () => {
    const text = document.querySelector('input[name="chunkSrc"]:checked').value === "text";
    $("chunkText").hidden = !text;
    $("chunkFile").hidden = text;
  }));
  $("chunkForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const useText = document.querySelector('input[name="chunkSrc"]:checked').value === "text";
    const file = useText ? null : $("chunkFile").files[0];
    const text = useText ? $("chunkText").value : null;
    if (!file && !text?.trim()) { toast("Choose a file or paste text first.", true); return; }
    try { await runPreview({ file, text, size: $("chunkSize").value, overlap: $("chunkOverlap").value }); }
    catch (err) { toast(err.message, true); }
  });
  ["input", "change"].forEach((ev) => {
    $("chunkSearch").addEventListener(ev, () => { renderChunkCards(); renderChunkDetail(); });
  });
  $("chunkPage").addEventListener("change", renderChunkCards);
  $("chunkSort").addEventListener("change", renderChunkCards);
  $("chunkIndexBtn").addEventListener("click", () => {
    if (!state.previewFile) return;
    const fd = new FormData();
    fd.append("file", state.previewFile);
    startIngestRun(api("/api/runs/upload", { method: "POST", body: fd }));
  });
  $("preForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const f = $("preFile").files[0];
    if (!f) return;
    try { await runPreview({ file: f }); } catch (err) { toast(err.message, true); }
  });
}

// =========================================================== 5. embeddings
function vectorChart(vec, caption) {
  // Diverging bars around zero for the REAL sample values returned by the API.
  const vals = vec.sample_values;
  const w = Math.max(320, vals.length * 30), h = 170, mid = 85, pad = 6;
  const maxAbs = Math.max(...vals.map(Math.abs), 1e-9);
  const bw = (w - pad * 2) / vals.length;
  const s = svgEl("svg", { width: w, height: h + 18, role: "img", "aria-label": caption });
  s.append(svgEl("line", { class: "axis", x1: 0, x2: w, y1: mid, y2: mid }));
  vals.forEach((v, i) => {
    const bh = (Math.abs(v) / maxAbs) * (mid - 10);
    const x = pad + i * bw + 2;
    const y = v >= 0 ? mid - bh : mid;
    s.append(svgEl("rect", { class: `bar${v < 0 ? " neg" : ""}`, x, y, width: Math.max(2, bw - 4), height: Math.max(1, bh), rx: 2 }));
    const hit = svgEl("rect", { class: "hit", x: pad + i * bw, y: 0, width: bw, height: h });
    hit.addEventListener("mousemove", (e) => tooltip.show(e, v.toFixed(6), [`dimension ${i}`]));
    hit.addEventListener("mouseleave", () => tooltip.hide());
    s.append(hit);
    if (vals.length <= 32 && i % 4 === 0) s.append(svgEl("text", { x: x, y: h + 14, text: String(i) }));
  });
  return el("div", { class: "chart" }, s,
    el("p", { class: "muted small", text: `${caption}. Blue = positive, red = negative. Showing the first ${vals.length} of ${vec.dimensions} real values.` }),
    el("details", { class: "table-view" }, el("summary", { text: "Table view" }),
      table(["Dimension", { label: "Value", num: true }], vals.map((v, i) => [i, v.toFixed(6)]))));
}

function setupEmbeddings() {
  $("embForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const mode = document.querySelector('input[name="embMode"]:checked').value;
    replace($("embResult"), el("p", { class: "muted", text: "Calling the embedding model…" }));
    try {
      const r = await api("/api/embeddings/inspect", { method: "POST", json: { text: $("embText").value, mode } });
      replace($("embResult"),
        el("div", { class: "tiles" },
          tile("Model", r.model, `mode: ${r.mode}`, true),
          tile("Dimensions", r.vector.dimensions),
          tile("Duration", fmt.ms(r.duration_ms), "measured on the server"),
          tile("L2 norm", r.vector.l2_norm.toFixed(4), `min ${r.vector.min} · max ${r.vector.max}`)),
        el("p", { class: "muted small" }, "Text actually sent to the model: ", el("code", { text: `${r.prefix_applied}${short($("embText").value, 80)}` })),
        vectorChart(r.vector, "First values of the embedding"),
        el("p", { class: "muted small", text: `Vector as returned: [${r.vector.sample_values.slice(0, 6).join(", ")}, …] (${r.vector.dimensions} numbers)` }));
    } catch (err) { replace($("embResult"), errBox(err.message)); }
  });
  $("cmpForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    replace($("cmpResult"), el("p", { class: "muted", text: "Embedding both texts…" }));
    try {
      const r = await api("/api/embeddings/compare", { method: "POST", json: { text_a: $("cmpA").value, text_b: $("cmpB").value } });
      replace($("cmpResult"),
        el("div", { class: "tiles" },
          tile("Cosine similarity", r.cosine_similarity.toFixed(4), "range −1 … 1, higher = closer meaning"),
          tile("Cosine distance", (1 - r.cosine_similarity).toFixed(4), "what ChromaDB reports (lower = closer)"),
          tile("Would pass threshold?", r.cosine_similarity >= state.config.relevance_threshold ? "Yes" : "No", `threshold ${state.config.relevance_threshold}`),
          tile("Duration", fmt.ms(r.duration_ms), r.model, true)),
        el("p", { class: "muted small", text: "Text A is embedded as a question (search_query prefix), text B as a document chunk (search_document prefix), exactly as during retrieval." }));
    } catch (err) { replace($("cmpResult"), errBox(err.message)); }
  });
}

// =========================================================== 6. vector DB
async function loadVectors() {
  const [stats, docs, facets] = await Promise.all([api("/api/vectorstore/stats"), api("/api/vectorstore/documents"), api("/api/vectorstore/facets")]);
  replace($("vsTiles"),
    tile("Collection", stats.collection_name, stats.storage, true),
    tile("Vector records", fmt.num(stats.record_count)),
    tile("Documents", fmt.num(stats.document_count)),
    tile("Embedding dimensions", stats.embedding_dimensions ?? "—"),
    tile("Distance metric", stats.distance_metric, stats.distance_metric_matches_config ? "matches config" : "differs from config!", true),
    tile("Embedding models in store", Object.keys(stats.embedding_models_in_store).join(", ") || "—", "", true));
  if (!docs.documents.length) replace($("vsDocs"), el("p", { class: "muted", text: "Nothing indexed yet." }));
  else replace($("vsDocs"), table(["Source", "Type", "Document ID", { label: "Chunks", num: true }, { label: "Pages", num: true }, "Ingested", ""],
    docs.documents.map((d) => [short(d.source, 60), d.source_type, d.document_id, d.chunk_count, d.page_count ?? "—", d.ingested_at ?? "—",
      el("button", { class: "btn small danger", type: "button", onclick: (e) => { e.stopPropagation(); deleteDocument(d); } }, "Delete…")])));
  const fill = (sel, values, anyLabel) => {
    const cur = sel.value;
    replace(sel, el("option", { value: "", text: anyLabel }), (values || []).map((v) => el("option", { value: v, text: short(v, 60) })));
    sel.value = (values || []).includes(cur) ? cur : "";
  };
  fill($("vsSource"), facets.source_type, "Any source type");
  fill($("vsFilename"), [...(facets.filename || []), ...(facets.url || [])], "Any filename / URL");
  fill($("vsDocId"), facets.document_id, "Any document");
  await loadRecords();
}

async function deleteDocument(d) {
  const typed = window.prompt(`This permanently deletes ${d.chunk_count} vector record(s) of "${d.source}".\nType the document ID to confirm:\n${d.document_id}`);
  if (typed === null) return;
  if (typed.trim() !== d.document_id) { toast("Document ID did not match. Nothing was deleted.", true); return; }
  try {
    const r = await api(`/api/vectorstore/documents/${encodeURIComponent(d.document_id)}?confirm=${encodeURIComponent(typed.trim())}`, { method: "DELETE" });
    toast(`Deleted ${r.records_deleted} records.`);
    loadVectors();
    refreshTopStatus();
  } catch (e) { toast(e.message, true); }
}

async function loadRecords() {
  const p = new URLSearchParams({ offset: state.vsOffset, limit: state.vsLimit });
  if ($("vsSource").value) p.set("source_type", $("vsSource").value);
  const fv = $("vsFilename").value;
  if (fv) p.set(fv.startsWith("http") ? "url" : "filename", fv);
  if ($("vsDocId").value) p.set("document_id", $("vsDocId").value);
  if ($("vsChunkIdx").value !== "") p.set("chunk_index", $("vsChunkIdx").value);
  if ($("vsText").value.trim()) p.set("q", $("vsText").value.trim());
  const r = await api(`/api/vectorstore/records?${p}`);
  $("vsPageInfo").textContent = r.total ? `${r.offset + 1}–${r.offset + r.records.length} of ${r.total}` : "0 records";
  $("vsPrev").disabled = r.offset === 0;
  $("vsNext").disabled = r.offset + r.records.length >= r.total;
  if (!r.records.length) { replace($("vsRecords"), el("p", { class: "muted", text: "No matching records." })); return; }
  const wrap = table(["Chunk ID", "Source", { label: "Index", num: true }, { label: "Page", num: true }, { label: "Chars", num: true }, "Text", { label: "Dims", num: true }],
    r.records.map((x) => [x.chunk_id, short(x.metadata.filename || x.metadata.url, 40), x.metadata.chunk_index, x.metadata.page === -1 ? "—" : x.metadata.page,
      x.metadata.char_count ?? x.text.length, short(x.text, 90), x.vector.dimensions]),
    { onRow: (i, tr) => toggleRecord(r.records[i], tr) });
  replace($("vsRecords"), wrap);
}

async function toggleRecord(rec, tr) {
  if (tr.nextSibling?.classList?.contains("detail-row")) { tr.nextSibling.remove(); return; }
  const full = await api(`/api/vectorstore/records/${encodeURIComponent(rec.chunk_id)}`);
  const td = el("td", { colspan: "7" },
    el("div", { class: "grid-2" },
      el("div", {}, el("h3", { text: "Chunk text" }), el("pre", { class: "textbox", text: full.text }),
        el("h3", { text: "Metadata" }), el("pre", { class: "textbox", text: JSON.stringify(full.metadata, null, 2) })),
      el("div", {}, el("h3", { text: "Stored vector" }),
        kv({ dimensions: full.vector.dimensions, l2_norm: full.vector.l2_norm, min: full.vector.min, max: full.vector.max, mean: full.vector.mean }),
        vectorChart(full.vector, "First values of the stored embedding"))));
  tr.after(el("tr", { class: "detail-row" }, td));
}

function setupVectors() {
  $("vsFilter").addEventListener("submit", (e) => { e.preventDefault(); state.vsOffset = 0; loadRecords().catch((er) => toast(er.message, true)); });
  $("vsPrev").addEventListener("click", () => { state.vsOffset = Math.max(0, state.vsOffset - state.vsLimit); loadRecords(); });
  $("vsNext").addEventListener("click", () => { state.vsOffset += state.vsLimit; loadRecords(); });
}

// =========================================================== 9. pipeline & ask
function stageFromRun(run, name) {
  return run?.stages.find((s) => s.name === name) || { name, status: "pending", output: {}, duration_ms: null };
}

function renderPipeline() {
  const diag = $("pipeDiagram");
  const ingest = state.lastIngest;
  const q = state.lastQuery;
  const nodes = [];
  const group = (t) => el("div", { class: "pipe-group", text: t });
  const node = (st, run, key) => el("button", {
    class: `pipe-node ${st.status}${state.selectedStage === key ? " selected" : ""}`, type: "button",
    onclick: () => { state.selectedStage = key; renderPipeline(); },
  }, el("span", { text: label(st.name) }), pill(st.status), el("span", { class: "dur", text: fmt.ms(st.duration_ms) }));

  nodes.push(group(ingest ? `Indexing · latest run this session (${ingest.kind})` : "Indexing · no ingestion run this session"));
  const ingestNames = ingest?.kind === "crawl" ? ["crawling", ...INGEST_STAGES.slice(1)] : INGEST_STAGES;
  ingestNames.forEach((n, i) => { if (i) nodes.push(el("div", { class: "pipe-arrow" })); nodes.push(node(stageFromRun(ingest, n), ingest, `ingest:${n}`)); });
  nodes.push(group(q ? `Query · "${short(q.label, 40)}"` : "Query · no question asked yet"));
  QUERY_STAGES.forEach((n, i) => { if (i) nodes.push(el("div", { class: "pipe-arrow" })); nodes.push(node(stageFromRun(q, n), q, `query:${n}`)); });
  replace(diag, nodes);
  replace($("pipeLegend"), ["pending", "running", "completed", "skipped", "failed"].map((s) => pill(s)),
    q?.duration_ms ? el("span", { class: "muted small", text: `Total query time: ${fmt.ms(q.duration_ms)}` }) : null);
  renderStageInspector();
  renderAnswer();
}

function renderStageInspector() {
  const box = $("stageInspector");
  const key = state.selectedStage;
  if (!key) { replace(box, el("p", { class: "muted", text: "Select a stage to see exactly what the backend recorded for it." })); return; }
  const [kind, name] = key.split(":");
  const run = kind === "ingest" ? state.lastIngest : state.lastQuery;
  const st = stageFromRun(run, name);
  const o = st.output || {};
  const parts = [
    el("div", { class: "form-row" }, el("h2", { text: label(name) }), pill(st.status)),
    kv({ started: st.started_at ?? "—", finished: st.finished_at ?? "—", duration: fmt.ms(st.duration_ms), run_id: run?.run_id ?? "—" }),
  ];
  if (st.error) parts.push(errBox(st.error));
  if (!run) parts.push(el("p", { class: "muted", text: "No run yet for this part of the pipeline." }));
  if (name === "query_embedding" && o.vector) {
    parts.push(el("p", { class: "muted small" }, "Embedded text: ", el("code", { text: o.embedded_text })), vectorChart(o.vector, "Query embedding (first values)"));
  } else if (name === "embedding" && o.first_vector) {
    parts.push(el("h3", { text: `First chunk (${o.first_chunk_id})` }), el("pre", { class: "textbox", text: o.first_chunk_text }), vectorChart(o.first_vector, "Its embedding (first values)"));
  } else if (name === "semantic_retrieval" && o.ranked) {
    parts.push(el("p", { class: "muted small", text: o.scoring }), table(["Rank", "Chunk", { label: "Distance", num: true }, { label: "Relevance", num: true }],
      o.ranked.map((r) => [r.rank, r.chunk_id, fmt.score(r.distance), fmt.score(r.relevance)])),
    el("p", {}, el("a", { href: "#retrieval", text: "Open the Retrieval Inspector →" })));
  } else if (name === "llm_generation" && o.system_prompt) {
    parts.push(kv({ model: o.model, latency: fmt.ms(o.latency_ms), prompt_tokens: o.usage?.prompt_tokens ?? "not reported",
      completion_tokens: o.usage?.completion_tokens ?? "not reported", tokens_per_second: o.usage?.tokens_per_second ?? "not reported",
      usage_source: o.usage?.source ?? "—", streaming: o.streaming === false ? "no (single response)" : "—" }),
    el("h3", { text: "System prompt" }), el("pre", { class: "textbox", text: o.system_prompt }),
    el("h3", { text: "User prompt" }), el("pre", { class: "textbox", text: o.user_prompt }));
  } else if (name === "context_construction" && o.context !== undefined) {
    parts.push(el("pre", { class: "textbox", text: o.context }), el("p", {}, el("a", { href: "#context", text: "Open the Context Inspector →" })));
  } else if (name === "chunking" && o.total_chunks !== undefined) {
    parts.push(kv({ chunks: o.total_chunks, avg_chars: o.avg_chunk_chars, min_chars: o.min_chunk_chars, max_chars: o.max_chunk_chars,
      total_tokens: o.total_tokens ?? "unavailable", chunk_size: o.config?.chunk_size, chunk_overlap: o.config?.chunk_overlap, unit: o.config?.length_unit }));
  } else if (Object.keys(o).length) {
    parts.push(el("h3", { text: "Recorded output" }), el("pre", { class: "textbox", text: JSON.stringify(o, null, 2) }));
  }
  replace(box, parts);
}

function answerWithChips(answer, citations) {
  const valid = new Set(citations.filter((c) => c.valid).map((c) => c.label));
  const nodes = [];
  const re = /\[\s*(S\d+(?:\s*,\s*S?\d+)*)\s*\]/gi;
  let last = 0, m;
  while ((m = re.exec(answer))) {
    nodes.push(document.createTextNode(answer.slice(last, m.index)));
    m[1].split(",").map((p) => p.trim().toUpperCase()).map((p) => (p.startsWith("S") ? p : `S${p}`)).forEach((lab) => {
      nodes.push(el("button", { class: `cite-chip${valid.has(lab) ? "" : " invalid"}`, type: "button", title: valid.has(lab) ? "Show source" : "Not a real context label",
        onclick: () => { const t = document.getElementById(`cite-${lab}`); if (t) { t.scrollIntoView({ behavior: "smooth", block: "center" }); t.classList.add("flash"); setTimeout(() => t.classList.remove("flash"), 1200); } } }, lab));
    });
    last = re.lastIndex;
  }
  nodes.push(document.createTextNode(answer.slice(last)));
  return nodes;
}

const OUTCOMES = {
  answered: ["completed", "Answered from sources"],
  abstained_no_context: ["warn", "Abstained: no relevant context (LLM not called)"],
  abstained_by_llm: ["warn", "Abstained: LLM found no answer in context"],
  greeting: ["skipped", "Greeting: no retrieval"],
};

function renderAnswer() {
  const box = $("answerBox");
  const run = state.lastQuery;
  if (!run) { replace(box, el("p", { class: "muted", text: "Ask a question to see the answer and its citations." })); return; }
  if (run.status === "running") { replace(box, el("p", { class: "muted", text: "Waiting for the backend… (stages above update as they really complete)" })); return; }
  if (run.status === "failed") { replace(box, errBox(`Query failed: ${run.error}`)); return; }
  const r = run.result;
  const [oc, ol] = OUTCOMES[r.outcome] || ["skipped", r.outcome];
  const rep = r.citation_report;
  const gen = r.generation;
  replace(box,
    el("div", { class: "form-row" }, pill(oc, ol),
      gen ? el("span", { class: "muted small", text: `${gen.model} · ${fmt.ms(gen.latency_ms)}${gen.usage.completion_tokens ? ` · ${gen.usage.completion_tokens} tokens` : ""}${gen.usage.tokens_per_second ? ` · ${gen.usage.tokens_per_second} tok/s` : ""}` }) : null),
    el("div", { class: "answer-text" }, answerWithChips(r.answer, r.citations)),
    rep?.warnings?.length ? el("div", { class: "warn-box" }, rep.warnings.map((w) => el("div", { text: w }))) : null,
    r.citations.length ? el("h3", { text: "Citation inspector" }) : null,
    r.citations.map((c) => c.valid
      ? el("div", { class: "citation", id: `cite-${c.label}` },
        el("div", { class: "head" }, el("span", { class: "cite-chip", text: c.label }), pill("ok", "mapped to a real chunk"),
          el("strong", { text: short(c.source, 70) }), el("span", { class: "muted small", text: `${c.source_type}${c.page ? ` · page ${c.page}` : ""} · relevance ${fmt.score(c.relevance)} · ${c.chunk_id}` })),
        el("details", {}, el("summary", { class: "muted small", text: "Supporting chunk text" }), el("pre", { class: "textbox", text: c.supporting_text })))
      : el("div", { class: "citation", id: `cite-${c.label}` },
        el("div", { class: "head" }, el("span", { class: "cite-chip invalid", text: c.label }), pill("bad", "cannot be mapped")),
        el("div", { class: "muted", text: c.problem }))),
    rep?.uncited_sources?.length ? el("p", { class: "muted small", text: `Context sources not cited: ${rep.uncited_sources.join(", ")}` }) : null);
}

function setupAsk() {
  $("askForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const question = $("askInput").value.trim();
    if (!question) return;
    $("askBtn").disabled = true;
    try {
      const { run_id } = await api("/api/runs/chat", { method: "POST", json: { question } });
      if (!state.selectedStage || state.selectedStage.startsWith("ingest")) state.selectedStage = "query:semantic_retrieval";
      const run = await pollRun(run_id, (r) => { state.lastQuery = r; renderPipeline(); });
      if (run.status === "failed") toast(run.error, true);
    } catch (err) { toast(err.message, true); } finally { $("askBtn").disabled = false; }
  });
}

// =========================================================== 7. retrieval
function renderRetrieval() {
  const run = state.lastQuery;
  const r = run?.result;
  const ok = !!(r && r.retrieval && r.outcome !== "greeting");
  $("retEmpty").hidden = ok;
  $("retBody").hidden = !ok;
  if (!ok) {
    if (run?.status === "failed") replace($("retEmpty"), errBox(`Last query failed: ${run.error}`));
    return;
  }
  const cands = r.retrieval.candidates;
  const acc = cands.filter((c) => c.status === "accepted").length;
  replace($("retTiles"),
    tile("Query", short(r.question, 60), "", true),
    tile("Candidates", cands.length, `top-k = ${r.retrieval.k}`),
    tile("Accepted", acc), tile("Rejected", cands.length - acc),
    tile("Threshold", r.retrieval.threshold.toFixed(2), "minimum relevance"),
    tile("Metric", r.retrieval.distance_metric, "relevance = 1 − distance", true));
  if (!cands.length) { replace($("retChart"), el("p", { class: "muted", text: "The vector store returned no candidates (is anything indexed?)." })); replace($("retTable")); return; }
  // Horizontal bar chart: one row per candidate in rank order.
  const rowH = 30, left = 230, right = 150, top = 22;
  const width = Math.max(($("retChart").clientWidth || 800), 640);
  const plotW = width - left - right;
  const lo = Math.min(0, ...cands.map((c) => c.relevance));
  const x = (v) => left + ((v - lo) / (1 - lo)) * plotW;
  const h = top + cands.length * rowH + 26;
  const s = svgEl("svg", { width, height: h, role: "img", "aria-label": "Relevance score per retrieved candidate" });
  for (let t = 0; t <= 4; t++) {
    const v = lo + ((1 - lo) * t) / 4;
    s.append(svgEl("line", { class: "grid", x1: x(v), x2: x(v), y1: top, y2: h - 22 }), svgEl("text", { x: x(v) - 10, y: h - 6, text: v.toFixed(2) }));
  }
  cands.forEach((c, i) => {
    const y = top + i * rowH;
    const g = svgEl("g", { class: "row" });
    g.append(svgEl("text", { class: "ink", x: 4, y: y + 19, text: `#${c.rank} ${short(c.source, 22)}${c.page ? ` p.${c.page}` : ""}` }));
    const x0 = x(Math.max(lo, 0)), x1 = x(c.relevance);
    g.append(svgEl("rect", { class: `bar${c.status === "accepted" ? "" : " muted"}`, x: Math.min(x0, x1), y: y + 6, width: Math.max(2, Math.abs(x1 - x0)), height: rowH - 12, rx: 4 }));
    g.append(svgEl("text", { class: "ink", x: x(1) + 8, y: y + 19, text: `${c.relevance.toFixed(3)}  ${c.status === "accepted" ? "✓ accepted" : "✕ rejected"}` }));
    const hit = svgEl("rect", { class: "hit", x: 0, y, width, height: rowH });
    hit.addEventListener("mousemove", (e) => tooltip.show(e, `relevance ${c.relevance.toFixed(4)}`, [`distance ${c.distance.toFixed(4)}`, `${c.status}: ${c.reason}`, c.chunk_id]));
    hit.addEventListener("mouseleave", () => tooltip.hide());
    hit.addEventListener("click", () => renderCandidate(c, r));
    g.append(hit);
    s.append(g);
  });
  const tx = x(r.retrieval.threshold);
  s.append(svgEl("line", { class: "threshold", x1: tx, x2: tx, y1: top - 6, y2: h - 22 }));
  s.append(svgEl("text", { class: "threshold-label", x: tx + 4, y: top - 8, text: `threshold ${r.retrieval.threshold}` }));
  replace($("retChart"), s);
  replace($("retTable"), table(["Rank", "Chunk", "Source", { label: "Distance", num: true }, { label: "Relevance", num: true }, "Status", "Decided by", "Reason"],
    cands.map((c) => [c.rank, c.chunk_id, short(c.source, 40), fmt.score(c.distance), fmt.score(c.relevance), pill(c.status), c.decided_by ?? "—", c.reason ?? "—"]),
    { onRow: (i) => renderCandidate(cands[i], r) }));
}

function renderCandidate(c, r) {
  replace($("retDetail"),
    el("div", { class: "form-row" }, el("h2", { text: `Candidate #${c.rank}` }), pill(c.status)),
    kv({ chunk_id: c.chunk_id, source: c.source, source_type: c.source_type, page: c.page ?? "n/a", chunk_index: c.chunk_index,
      distance: fmt.score(c.distance), relevance: `1 − ${fmt.score(c.distance)} = ${fmt.score(c.relevance)}`,
      threshold: r.retrieval.threshold, decided_by: c.decided_by, reason: c.reason }),
    el("h3", { text: "Chunk text" }), el("pre", { class: "textbox", text: c.text }));
}

// =========================================================== 8. context
function renderContext() {
  const r = state.lastQuery?.result;
  const ctx = r?.context;
  const ok = !!(ctx && ctx.sources && ctx.sources.length);
  $("ctxEmpty").hidden = ok;
  $("ctxBody").hidden = !ok;
  if (!ok) return;
  replace($("ctxTiles"),
    tile("Context size", `${fmt.num(ctx.context_chars)} chars`, `limit ${fmt.num(ctx.max_context_chars)}`),
    tile("Sources", ctx.sources.length),
    tile("Truncated", ctx.truncated ? "Yes" : "No", ctx.truncated ? "a chunk was cut to fit the limit" : "all accepted text fits"),
    tile("Dropped chunks", (ctx.dropped_chunk_ids || []).length, "no room left in the context"),
    tile("Prompt size", r.prompts ? `${fmt.num(r.prompts.system.length + r.prompts.user.length)} chars` : "—", "system + user"));
  const accepted = r.retrieval.candidates.filter((c) => c.status === "accepted");
  replace($("ctxFlow"), table(["Retrieved (rank)", "Chunk", { label: "Relevance", num: true }, "→ Label", "Source", { label: "Page", num: true }, { label: "Chars in context", num: true }, "Truncated"],
    accepted.map((c) => {
      const s = ctx.sources.find((x) => x.chunk_id === c.chunk_id);
      return [`#${c.rank}`, c.chunk_id, fmt.score(c.relevance), s ? s.label : "dropped", short(c.source, 40), c.page ?? "—",
        s ? `${s.chars_in_context} / ${s.original_chars}` : "0", s ? (s.truncated ? "yes" : "no") : "—"];
    })));
  $("ctxText").textContent = ctx.context;
  $("ctxSystem").textContent = r.prompts?.system ?? "—";
  $("ctxUser").textContent = r.prompts?.user ?? "—";
}

// =========================================================== 10. evaluation
function addEvalRow(v = {}) {
  const row = el("div", { class: "eval-row" },
    el("textarea", { class: "ev-q", rows: "2", placeholder: "Question (required)", maxlength: "1000" }),
    el("textarea", { class: "ev-a", rows: "2", placeholder: "Expected answer (optional)" }),
    el("div", { class: "form-row" },
      el("input", { class: "ev-s", type: "text", placeholder: "Expected sources: filename or URL fragments, comma-separated" }),
      el("select", { class: "ev-x", "aria-label": "Should abstain" },
        el("option", { value: "", text: "Abstain? (unspecified)" }), el("option", { value: "true", text: "Should abstain" }), el("option", { value: "false", text: "Should answer" })),
      el("button", { class: "btn small", type: "button", onclick: () => row.remove() }, "Remove")));
  row.querySelector(".ev-q").value = v.question || "";
  row.querySelector(".ev-a").value = v.expected_answer || "";
  row.querySelector(".ev-s").value = (v.expected_sources || []).join(", ");
  row.querySelector(".ev-x").value = v.should_abstain === undefined ? "" : String(v.should_abstain);
  $("evalRows").append(row);
}

function renderEvalRun(run) {
  $("evalStatus").textContent = `· ${run.status}${run.duration_ms ? ` · ${fmt.ms(run.duration_ms)}` : ""}`;
  if (run.status === "running") {
    const done = run.stages.filter((s) => s.status !== "pending" && s.status !== "running").length;
    replace($("evalResults"), el("p", { class: "muted", text: `${done} of ${run.stages.length} question(s) finished (reported by the backend).` }),
      el("div", { class: "stage-list" }, run.stages.map((s, i) => el("div", { class: `stage-row ${s.status}` },
        el("span", { class: "num", text: String(i + 1) }), el("span", { class: "name", text: `Question ${i + 1}` }), pill(s.status),
        el("span", { class: "dur", text: fmt.ms(s.duration_ms) }), el("span", { class: "detail", text: s.output?.question || "" })))));
    return;
  }
  if (run.status === "failed") { replace($("evalResults"), errBox(run.error)); return; }
  const res = run.result;
  const metricNames = Object.keys(res.aggregate);
  replace($("evalResults"),
    el("div", { class: "tiles" }, metricNames.map((k) => tile(k, res.aggregate[k].mean === null ? "n/a" : res.aggregate[k].mean.toFixed(3), `mean over n=${res.aggregate[k].n}`)),
      tile("Errors", res.errors, "items that failed to run")),
    table(["#", "Question", "Outcome", ...metricNames, "Error"],
      res.items.map((it, i) => [i + 1, short(it.question, 60), it.outcome,
        ...metricNames.map((k) => { const v = it.metrics?.[k]; return v === undefined || v === null ? "—" : (typeof v === "boolean" ? (v ? "✓ yes" : "✕ no") : v.toFixed(3)); }),
        it.error || ""]),
      { onRow: (i) => showEvalItem(res.items[i]) }),
    el("div", { id: "evalItem" }),
    el("h3", { text: "Not run (never shown as measured)" }),
    table(["Metric", "Reason"], Object.entries(res.metrics_not_run)));
}

function showEvalItem(it) {
  replace($("evalItem"), el("div", { class: "card" },
    el("h2", { text: it.question }),
    kv({ outcome: it.outcome, expected_sources: (it.expected_sources || []).join(", ") || "—", should_abstain: it.should_abstain ?? "unspecified", query_run_id: it.query_run_id ?? "—" }),
    el("div", { class: "grid-2" },
      el("div", {}, el("h3", { text: "Generated answer" }), el("pre", { class: "textbox", text: it.answer ?? "—" })),
      el("div", {}, el("h3", { text: "Expected answer" }), el("pre", { class: "textbox", text: it.expected_answer ?? "—" }))),
    el("h3", { text: "Retrieved context" }), el("pre", { class: "textbox", text: it.retrieved_context || "(none)" }),
    el("h3", { text: "Metrics" }), el("pre", { class: "textbox", text: JSON.stringify(it.metrics, null, 2) })));
}

function setupEvaluation() {
  addEvalRow();
  $("evalAdd").addEventListener("click", () => addEvalRow());
  $("evalRun").addEventListener("click", async () => {
    const items = [...document.querySelectorAll(".eval-row")].map((r) => {
      const x = r.querySelector(".ev-x").value;
      return {
        question: r.querySelector(".ev-q").value.trim(),
        expected_answer: r.querySelector(".ev-a").value.trim() || null,
        expected_sources: r.querySelector(".ev-s").value.split(",").map((s) => s.trim()).filter(Boolean),
        should_abstain: x === "" ? null : x === "true",
      };
    }).filter((i) => i.question);
    if (!items.length) { toast("Add at least one question.", true); return; }
    $("evalRun").disabled = true;
    try {
      const { run_id } = await api("/api/runs/evaluation", { method: "POST", json: { items } });
      await pollRun(run_id, renderEvalRun, 700);
    } catch (e) { toast(e.message, true); } finally { $("evalRun").disabled = false; }
  });
}

// =========================================================== 11. performance
function latencyChart(rows, caption) {
  // rows: [{label, value(ms)|null, note}] — single series, one hue, no legend.
  const rowH = 26, left = 190, right = 110, top = 6;
  const width = Math.max(640, 700);
  const plotW = width - left - right;
  const max = Math.max(...rows.map((r) => r.value || 0), 1);
  const h = top + rows.length * rowH + 24;
  const s = svgEl("svg", { width, height: h, role: "img", "aria-label": caption });
  for (let t = 0; t <= 4; t++) {
    const v = (max * t) / 4;
    const gx = left + (v / max) * plotW;
    s.append(svgEl("line", { class: "grid", x1: gx, x2: gx, y1: top, y2: h - 20 }), svgEl("text", { x: gx - 12, y: h - 4, text: fmt.ms(v) }));
  }
  rows.forEach((r, i) => {
    const y = top + i * rowH;
    s.append(svgEl("text", { class: "ink", x: 4, y: y + 17, text: r.label }));
    if (r.value !== null && r.value !== undefined) {
      s.append(svgEl("rect", { class: "bar", x: left, y: y + 5, width: Math.max(2, (r.value / max) * plotW), height: rowH - 10, rx: 4 }));
      s.append(svgEl("text", { x: left + Math.max(2, (r.value / max) * plotW) + 6, y: y + 17, text: fmt.ms(r.value) }));
    } else {
      s.append(svgEl("text", { x: left + 4, y: y + 17, text: r.note || "not measured" }));
    }
    const hit = svgEl("rect", { class: "hit", x: 0, y, width, height: rowH });
    hit.addEventListener("mousemove", (e) => tooltip.show(e, r.value === null ? (r.note || "not measured") : fmt.ms(r.value), [r.label, r.extra || ""]));
    hit.addEventListener("mouseleave", () => tooltip.hide());
    s.append(hit);
  });
  return el("div", { class: "chart" }, s);
}

async function loadPerformance() {
  const q = state.lastQuery;
  if (q && q.status !== "running") {
    $("perfRunLabel").textContent = `· "${short(q.label, 50)}" · ${q.status}`;
    replace($("perfCurrent"),
      el("div", { class: "tiles" }, tile("Total response time", fmt.ms(q.duration_ms), "measured on the server"),
        tile("LLM share", (() => { const g = stageFromRun(q, "llm_generation").duration_ms; return g && q.duration_ms ? fmt.pct(g / q.duration_ms) : "—"; })(), "of total time")),
      latencyChart(q.stages.map((s) => ({ label: label(s.name), value: s.status === "completed" ? s.duration_ms : null, note: s.status, extra: s.status })), "Stage latency of the current request"));
  }
  const [m, runs] = await Promise.all([api("/api/metrics"), api("/api/runs?limit=100")]);
  replace($("perfTiles"),
    tile("Queries measured", m.totals.query.count, `${m.totals.query.failed} failed`),
    tile("Avg query time", fmt.ms(m.totals.query.avg_ms), `min ${fmt.ms(m.totals.query.min_ms)} · max ${fmt.ms(m.totals.query.max_ms)}`),
    tile("Ingestions measured", m.totals.ingestion.count, `${m.totals.ingestion.failed} failed`),
    tile("Avg ingestion time", fmt.ms(m.totals.ingestion.avg_ms)),
    tile("Runs in memory", m.runs_held, "history resets on restart"));
  const order = ["extraction", "crawling", "preprocessing", "chunking", "embedding", "vector_storage", ...QUERY_STAGES];
  const names = Object.keys(m.stages).filter((n) => !n.startsWith("item_")).sort((a, b) => order.indexOf(a) - order.indexOf(b));
  if (!names.length) replace($("perfHist"), el("p", { class: "muted", text: "No measurements yet." }));
  else replace($("perfHist"), latencyChart(names.map((n) => ({ label: label(n), value: m.stages[n].avg_ms, note: "no completed runs", extra: `n=${m.stages[n].count}, failed=${m.stages[n].failed}` })), "Average stage latency"));
  replace($("perfTable"), table(["Stage", { label: "Count", num: true }, { label: "Avg", num: true }, { label: "Min", num: true }, { label: "Max", num: true }, { label: "Failed", num: true }],
    names.map((n) => [label(n), m.stages[n].count, fmt.ms(m.stages[n].avg_ms), fmt.ms(m.stages[n].min_ms), fmt.ms(m.stages[n].max_ms), m.stages[n].failed])));
  renderRunsTable($("perfRuns"), runs.runs);
}

// =========================================================== 12. system
async function loadSystem() {
  const [h, cfg] = await Promise.all([api("/health"), api("/api/config")]);
  const o = h.model_backend || { ...h.ollama, label: "Ollama", provider: "ollama" };
  const gem = o.provider === "gemini";
  replace($("sysTiles"),
    tile("Backend", h.status === "ok" ? "✓ OK" : "! Degraded"),
    tile(o.label, o.reachable ? "✓ Reachable" : "✕ Unreachable", o.error || `${o.models_available.length} model(s) ${gem ? "available to this key" : "installed"}`),
    tile("LLM model", h.models.llm, o.reachable ? (o.llm_model_present ? (gem ? "✓ listed by the API" : "✓ pulled") : (gem ? "! not listed by the API" : "✕ not pulled: run `ollama pull`")) : "unknown", true),
    tile("Embedding model", h.models.embedding, o.reachable ? (o.embedding_model_present ? (gem ? "✓ listed by the API" : "✓ pulled") : (gem ? "! not listed by the API" : "✕ not pulled")) : "unknown", true),
    tile("Vector store", h.vector_store.ok ? `✓ ${fmt.num(h.vector_store.record_count)} records` : "✕ error", h.vector_store.collection, true),
    tile("Tokenizer", h.tokenizer.available ? `✓ ${h.tokenizer.encoding}` : "✕ unavailable", h.tokenizer.available ? "approximate counts" : "token counts shown as unavailable", true));
  const flat = { ...cfg };
  delete flat.chunking; delete flat.tokenizer;
  replace($("sysConfig"), kv(flat), el("h3", { text: "Chunking per source type" }),
    table(["Source", { label: "Size", num: true }, { label: "Overlap", num: true }, "Unit"], Object.entries(cfg.chunking).map(([k, v]) => [k, v.chunk_size, v.chunk_overlap, v.length_unit])));
  replace($("sysEndpoints"), table(["Method", "Path", "Purpose"], [
    ["GET", "/health", "Backend, Ollama and vector store status"], ["POST", "/upload", "Upload + index a file (sync)"],
    ["POST", "/ingest", "Index the knowledge folder"], ["POST", "/crawl", "Crawl + index a website (sync)"],
    ["POST", "/debug/chunks", "Preview extraction + chunking (no indexing)"], ["POST", "/chat", "Ask a question (sync, full trace)"],
    ["POST", "/api/runs/{upload|chat|crawl|evaluation}", "Start a background run → run_id"], ["GET", "/api/runs/{run_id}", "Real stage status, timings, outputs"],
    ["GET", "/api/metrics", "Aggregated stage latencies"], ["GET", "/api/vectorstore/…", "Stats, documents, records, facets"],
    ["POST", "/api/embeddings/{inspect|compare}", "Real embedding inspection"], ["DELETE", "/api/vectorstore/documents/{id}?confirm={id}", "Delete with confirmation"],
  ]));
}

// =========================================================== boot
async function boot() {
  setupIngestion();
  setupChunks();
  setupEmbeddings();
  setupVectors();
  setupAsk();
  setupEvaluation();
  $("menuBtn").addEventListener("click", () => $("sidebar").classList.toggle("open"));
  window.addEventListener("hashchange", route);
  try {
    state.config = await api("/api/config");
    $("chunkSize").placeholder = state.config.document_chunk_size;
    $("chunkOverlap").placeholder = state.config.document_chunk_overlap;
    $("chunkCfgNote").textContent = `Leave blank to use the real document settings (${state.config.document_chunk_size} / ${state.config.document_chunk_overlap} characters). Websites use ${state.config.website_chunk_size} / ${state.config.website_chunk_overlap}.`;
    $("uploadLimits").textContent = `Max ${state.config.max_upload_mb} MB · allowed: ${state.config.allowed_extensions.join(", ")}`;
    $("crawlPages").max = state.config.crawl_max_pages_limit;
  } catch (e) { toast(e.message, true); }
  route();
  setInterval(refreshTopStatus, 15000);
}

document.addEventListener("DOMContentLoaded", boot);
