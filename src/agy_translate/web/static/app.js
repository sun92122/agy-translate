const THEME_KEY = "agy_translate_theme";

const state = {
  jobs: [],
  currentJobId: null,
  currentDetail: null,
  logs: [],
  logCategory: "all",
  logQuery: "",
  jobFilter: "all",
  jobQuery: "",
  sourceTab: "file",
  workspaceTab: "console",
  pdfView: "dual",
  selectedFiles: [],
  selectedSectionId: null,
  glossaryQuery: "",
  eventSource: null,
  timerInterval: null,
  pendingDeleteJobId: null,
  lastFocusedBeforeDialog: null,
};

const el = (id) => document.getElementById(id);

function escapeHtml(text) {
  if (text === null || text === undefined) return "";
  return String(text)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}

function formatBytes(bytes) {
  if (!bytes || bytes < 1024) return `${bytes || 0} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

function formatDuration(seconds) {
  if (seconds === null || seconds === undefined || Number.isNaN(seconds)) return "00:00";
  if (seconds < 60 && seconds % 1 !== 0 && seconds < 10) {
    return `${seconds.toFixed(1)}s`;
  }
  const total = Math.max(0, Math.floor(seconds));
  const mins = String(Math.floor(total / 60)).padStart(2, "0");
  const secs = String(total % 60).padStart(2, "0");
  return `${mins}:${secs}`;
}

function formatTime(isoStr) {
  if (!isoStr) return "--:--:--";
  const d = new Date(isoStr);
  if (Number.isNaN(d.getTime())) return "--:--:--";
  return d.toTimeString().slice(0, 8);
}

function formatNumber(n) {
  return Number(n || 0).toLocaleString();
}

function basename(pathStr) {
  if (!pathStr) return "Untitled";
  return String(pathStr).split(/[/\\]/).pop() || pathStr;
}

/* Theme Handling */
function applyTheme(theme) {
  document.documentElement.setAttribute("data-theme", theme);
  localStorage.setItem(THEME_KEY, theme);
  const sun = el("theme-icon-sun");
  const moon = el("theme-icon-moon");
  if (theme === "dark") {
    sun.classList.remove("hidden");
    moon.classList.add("hidden");
  } else {
    sun.classList.add("hidden");
    moon.classList.remove("hidden");
  }
}

function initTheme() {
  const saved = localStorage.getItem(THEME_KEY);
  if (saved === "dark" || saved === "light") {
    applyTheme(saved);
  } else {
    applyTheme("light");
  }
  el("theme-toggle-btn").addEventListener("click", () => {
    const current = document.documentElement.getAttribute("data-theme") || "light";
    applyTheme(current === "dark" ? "light" : "dark");
  });
}

/* Health & MCP Setup */
async function refreshHealth() {
  try {
    const res = await fetch("/api/health");
    const data = await res.json();

    const agyBadge = el("health-agy-badge");
    const agyText = el("health-agy-text");
    if (data.agy_available) {
      agyBadge.className = "sys-pill ok";
      agyText.textContent = data.agy_version ? `agy ${data.agy_version}` : "agy Ready";
    } else {
      agyBadge.className = "sys-pill error";
      agyText.textContent = "agy Not Found";
    }

    const mcpBadge = el("health-mcp-badge");
    const mcpText = el("health-mcp-text");
    const regBtn = el("register-mcp-btn");
    if (data.mcp_registered) {
      mcpBadge.className = "sys-pill ok";
      mcpText.textContent = "MCP: Registered";
      regBtn.classList.add("hidden");
    } else if (data.agy_available) {
      mcpBadge.className = "sys-pill warn";
      mcpText.textContent = "MCP: Missing";
      regBtn.classList.remove("hidden");
    } else {
      mcpBadge.className = "sys-pill muted";
      mcpText.textContent = "MCP: Unavailable";
      regBtn.classList.add("hidden");
    }

    const activeBadge = el("active-jobs-badge");
    const activeText = el("active-jobs-text");
    if (data.active_jobs > 0) {
      activeBadge.classList.remove("hidden");
      activeText.textContent = `${data.active_jobs} running`;
    } else {
      activeBadge.classList.add("hidden");
    }
  } catch {
    el("health-agy-badge").className = "sys-pill error";
    el("health-agy-text").textContent = "Server Offline";
  }
}

async function handleRegisterMcp() {
  const btn = el("register-mcp-btn");
  btn.disabled = true;
  try {
    const res = await fetch("/api/setup/register-mcp", { method: "POST" });
    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      throw new Error(err.detail || `HTTP ${res.status}`);
    }
    await refreshHealth();
    setComposerFeedback("MCP server registered with agy.", "ok");
  } catch (err) {
    setComposerFeedback(`MCP registration failed: ${err.message}`, "error");
  } finally {
    btn.disabled = false;
  }
}

/* Composer & Source Input */
function setComposerFeedback(msg, kind = "") {
  const box = el("composer-feedback");
  box.textContent = msg;
  box.className = `live-feedback ${kind}`.trim();
}

function setSourceTab(tab) {
  state.sourceTab = tab;
  document.querySelectorAll("[data-source-tab]").forEach((btn) => {
    const active = btn.dataset.sourceTab === tab;
    btn.classList.toggle("active", active);
    btn.setAttribute("aria-selected", active ? "true" : "false");
  });
  el("source-pane-file").classList.toggle("hidden", tab !== "file");
  el("source-pane-arxiv").classList.toggle("hidden", tab !== "arxiv");
}

function renderFileQueue() {
  const list = el("queued-files-list");
  list.innerHTML = "";
  if (state.selectedFiles.length === 0) {
    list.classList.add("hidden");
    return;
  }
  list.classList.remove("hidden");
  state.selectedFiles.forEach((file, idx) => {
    const li = document.createElement("li");
    li.className = "file-queue-item";
    li.innerHTML = `
      <span class="file-queue-name" title="${escapeHtml(file.name)}">${escapeHtml(file.name)}</span>
      <span class="file-queue-meta">
        <span class="tabular">${formatBytes(file.size)}</span>
        <button type="button" class="file-remove-btn" aria-label="Remove ${escapeHtml(file.name)}" data-remove-idx="${idx}">
          <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
            <line x1="18" x2="6" y1="6" y2="18" /><line x1="6" x2="18" y1="6" y2="18" />
          </svg>
        </button>
      </span>
    `;
    list.appendChild(li);
  });
}

function addFilesToQueue(fileList) {
  const incoming = Array.from(fileList || []).filter((f) =>
    f.name.toLowerCase().endsWith(".pdf")
  );
  if (incoming.length === 0) {
    setComposerFeedback("Please select valid .pdf files.", "error");
    return;
  }
  const existingKeys = new Set(state.selectedFiles.map((f) => `${f.name}:${f.size}`));
  incoming.forEach((f) => {
    const key = `${f.name}:${f.size}`;
    if (!existingKeys.has(key)) {
      state.selectedFiles.push(f);
      existingKeys.add(key);
    }
  });
  renderFileQueue();
  setComposerFeedback(`${state.selectedFiles.length} PDF(s) queued.`, "ok");
}

function appendCommonFormFields(fd, { autoStart }) {
  fd.append("target_lang", el("target-lang").value);
  fd.append("output_mode", el("output-mode").value);
  fd.append("translate_tables", el("translate-tables").checked ? "true" : "false");
  fd.append("translate_captions", el("translate-captions").checked ? "true" : "false");
  fd.append("translate_references", el("translate-references").checked ? "true" : "false");
  fd.append("force_translate", el("force-translate").checked ? "true" : "false");
  fd.append("auto_start", autoStart ? "true" : "false");

  const pages = el("pages-input").value.trim();
  if (pages) fd.append("pages", pages);
  const model = el("model-input").value.trim();
  if (model) fd.append("model", model);
  const effort = el("effort-select").value.trim();
  if (effort) fd.append("effort", effort);
}

async function submitComposer({ autoStart }) {
  const submitBtn = el("submit-btn");
  const inspectBtn = el("inspect-only-btn");
  submitBtn.disabled = true;
  inspectBtn.disabled = true;

  try {
    let endpoint = "/api/jobs";
    const fd = new FormData();

    if (state.sourceTab === "arxiv") {
      const arxivVal = el("arxiv-id").value.trim();
      if (!arxivVal) {
        setComposerFeedback("Enter an arXiv ID or URL first.", "error");
        return;
      }
      endpoint = "/api/jobs/arxiv";
      fd.append("arxiv_id", arxivVal);
      appendCommonFormFields(fd, { autoStart });
      setComposerFeedback("Downloading arXiv PDF & inspecting...", "");
    } else {
      if (state.selectedFiles.length === 0) {
        setComposerFeedback("Select at least one PDF file first.", "error");
        return;
      }
      if (state.selectedFiles.length === 1) {
        endpoint = "/api/jobs";
        fd.append("file", state.selectedFiles[0]);
      } else {
        endpoint = "/api/jobs/batch";
        state.selectedFiles.forEach((f) => fd.append("files", f));
      }
      appendCommonFormFields(fd, { autoStart });
      setComposerFeedback(
        autoStart ? "Uploading & starting translation..." : "Inspecting PDF(s)...",
        ""
      );
    }

    const res = await fetch(endpoint, { method: "POST", body: fd });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      throw new Error(data.detail || `Request failed (${res.status})`);
    }

    let firstDetail = data.detail || null;
    if (Array.isArray(data.jobs) && data.jobs.length > 0) {
      firstDetail = data.jobs[0].detail || null;
    }

    state.selectedFiles = [];
    renderFileQueue();
    if (state.sourceTab === "arxiv") el("arxiv-id").value = "";

    await loadJobs();
    if (firstDetail) {
      await selectJob(firstDetail.job.job_id);
      setComposerFeedback(
        autoStart ? "Job started and streaming live telemetry." : "Pre-flight inspection ready.",
        "ok"
      );
    }
  } catch (err) {
    setComposerFeedback(`Error: ${err.message}`, "error");
  } finally {
    submitBtn.disabled = false;
    inspectBtn.disabled = false;
    await refreshHealth();
  }
}

/* Recent Jobs List & Filtering */
function matchesJobFilter(detail) {
  const status = detail.job.status;
  if (state.jobFilter === "running") {
    if (!["IN_PROGRESS", "EXTRACTED", "INSPECTED"].includes(status)) return false;
  } else if (state.jobFilter === "done") {
    if (!["COMPLETED", "SKIPPED"].includes(status)) return false;
  } else if (state.jobFilter === "issues") {
    if (!["FAILED", "RATE_LIMITED", "CANCELLED"].includes(status)) return false;
  }

  const q = state.jobQuery.trim().toLowerCase();
  if (!q) return true;
  const hay = [
    detail.job.title || "",
    basename(detail.job.source_pdf_path),
    detail.job.job_id,
    detail.job.target_lang,
  ]
    .join(" ")
    .toLowerCase();
  return hay.includes(q);
}

function renderJobsList() {
  const list = el("jobs-list");
  list.innerHTML = "";
  const filtered = state.jobs.filter(matchesJobFilter);
  if (filtered.length === 0) {
    const empty = document.createElement("li");
    empty.className = "panel-hint";
    empty.textContent = state.jobs.length === 0 ? "No translation jobs yet." : "No matching jobs.";
    list.appendChild(empty);
    return;
  }

  filtered.forEach((detail) => {
    const job = detail.job;
    const doneSecs = detail.sections.filter((s) =>
      ["TRANSLATED", "SKIPPED"].includes(s.status)
    ).length;
    const totalSecs = detail.sections.length;
    const pct = totalSecs > 0 ? Math.round((doneSecs / totalSecs) * 100) : job.status === "COMPLETED" ? 100 : 0;
    const label = job.title || basename(job.source_pdf_path);

    const li = document.createElement("li");
    li.className = `job-item ${job.job_id === state.currentJobId ? "active" : ""}`;
    li.innerHTML = `
      <div class="job-item-top">
        <span class="status-pill status-${escapeHtml(job.status)}">${escapeHtml(job.status)}</span>
        <div class="job-item-actions">
          <span class="mono-tag">${escapeHtml(job.target_lang)}</span>
          <button
            type="button"
            class="file-remove-btn job-delete-btn"
            aria-label="Delete job ${escapeHtml(label)}"
            title="Delete job"
            data-delete-job="${escapeHtml(job.job_id)}"
          >
            <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
              <path d="M3 6h18" />
              <path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6" />
            </svg>
          </button>
        </div>
      </div>
      <div class="job-item-title" title="${escapeHtml(label)}">${escapeHtml(label)}</div>
      <div class="job-item-meta">
        <span>${job.page_count} pp · ${escapeHtml(job.output_mode)}</span>
        <span class="tabular">${totalSecs > 0 ? `${doneSecs}/${totalSecs} sec` : job.recommended_engine}</span>
      </div>
      <div class="mini-progress-track">
        <div class="mini-progress-fill" style="width:${pct}%"></div>
      </div>
    `;
    li.addEventListener("click", (evt) => {
      if (evt.target.closest("[data-delete-job]")) return;
      selectJob(job.job_id);
    });
    li.querySelector("[data-delete-job]").addEventListener("click", (evt) => {
      evt.stopPropagation();
      openDeleteDialog(job.job_id, label);
    });
    list.appendChild(li);
  });
}

async function loadJobs() {
  try {
    const res = await fetch("/api/jobs");
    state.jobs = await res.json();
    renderJobsList();
  } catch {
    // non-fatal
  }
}

/* Delete Modal */
function openDeleteDialog(jobId, label) {
  state.pendingDeleteJobId = jobId;
  state.lastFocusedBeforeDialog = document.activeElement;
  el("delete-dialog-body").textContent =
    `Permanently remove "${label}" (${jobId}), including sections, cached chunks, agy logs, and generated PDFs?`;
  const dlg = el("delete-dialog");
  if (typeof dlg.showModal === "function") {
    dlg.showModal();
  } else {
    dlg.setAttribute("open", "");
  }
  el("delete-cancel-btn").focus();
}

function closeDeleteDialog() {
  const dlg = el("delete-dialog");
  if (typeof dlg.close === "function" && dlg.open) {
    dlg.close();
  } else {
    dlg.removeAttribute("open");
  }
  state.pendingDeleteJobId = null;
  if (state.lastFocusedBeforeDialog && typeof state.lastFocusedBeforeDialog.focus === "function") {
    state.lastFocusedBeforeDialog.focus();
  }
}

async function confirmDeleteJob() {
  const jobId = state.pendingDeleteJobId;
  if (!jobId) return;
  const btn = el("delete-confirm-btn");
  btn.disabled = true;
  try {
    const res = await fetch(`/api/jobs/${jobId}`, { method: "DELETE" });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      throw new Error(data.detail || `Delete failed (${res.status})`);
    }
    closeDeleteDialog();
    if (state.currentJobId === jobId) {
      closeEventStream();
      state.currentJobId = null;
      state.currentDetail = null;
      state.logs = [];
      el("job-view").classList.add("hidden");
      el("empty-state").classList.remove("hidden");
    }
    await loadJobs();
    await refreshHealth();
    setComposerFeedback(`Deleted job ${jobId}.`, "ok");
  } catch (err) {
    closeDeleteDialog();
    setComposerFeedback(err.message, "error");
  } finally {
    btn.disabled = false;
  }
}

/* Selecting & Streaming a Job */
function closeEventStream() {
  if (state.eventSource) {
    state.eventSource.close();
    state.eventSource = null;
  }
  if (state.timerInterval) {
    clearInterval(state.timerInterval);
    state.timerInterval = null;
  }
}

async function selectJob(jobId) {
  closeEventStream();
  state.currentJobId = jobId;
  state.logs = [];
  state.selectedSectionId = null;
  clearAgentStreamCard();
  el("chunk-inspector-body").innerHTML =
    '<div class="inspector-placeholder">Select any section from the outline to compare <code>{vN}</code>-masked source text against saved translations.</div>';
  el("inspector-section-badge").classList.add("hidden");

  renderJobsList();
  el("empty-state").classList.add("hidden");
  el("job-view").classList.remove("hidden");

  try {
    const [detailRes, logsRes] = await Promise.all([
      fetch(`/api/jobs/${jobId}`),
      fetch(`/api/jobs/${jobId}/logs`),
    ]);
    if (detailRes.ok) {
      const detail = await detailRes.json();
      renderJobDetail(detail);
    }
    if (logsRes.ok) {
      const logPayload = await logsRes.json();
      state.logs = Array.isArray(logPayload.logs) ? logPayload.logs : [];
      renderLogs();
    }
  } catch {
    // SSE will attempt snapshot
  }

  subscribeJobEvents(jobId);
}

function subscribeJobEvents(jobId) {
  const es = new EventSource(`/api/jobs/${jobId}/events`);
  state.eventSource = es;

  es.addEventListener("progress", (evt) => {
    const detail = JSON.parse(evt.data);
    renderJobDetail(detail);
  });

  es.addEventListener("logs_snapshot", (evt) => {
    const payload = JSON.parse(evt.data);
    if (Array.isArray(payload.logs)) {
      state.logs = payload.logs;
      renderLogs();
    }
  });

  es.addEventListener("agy_log", (evt) => {
    const payload = JSON.parse(evt.data);
    if (payload.entry) {
      if (payload.entry.event_type === "agent_response") {
        clearAgentStreamCard();
      }
      state.logs.push(payload.entry);
      renderLogs();
    }
  });

  es.addEventListener("agent_delta", (evt) => {
    const payload = JSON.parse(evt.data);
    appendAgentDelta(payload);
  });

  es.addEventListener("done", (evt) => {
    const detail = JSON.parse(evt.data);
    clearAgentStreamCard();
    if (detail && detail.job) {
      renderJobDetail(detail);
    }
    es.close();
    state.eventSource = null;
    loadJobs();
    refreshHealth();
  });

  es.addEventListener("error", (evt) => {
    if (evt.data) {
      const payload = JSON.parse(evt.data);
      showAlert(payload.message || "agy execution failed.", "error");
    }
    clearAgentStreamCard();
    fetch(`/api/jobs/${jobId}`)
      .then((r) => (r.ok ? r.json() : null))
      .then((d) => d && renderJobDetail(d))
      .catch(() => {});
    es.close();
    state.eventSource = null;
    loadJobs();
    refreshHealth();
  });
}

/* Live Agent Delta Card */
function clearAgentStreamCard() {
  el("agent-stream-card").classList.add("hidden");
  el("agent-stream-text").textContent = "";
  el("agent-stream-step").textContent = "";
}

function appendAgentDelta(payload) {
  const card = el("agent-stream-card");
  const textEl = el("agent-stream-text");
  const stepEl = el("agent-stream-step");
  if (!payload.delta) return;
  card.classList.remove("hidden");
  if (payload.step_index !== undefined && payload.step_index !== null) {
    stepEl.textContent = `step #${payload.step_index}`;
  }
  textEl.textContent += payload.delta;
  textEl.scrollTop = textEl.scrollHeight;
}

/* Rendering Job Header, Stepper & Telemetry KPIs */
function showAlert(msg, kind = "info") {
  const banner = el("job-alert-banner");
  if (!msg) {
    banner.classList.add("hidden");
    banner.textContent = "";
    return;
  }
  banner.textContent = msg;
  banner.className = `alert-banner ${kind}`;
}

function derivePipelineStage(detail) {
  const job = detail.job;
  const telemetryStage = job.telemetry?.current_stage;
  if (job.status === "COMPLETED") return 4;
  if (telemetryStage === "render") return 3;
  if (telemetryStage === "translate") return 2;
  if (telemetryStage === "extract") return 1;
  if (detail.sections.some((s) => s.status === "TRANSLATED")) return 2;
  if (detail.sections.length > 0 || job.status === "EXTRACTED") return 1;
  return 0;
}

function renderStepper(detail) {
  const stageIdx = derivePipelineStage(detail);
  const job = detail.job;
  const activeSec = job.telemetry?.active_section_id;
  const stages = ["inspect", "extract", "translate", "render"];

  stages.forEach((key, idx) => {
    const item = document.querySelector(`.step-item[data-stage="${key}"]`);
    if (!item) return;
    item.classList.remove("done", "active");
    if (job.status === "COMPLETED" || idx < stageIdx) {
      item.classList.add("done");
    } else if (idx === stageIdx && job.status === "IN_PROGRESS") {
      item.classList.add("active");
    } else if (idx === stageIdx && ["INSPECTED", "EXTRACTED"].includes(job.status)) {
      item.classList.add("done");
    }
  });

  el("step-meta-inspect").textContent = `${job.page_count} pp · ${job.detected_primary_lang || "auto"}`;
  el("step-meta-extract").textContent =
    detail.sections.length > 0
      ? `${detail.sections.length} sections · ${detail.total_chunks} chunks`
      : "Sections & {vN} masking";
  if (activeSec && job.status === "IN_PROGRESS") {
    el("step-meta-translate").textContent = `Translating ${activeSec}...`;
  } else {
    el("step-meta-translate").textContent =
      detail.total_chunks > 0
        ? `${detail.completed_chunks}/${detail.total_chunks} chunks saved`
        : "Glossary & section batches";
  }
  const hasOutputs = job.outputs && (job.outputs.mono_pdf || job.outputs.bilingual_pdf);
  el("step-meta-render").textContent = hasOutputs ? "PDF artifacts ready" : "Adaptive layout assembly";
}

function updateElapsedTimer(detail) {
  if (state.timerInterval) {
    clearInterval(state.timerInterval);
    state.timerInterval = null;
  }
  const durationEl = el("kpi-duration");
  const telemetryDur = detail.job.telemetry?.duration_seconds;
  if (telemetryDur !== null && telemetryDur !== undefined && detail.job.status !== "IN_PROGRESS") {
    durationEl.textContent = formatDuration(telemetryDur);
    return;
  }
  if (detail.job.status === "IN_PROGRESS") {
    const startMs = Date.parse(detail.job.created_at) || Date.now();
    const tick = () => {
      durationEl.textContent = formatDuration((Date.now() - startMs) / 1000);
    };
    tick();
    state.timerInterval = setInterval(tick, 1000);
    return;
  }
  durationEl.textContent = telemetryDur ? formatDuration(telemetryDur) : "--:--";
}

function renderJobDetail(detail) {
  state.currentDetail = detail;
  const job = detail.job;
  const tel = job.telemetry || {};

  const statusPill = el("job-status-pill");
  statusPill.textContent = job.status;
  statusPill.className = `status-pill status-${job.status}`;

  el("job-id-badge").textContent = job.job_id;
  el("job-title").textContent = job.title || basename(job.source_pdf_path);
  const pageText = job.pages ? `pages ${job.pages}` : `${job.page_count} pages`;
  el("job-subtitle").textContent = `${basename(job.source_pdf_path)} · ${pageText} · mode=${job.output_mode}`;

  const modelBadge = el("job-model-badge");
  if (tel.model || tel.effort) {
    modelBadge.classList.remove("hidden");
    modelBadge.textContent = [tel.model, tel.effort ? `effort:${tel.effort}` : ""]
      .filter(Boolean)
      .join(" · ");
  } else {
    modelBadge.classList.add("hidden");
  }

  const convBadge = el("job-conv-badge");
  if (tel.conversation_id) {
    convBadge.classList.remove("hidden");
    convBadge.textContent = `conv:${tel.conversation_id.slice(0, 8)}`;
  } else {
    convBadge.classList.add("hidden");
  }

  // Action buttons
  const canResume = [
    "INSPECTED",
    "EXTRACTED",
    "FAILED",
    "RATE_LIMITED",
    "CANCELLED",
  ].includes(job.status);
  const isRunning = job.status === "IN_PROGRESS";
  el("resume-btn").classList.toggle("hidden", !canResume);
  el("resume-btn-label").textContent = job.status === "INSPECTED" ? "Start Translation" : "Resume";
  el("cancel-btn").classList.toggle("hidden", !isRunning);

  // Alert banner
  if (job.error_message) {
    showAlert(job.error_message, job.status === "CANCELLED" ? "warning" : "error");
  } else if (!job.needs_translation && job.skip_reason) {
    showAlert(`Skipped translation: ${job.skip_reason}`, "warning");
  } else {
    showAlert("", "info");
  }

  renderStepper(detail);

  // KPI strip
  el("kpi-pages").textContent = `${job.page_count} pp`;
  el("kpi-engine").textContent = job.is_scanned ? `${job.recommended_engine} (scanned)` : job.recommended_engine;
  el("kpi-lang").textContent = `${job.detected_primary_lang || "auto"} -> ${job.target_lang}`;
  el("kpi-ratio").textContent = `Target ratio: ${(job.target_lang_ratio * 100).toFixed(1)}%`;

  const doneSecs = detail.sections.filter((s) =>
    ["TRANSLATED", "SKIPPED"].includes(s.status)
  ).length;
  el("kpi-progress").textContent =
    detail.sections.length > 0
      ? `${doneSecs}/${detail.sections.length} sec · ${detail.completed_chunks}/${detail.total_chunks} chk`
      : "Pending extract";
  const pct =
    detail.total_chunks > 0
      ? Math.round((detail.completed_chunks / detail.total_chunks) * 100)
      : job.status === "COMPLETED"
        ? 100
        : 0;
  el("kpi-progress-bar").style.width = `${pct}%`;

  updateElapsedTimer(detail);
  el("kpi-tool-calls").textContent = `${tel.tool_calls_count || 0} MCP calls`;
  el("kpi-tokens").textContent = formatNumber(tel.total_tokens || 0);
  el("kpi-tokens-breakdown").textContent =
    `In ${formatNumber(tel.input_tokens)} · Out ${formatNumber(tel.output_tokens)} · Think ${formatNumber(tel.thinking_tokens)}`;

  el("tab-count-sections").textContent = String(detail.sections.length);
  el("download-logs-link").href = `/api/jobs/${job.job_id}/logs?download=true`;

  renderSectionsTable(detail);
  renderGlossary(detail.glossary || {});
  renderPdfPreview(detail);
}

/* Workspace Tabs */
function setWorkspaceTab(tab) {
  state.workspaceTab = tab;
  document.querySelectorAll("[data-ws-tab]").forEach((btn) => {
    const active = btn.dataset.wsTab === tab;
    btn.classList.toggle("active", active);
    btn.setAttribute("aria-selected", active ? "true" : "false");
  });
  el("ws-panel-console").classList.toggle("hidden", tab !== "console");
  el("ws-panel-sections").classList.toggle("hidden", tab !== "sections");
  el("ws-panel-pdf").classList.toggle("hidden", tab !== "pdf");
}

/* Logs Rendering */
function renderLogs() {
  const container = el("logs-container");
  el("tab-count-logs").textContent = String(state.logs.length);

  const q = state.logQuery.trim().toLowerCase();
  const filtered = state.logs.filter((entry) => {
    if (state.logCategory !== "all" && entry.category !== state.logCategory) {
      return false;
    }
    if (!q) return true;
    const text = [
      entry.summary || "",
      entry.tool_name || "",
      entry.message || "",
      entry.state || "",
    ]
      .join(" ")
      .toLowerCase();
    return text.includes(q);
  });

  if (filtered.length === 0) {
    container.innerHTML = `<div class="logs-empty">${
      state.logs.length === 0
        ? "No agy execution logs recorded for this job yet."
        : "No log entries match the current filter."
    }</div>`;
    return;
  }

  container.innerHTML = "";
  filtered.forEach((entry) => {
    const row = document.createElement("div");
    row.className = `log-row ${entry.is_error ? "is-error" : ""}`;
    const catClass = `log-cat-${entry.category || "system"}`;
    const durBadge =
      entry.duration_seconds !== null && entry.duration_seconds !== undefined
        ? `<span class="log-duration tabular">${Number(entry.duration_seconds).toFixed(2)}s</span>`
        : "";
    const stateTag = entry.state
      ? `<span class="mono-tag">${escapeHtml(entry.state)}</span>`
      : "";

    let detailHtml = "";
    const payloadParts = [];
    if (entry.args_preview !== null && entry.args_preview !== undefined) {
      const formatted =
        typeof entry.args_preview === "string"
          ? entry.args_preview
          : JSON.stringify(entry.args_preview, null, 2);
      payloadParts.push(`Args:\n${formatted}`);
    }
    if (entry.output_preview) {
      payloadParts.push(`Output:\n${entry.output_preview}`);
    }
    if (entry.message && entry.category !== "stderr") {
      payloadParts.push(`Message:\n${entry.message}`);
    }
    if (payloadParts.length > 0) {
      detailHtml = `
        <details class="log-details">
          <summary>Inspect payload</summary>
          <pre class="log-payload-pre">${escapeHtml(payloadParts.join("\n\n"))}</pre>
        </details>
      `;
    }

    row.innerHTML = `
      <div class="log-row-main">
        <span class="log-time tabular">${formatTime(entry.timestamp)}</span>
        <span class="log-cat-badge ${escapeHtml(catClass)}">${escapeHtml(entry.category || entry.event_type)}</span>
        ${stateTag}
        <span class="log-summary">${escapeHtml(entry.summary || entry.message || entry.event_type)}</span>
        ${durBadge}
      </div>
      ${detailHtml}
    `;
    container.appendChild(row);
  });

  if (el("logs-autoscroll").checked) {
    container.scrollTop = container.scrollHeight;
  }
}

/* Sections & Interactive Chunk Inspector */
function renderSectionsTable(detail) {
  const tbody = el("sections-tbody");
  tbody.innerHTML = "";
  if (!detail.sections.length) {
    const tr = document.createElement("tr");
    tr.innerHTML = '<td colspan="4" class="panel-hint">Sections populate once extract_ir_and_outline completes.</td>';
    tbody.appendChild(tr);
    return;
  }

  detail.sections.forEach((sec) => {
    const tr = document.createElement("tr");
    tr.className = `section-row ${sec.section_id === state.selectedSectionId ? "selected" : ""}`;
    tr.tabIndex = 0;
    tr.innerHTML = `
      <td title="${escapeHtml(sec.title)}"><strong>${escapeHtml(sec.section_id)}</strong> · ${escapeHtml(sec.title)}</td>
      <td>${escapeHtml(sec.detected_lang || "-")}</td>
      <td class="tabular">${sec.chunk_count}</td>
      <td><span class="status-pill status-${escapeHtml(sec.status)}">${escapeHtml(sec.status)}</span></td>
    `;
    const openSec = () => loadSectionChunks(detail.job.job_id, sec.section_id);
    tr.addEventListener("click", openSec);
    tr.addEventListener("keydown", (e) => {
      if (e.key === "Enter" || e.key === " ") {
        e.preventDefault();
        openSec();
      }
    });
    tbody.appendChild(tr);
  });
}

async function loadSectionChunks(jobId, sectionId) {
  state.selectedSectionId = sectionId;
  if (state.currentDetail) renderSectionsTable(state.currentDetail);

  const badge = el("inspector-section-badge");
  badge.textContent = sectionId;
  badge.classList.remove("hidden");

  const body = el("chunk-inspector-body");
  body.innerHTML = '<div class="inspector-placeholder">Loading section chunks...</div>';

  try {
    const res = await fetch(`/api/jobs/${jobId}/sections/${encodeURIComponent(sectionId)}`);
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const data = await res.json();
    el("inspector-title").textContent = data.section?.title || "Section Chunk Inspector";

    if (!data.chunks || data.chunks.length === 0) {
      body.innerHTML = '<div class="inspector-placeholder">No chunks found for this section.</div>';
      return;
    }

    body.innerHTML = "";
    data.chunks.forEach((chunk) => {
      const card = document.createElement("div");
      card.className = "chunk-card";
      const phBadges = (chunk.placeholders || [])
        .map((p) => `<code class="mono-tag">${escapeHtml(p)}</code>`)
        .join("");
      const actionBadge = chunk.action
        ? `<span class="status-pill status-TRANSLATED">${escapeHtml(chunk.action)}</span>`
        : '<span class="status-pill status-PENDING">pending</span>';
      const cacheBadge = chunk.from_cache ? '<span class="mono-tag">cache</span>' : "";
      const translatedDisplay =
        chunk.translated_text !== null && chunk.translated_text !== undefined
          ? escapeHtml(chunk.translated_text)
          : '<span class="panel-hint">Not translated yet</span>';

      card.innerHTML = `
        <div class="chunk-card-head">
          <span class="mono-tag">${escapeHtml(chunk.chunk_id)} · ${escapeHtml(chunk.block_type)}</span>
          <div class="job-item-actions">${cacheBadge}${actionBadge}</div>
        </div>
        ${phBadges ? `<div class="chunk-ph-list">${phBadges}</div>` : ""}
        <div class="chunk-cols">
          <div>
            <span class="chunk-col-label">Source (Masked)</span>
            <pre class="chunk-text">${escapeHtml(chunk.source_masked_text)}</pre>
          </div>
          <div>
            <span class="chunk-col-label">Saved Output</span>
            <pre class="chunk-text">${translatedDisplay}</pre>
          </div>
        </div>
      `;
      body.appendChild(card);
    });
  } catch (err) {
    body.innerHTML = `<div class="inspector-placeholder">Failed to load chunks: ${escapeHtml(err.message)}</div>`;
  }
}

function renderGlossary(glossary) {
  const entries = Object.entries(glossary);
  el("glossary-count-badge").textContent = String(entries.length);
  const wrap = el("glossary-table-wrap");
  wrap.innerHTML = "";

  const q = state.glossaryQuery.trim().toLowerCase();
  const filtered = entries.filter(
    ([src, tgt]) => !q || src.toLowerCase().includes(q) || tgt.toLowerCase().includes(q)
  );

  if (filtered.length === 0) {
    wrap.innerHTML = `<span class="panel-hint">${
      entries.length === 0 ? "No domain glossary terms persisted yet." : "No matching terms."
    }</span>`;
    return;
  }

  filtered.forEach(([src, tgt]) => {
    const item = document.createElement("div");
    item.className = "glossary-item";
    item.innerHTML = `
      <div class="glossary-src">${escapeHtml(src)}</div>
      <div class="glossary-tgt">${escapeHtml(tgt)}</div>
    `;
    wrap.appendChild(item);
  });
}

/* PDF Preview & Theater Mode */
function renderPdfPreview(detail) {
  const job = detail.job;
  const outputs = job.outputs || {};
  const hasMono = Boolean(outputs.mono_pdf);
  const hasBi = Boolean(outputs.bilingual_pdf);

  const dlMono = el("download-mono");
  const dlBi = el("download-bi");
  dlMono.classList.toggle("disabled", !hasMono);
  dlBi.classList.toggle("disabled", !hasBi);
  dlMono.href = hasMono ? `/api/jobs/${job.job_id}/pdf/mono` : "#";
  dlBi.href = hasBi ? `/api/jobs/${job.job_id}/pdf/bilingual` : "#";

  const panes = el("pdf-panes");
  const paneLeft = el("pane-left");
  const paneRight = el("pane-right");
  const frameLeft = el("frame-left");
  const frameRight = el("frame-right");
  const rightStatus = el("right-pane-status");

  const origUrl = `/api/jobs/${job.job_id}/pdf/original`;
  const monoUrl = `/api/jobs/${job.job_id}/pdf/mono`;
  const biUrl = `/api/jobs/${job.job_id}/pdf/bilingual`;

  const setSrc = (frame, url) => {
    if (frame.dataset.loadedSrc !== url) {
      frame.src = url;
      frame.dataset.loadedSrc = url;
    }
  };

  if (state.pdfView === "dual") {
    panes.classList.remove("single");
    paneLeft.classList.remove("hidden");
    paneRight.classList.remove("hidden");
    el("pane-left-label").textContent = "Original PDF";
    setSrc(frameLeft, origUrl);

    if (hasMono) {
      el("pane-right-label").textContent = "Translated Monolingual PDF";
      rightStatus.textContent = "Ready";
      setSrc(frameRight, monoUrl);
    } else if (hasBi) {
      el("pane-right-label").textContent = "Translated Bilingual PDF";
      rightStatus.textContent = "Ready";
      setSrc(frameRight, biUrl);
    } else {
      el("pane-right-label").textContent = "Translated Output";
      rightStatus.textContent = "Pending render...";
      frameRight.removeAttribute("src");
      delete frameRight.dataset.loadedSrc;
    }
  } else {
    panes.classList.add("single");
    paneRight.classList.add("hidden");
    paneLeft.classList.remove("hidden");

    if (state.pdfView === "bilingual") {
      el("pane-left-label").textContent = "Bilingual Side-by-Side (2-Up)";
      if (hasBi) {
        setSrc(frameLeft, biUrl);
      } else {
        frameLeft.removeAttribute("src");
        delete frameLeft.dataset.loadedSrc;
      }
    } else if (state.pdfView === "mono") {
      el("pane-left-label").textContent = "Monolingual Translated PDF";
      if (hasMono) {
        setSrc(frameLeft, monoUrl);
      } else {
        frameLeft.removeAttribute("src");
        delete frameLeft.dataset.loadedSrc;
      }
    } else {
      el("pane-left-label").textContent = "Original Source PDF";
      setSrc(frameLeft, origUrl);
    }
  }
}

function toggleTheaterMode() {
  const shell = el("app-shell");
  const active = shell.classList.toggle("theater-mode");
  const btn = el("theater-btn");
  btn.setAttribute("aria-pressed", active ? "true" : "false");
  el("theater-btn-label").textContent = active ? "Exit Theater" : "Theater Mode";
}

/* Initialization & Event Wiring */
function setupEventListeners() {
  el("register-mcp-btn").addEventListener("click", handleRegisterMcp);

  document.querySelectorAll("[data-source-tab]").forEach((btn) => {
    btn.addEventListener("click", () => setSourceTab(btn.dataset.sourceTab));
  });

  const dropzone = el("dropzone");
  const pdfInput = el("pdf-input");
  dropzone.addEventListener("click", () => pdfInput.click());
  dropzone.addEventListener("keydown", (e) => {
    if (e.key === "Enter" || e.key === " ") {
      e.preventDefault();
      pdfInput.click();
    }
  });
  dropzone.addEventListener("dragover", (e) => {
    e.preventDefault();
    dropzone.classList.add("dragover");
  });
  dropzone.addEventListener("dragleave", () => dropzone.classList.remove("dragover"));
  dropzone.addEventListener("drop", (e) => {
    e.preventDefault();
    dropzone.classList.remove("dragover");
    addFilesToQueue(e.dataTransfer.files);
  });
  pdfInput.addEventListener("change", () => {
    if (pdfInput.files.length > 0) {
      addFilesToQueue(pdfInput.files);
      pdfInput.value = "";
    }
  });

  el("queued-files-list").addEventListener("click", (e) => {
    const btn = e.target.closest("[data-remove-idx]");
    if (!btn) return;
    const idx = Number(btn.dataset.removeIdx);
    state.selectedFiles.splice(idx, 1);
    renderFileQueue();
  });

  el("upload-form").addEventListener("submit", (e) => {
    e.preventDefault();
    submitComposer({ autoStart: true });
  });
  el("inspect-only-btn").addEventListener("click", () => submitComposer({ autoStart: false }));

  el("refresh-jobs-btn").addEventListener("click", loadJobs);
  el("jobs-search-input").addEventListener("input", (e) => {
    state.jobQuery = e.target.value;
    renderJobsList();
  });
  document.querySelectorAll("[data-job-filter]").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.jobFilter = btn.dataset.jobFilter;
      document.querySelectorAll("[data-job-filter]").forEach((b) =>
        b.classList.toggle("active", b === btn)
      );
      renderJobsList();
    });
  });

  el("resume-btn").addEventListener("click", async () => {
    if (!state.currentJobId) return;
    const fd = new FormData();
    const m = el("model-input").value.trim();
    const ef = el("effort-select").value.trim();
    if (m) fd.append("model", m);
    if (ef) fd.append("effort", ef);
    await fetch(`/api/jobs/${state.currentJobId}/resume`, { method: "POST", body: fd });
    await selectJob(state.currentJobId);
    await refreshHealth();
  });

  el("cancel-btn").addEventListener("click", async () => {
    if (!state.currentJobId) return;
    el("cancel-btn").disabled = true;
    try {
      await fetch(`/api/jobs/${state.currentJobId}/cancel`, { method: "POST" });
    } finally {
      el("cancel-btn").disabled = false;
    }
  });

  el("theater-btn").addEventListener("click", toggleTheaterMode);
  el("delete-current-btn").addEventListener("click", () => {
    if (!state.currentDetail) return;
    const j = state.currentDetail.job;
    openDeleteDialog(j.job_id, j.title || basename(j.source_pdf_path));
  });

  // Delete dialog accessibility
  el("delete-cancel-btn").addEventListener("click", closeDeleteDialog);
  el("delete-confirm-btn").addEventListener("click", confirmDeleteJob);
  el("delete-dialog").addEventListener("cancel", (e) => {
    e.preventDefault();
    closeDeleteDialog();
  });

  // Workspace tabs + keyboard Left/Right switching
  const wsTabOrder = ["console", "sections", "pdf"];
  document.querySelectorAll("[data-ws-tab]").forEach((btn) => {
    btn.addEventListener("click", () => setWorkspaceTab(btn.dataset.wsTab));
    btn.addEventListener("keydown", (e) => {
      if (e.key !== "ArrowLeft" && e.key !== "ArrowRight") return;
      e.preventDefault();
      const idx = wsTabOrder.indexOf(btn.dataset.wsTab);
      const next =
        e.key === "ArrowRight"
          ? wsTabOrder[(idx + 1) % wsTabOrder.length]
          : wsTabOrder[(idx - 1 + wsTabOrder.length) % wsTabOrder.length];
      setWorkspaceTab(next);
      el(`ws-tab-${next}`).focus();
    });
  });

  // Console filters & actions
  document.querySelectorAll("[data-log-cat]").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.logCategory = btn.dataset.logCat;
      document.querySelectorAll("[data-log-cat]").forEach((b) =>
        b.classList.toggle("active", b === btn)
      );
      renderLogs();
    });
  });
  el("logs-search-input").addEventListener("input", (e) => {
    state.logQuery = e.target.value;
    renderLogs();
  });
  el("copy-logs-btn").addEventListener("click", async () => {
    if (!state.logs.length) return;
    const text = state.logs.map((l) => JSON.stringify(l)).join("\n");
    await navigator.clipboard.writeText(text);
    setComposerFeedback("Copied agy logs to clipboard.", "ok");
  });

  // Glossary filter & copy
  el("glossary-search-input").addEventListener("input", (e) => {
    state.glossaryQuery = e.target.value;
    if (state.currentDetail) renderGlossary(state.currentDetail.glossary || {});
  });
  el("copy-glossary-btn").addEventListener("click", async () => {
    if (!state.currentDetail) return;
    await navigator.clipboard.writeText(
      JSON.stringify(state.currentDetail.glossary || {}, null, 2)
    );
    setComposerFeedback("Copied glossary JSON to clipboard.", "ok");
  });

  // PDF view mode
  document.querySelectorAll("[data-pdf-view]").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.pdfView = btn.dataset.pdfView;
      document.querySelectorAll("[data-pdf-view]").forEach((b) =>
        b.classList.toggle("active", b === btn)
      );
      if (state.currentDetail) renderPdfPreview(state.currentDetail);
    });
  });
}

(async function bootstrap() {
  initTheme();
  setupEventListeners();
  await Promise.all([refreshHealth(), loadJobs()]);
  if (state.jobs.length > 0 && !state.currentJobId) {
    await selectJob(state.jobs[0].job.job_id);
  }
})();
