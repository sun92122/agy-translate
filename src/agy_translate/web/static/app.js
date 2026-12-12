const THEME_KEY = "agy_translate_theme";
const { t, detectBrowserLocale, setLocale } = window.AgyI18n;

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
  pdfPage: 1,
  pdfMaxPages: 1,
  pdfZoom: 1.0,
  pdfFitWidth: true,
  pdfSyncScroll: true,
  pdfSyncLock: null,
  pdfMetaCache: {},
  pdfObservers: { left: null, right: null },
  pdfRenderedKey: { left: "", right: "" },
  pdfStackPages: { left: 0, right: 0 },
  pdfRenderSeq: 0,
  selectedFiles: [],
  selectedSectionId: null,
  glossaryQuery: "",
  eventSource: null,
  timerInterval: null,
  pendingDeleteJobId: null,
  lastFocusedBeforeDialog: null,
  setupWizardDismissed: false,
  lastHealth: null,
  agyInfo: null,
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
  if (!pathStr) return t("untitledDoc");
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
  applyTheme(saved === "dark" || saved === "light" ? saved : "light");
  el("theme-toggle-btn").addEventListener("click", () => {
    const current = document.documentElement.getAttribute("data-theme") || "light";
    applyTheme(current === "dark" ? "light" : "dark");
  });
}

/* Health & MCP Setup */
function installCommandForPlatform(platform) {
  if (platform === "windows") {
    return "irm https://antigravity.google/cli/install.ps1 | iex";
  }
  return "curl -fsSL https://antigravity.google/cli/install.sh | bash";
}

function updateSetupWizard(data, { forceShow = false } = {}) {
  const card = el("setup-wizard-card");
  if (!card) return;
  const needsSetup = !data.agy_available || !data.mcp_registered;
  if (forceShow) {
    state.setupWizardDismissed = false;
    card.classList.remove("hidden");
  } else if (needsSetup && !state.setupWizardDismissed) {
    card.classList.remove("hidden");
  } else if (!needsSetup && card.dataset.manualOpen !== "1") {
    card.classList.add("hidden");
  }

  el("setup-install-cmd").textContent = installCommandForPlatform(data.platform);
  if (data.mcp_command) {
    el("setup-mcp-cmd").textContent = data.mcp_command;
  }

  const s1 = el("setup-step1-status");
  s1.textContent = data.agy_available ? t("setupStatusDone") : t("setupStatusRequired");
  s1.className = `status-pill ${data.agy_available ? "status-COMPLETED" : "status-FAILED"}`;

  const s2 = el("setup-step2-status");
  s2.textContent = data.agy_available ? t("setupStatusVerify") : t("setupStatusRequired");
  s2.className = `status-pill ${data.agy_available ? "status-PENDING" : "status-SKIPPED"}`;

  const s3 = el("setup-step3-status");
  s3.textContent = data.mcp_registered ? t("setupStatusDone") : t("setupStatusRequired");
  s3.className = `status-pill ${data.mcp_registered ? "status-COMPLETED" : "status-SKIPPED"}`;

  const regStepBtn = el("setup-register-mcp-btn");
  regStepBtn.disabled = !data.agy_available;
  regStepBtn.textContent = data.mcp_registered ? t("setupBtnReregister") : t("setupBtnRegister");
}

async function refreshHealth() {
  try {
    const res = await fetch("/api/health");
    const data = await res.json();
    state.lastHealth = data;

    const agyBadge = el("health-agy-badge");
    const agyText = el("health-agy-text");
    if (data.agy_available) {
      agyBadge.className = "sys-pill ok";
      agyText.textContent = data.agy_version
        ? t("agyVersion", { version: data.agy_version })
        : t("agyReady");
    } else {
      agyBadge.className = "sys-pill error";
      agyText.textContent = t("agyNotFound");
    }

    const mcpBadge = el("health-mcp-badge");
    const mcpText = el("health-mcp-text");
    const regBtn = el("register-mcp-btn");
    if (data.mcp_registered) {
      mcpBadge.className = "sys-pill ok";
      mcpText.textContent = t("mcpRegistered");
      regBtn.classList.add("hidden");
    } else if (data.agy_available) {
      mcpBadge.className = "sys-pill warn";
      mcpText.textContent = t("mcpMissing");
      regBtn.classList.remove("hidden");
    } else {
      mcpBadge.className = "sys-pill muted";
      mcpText.textContent = t("mcpUnavailable");
      regBtn.classList.add("hidden");
    }

    const activeBadge = el("active-jobs-badge");
    const activeText = el("active-jobs-text");
    if (data.active_jobs > 0) {
      activeBadge.classList.remove("hidden");
      activeText.textContent = t("activeRunning", { count: data.active_jobs });
    } else {
      activeBadge.classList.add("hidden");
    }

    updateSetupWizard(data);
  } catch {
    el("health-agy-badge").className = "sys-pill error";
    el("health-agy-text").textContent = t("serverOffline");
  }
}

async function handleRegisterMcp({ force = false } = {}) {
  const btn = el("register-mcp-btn");
  const wizBtn = el("setup-register-mcp-btn");
  btn.disabled = true;
  if (wizBtn) wizBtn.disabled = true;
  try {
    const endpoint = force ? "/api/setup/register-mcp?force=true" : "/api/setup/register-mcp";
    const res = await fetch(endpoint, { method: "POST" });
    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      throw new Error(err.detail || `HTTP ${res.status}`);
    }
    await refreshHealth();
    setComposerFeedback(t("fbMcpRegistered"), "ok");
  } catch (err) {
    setComposerFeedback(t("fbMcpFailed", { msg: err.message }), "error");
  } finally {
    btn.disabled = false;
    if (wizBtn && state.lastHealth) {
      wizBtn.disabled = !state.lastHealth.agy_available;
    }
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
    setComposerFeedback(t("fbInvalidPdf"), "error");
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
  setComposerFeedback(t("fbFilesQueued", { count: state.selectedFiles.length }), "ok");
}

function getSelectedModelAndEffort() {
  const familySelect = el("model-family-select");
  const effortSelect = el("model-effort-select");
  const familyId = familySelect ? familySelect.value.trim() : "";
  const effortOrModel = effortSelect ? effortSelect.value.trim() : "";
  if (!familyId) {
    return { model: "", effort: effortOrModel };
  }
  return { model: effortOrModel || familyId, effort: "" };
}

function formatResetTime(isoStr) {
  if (!isoStr) return "";
  const dt = new Date(isoStr);
  if (Number.isNaN(dt.getTime())) return isoStr;
  return dt.toLocaleString(undefined, {
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

function updateResolvedModelPreview() {
  const preview = el("resolved-model-preview");
  if (!preview) return;
  const { model, effort } = getSelectedModelAndEffort();
  if (model) {
    preview.textContent = `--model ${model}`;
  } else if (effort) {
    preview.textContent = `${t("modelDefaultOption")} · --effort ${effort}`;
  } else {
    preview.textContent = t("modelDefaultOption");
  }
}

function syncEffortDropdownForFamily({ keepSelectedModel = "" } = {}) {
  const familySelect = el("model-family-select");
  const effortSelect = el("model-effort-select");
  if (!familySelect || !effortSelect) return;

  const selectedFamilyId = familySelect.value;
  const models = Array.isArray(state.agyInfo?.models) ? state.agyInfo.models : [];
  const family = models.find((m) => m.id === selectedFamilyId) || null;

  effortSelect.innerHTML = "";
  if (!selectedFamilyId || !family) {
    effortSelect.disabled = false;
    const defaults = [
      { value: "", label: t("effortDefault") },
      { value: "none", label: t("effortNone") },
      { value: "low", label: t("effortLow") },
      { value: "medium", label: t("effortMedium") },
      { value: "high", label: t("effortHigh") },
      { value: "xhigh", label: t("effortXHigh") },
      { value: "max", label: t("effortMax") },
    ];
    defaults.forEach((opt) => {
      const option = document.createElement("option");
      option.value = opt.value;
      option.textContent = opt.label;
      effortSelect.appendChild(option);
    });
  } else if (Array.isArray(family.efforts) && family.efforts.length > 0) {
    effortSelect.disabled = false;
    family.efforts.forEach((eff) => {
      const option = document.createElement("option");
      option.value = eff.model_id;
      option.textContent = eff.label;
      effortSelect.appendChild(option);
    });
    const preferred =
      keepSelectedModel && family.efforts.some((e) => e.model_id === keepSelectedModel)
        ? keepSelectedModel
        : family.default_model_id;
    effortSelect.value = preferred;
  } else {
    const option = document.createElement("option");
    option.value = family.default_model_id;
    option.textContent = t("effortFixedOption");
    effortSelect.appendChild(option);
    effortSelect.disabled = true;
  }

  updateResolvedModelPreview();
}

function renderModelFamilyDropdown() {
  const familySelect = el("model-family-select");
  if (!familySelect) return;

  const prevFamily = familySelect.value;
  const prevModelOrEffort = el("model-effort-select")?.value || "";
  const models = Array.isArray(state.agyInfo?.models) ? state.agyInfo.models : [];

  familySelect.innerHTML = "";
  const defaultOpt = document.createElement("option");
  defaultOpt.value = "";
  defaultOpt.textContent = t("modelDefaultOption");
  familySelect.appendChild(defaultOpt);

  models.forEach((fam) => {
    const opt = document.createElement("option");
    opt.value = fam.id;
    opt.textContent = fam.name;
    familySelect.appendChild(opt);
  });

  if (prevFamily && models.some((m) => m.id === prevFamily)) {
    familySelect.value = prevFamily;
  }
  syncEffortDropdownForFamily({ keepSelectedModel: prevModelOrEffort });
}

function renderQuotaDisplay() {
  const pill = el("quota-pill-btn");
  const pillText = el("quota-pill-text");
  const groupsGrid = el("quota-groups-grid");
  const descEl = el("quota-panel-desc");
  const info = state.agyInfo;

  if (!info || !info.agy_available) {
    pill.classList.add("hidden");
    return;
  }

  const groups = Array.isArray(info.quota_groups) ? info.quota_groups : [];
  if (groups.length === 0) {
    pill.classList.add("hidden");
    groupsGrid.innerHTML = `<span class="panel-hint">${escapeHtml(t("quotaEmpty"))}</span>`;
    return;
  }

  pill.classList.remove("hidden");
  const primaryGroup = groups[0];
  const fiveH = primaryGroup.buckets.find((b) => b.window === "5h");
  const weekly = primaryGroup.buckets.find((b) => b.window === "weekly");
  const parts = [];
  if (fiveH) parts.push(`5h ${fiveH.remaining_percent}%`);
  if (weekly) parts.push(`Wk ${weekly.remaining_percent}%`);
  const minPct = Math.min(
    fiveH ? fiveH.remaining_percent : 100,
    weekly ? weekly.remaining_percent : 100
  );
  pill.className = `sys-pill clickable ${
    minPct >= 50 ? "ok" : minPct >= 20 ? "warn" : "error"
  }`;
  pillText.textContent = t("quotaPillLabel", { summary: parts.join(" · ") || "OK" });

  descEl.textContent = info.quota_description || "";
  groupsGrid.innerHTML = "";
  groups.forEach((grp) => {
    const card = document.createElement("div");
    card.className = "quota-group-card";
    const bucketsHtml = (grp.buckets || [])
      .map((b) => {
        const label =
          b.window === "5h"
            ? t("quotaWindow5h")
            : b.window === "weekly"
              ? t("quotaWindowWeekly")
              : b.name;
        const barCls =
          b.remaining_percent >= 50 ? "" : b.remaining_percent >= 20 ? "warn" : "danger";
        const resetFormatted = b.reset_time ? formatResetTime(b.reset_time) : "";
        const resetText = resetFormatted ? t("quotaResetAt", { time: resetFormatted }) : "";
        return `
          <div class="quota-bucket-row">
            <div class="quota-bucket-head">
              <span>${escapeHtml(label)}</span>
              <span class="tabular">${b.remaining_percent}%</span>
            </div>
            <div class="quota-bar-track">
              <div class="quota-bar-fill ${barCls}" style="width:${b.remaining_percent}%"></div>
            </div>
            ${resetText ? `<span class="quota-bucket-reset">${escapeHtml(resetText)}</span>` : ""}
          </div>
        `;
      })
      .join("");

    card.innerHTML = `
      <div>
        <div class="quota-group-title">${escapeHtml(grp.name)}</div>
        ${grp.description ? `<div class="quota-group-desc">${escapeHtml(grp.description)}</div>` : ""}
      </div>
      ${bucketsHtml}
    `;
    groupsGrid.appendChild(card);
  });
}

async function fetchAgyInfo({ refresh = false } = {}) {
  const btn = el("refresh-models-btn");
  const quotaBtn = el("quota-refresh-btn");
  if (btn) btn.disabled = true;
  if (quotaBtn) quotaBtn.disabled = true;
  try {
    const url = refresh ? "/api/agy/info?refresh=true" : "/api/agy/info";
    const res = await fetch(url);
    if (!res.ok) return;
    state.agyInfo = await res.json();
    renderQuotaDisplay();
    renderModelFamilyDropdown();
  } catch {
    // non-fatal
  } finally {
    if (btn) btn.disabled = false;
    if (quotaBtn) quotaBtn.disabled = false;
  }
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
  const { model, effort } = getSelectedModelAndEffort();
  if (model) fd.append("model", model);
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
        setComposerFeedback(t("fbEnterArxiv"), "error");
        return;
      }
      endpoint = "/api/jobs/arxiv";
      fd.append("arxiv_id", arxivVal);
      appendCommonFormFields(fd, { autoStart });
      setComposerFeedback(t("fbDownloadingArxiv"), "");
    } else {
      if (state.selectedFiles.length === 0) {
        setComposerFeedback(t("fbSelectPdf"), "error");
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
      setComposerFeedback(autoStart ? t("fbUploading") : t("fbInspecting"), "");
    }

    const res = await fetch(endpoint, { method: "POST", body: fd });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      throw new Error(data.detail || `HTTP ${res.status}`);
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
        autoStart ? t("fbJobStarted") : t("fbInspectReady"),
        "ok"
      );
    }
  } catch (err) {
    setComposerFeedback(`${err.message}`, "error");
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
    empty.textContent = state.jobs.length === 0 ? t("noJobsYet") : t("noMatchingJobs");
    list.appendChild(empty);
    return;
  }

  filtered.forEach((detail) => {
    const job = detail.job;
    const doneSecs = detail.sections.filter((s) =>
      ["TRANSLATED", "SKIPPED"].includes(s.status)
    ).length;
    const totalSecs = detail.sections.length;
    const pct = totalSecs > 0
      ? Math.round((doneSecs / totalSecs) * 100)
      : job.status === "COMPLETED"
        ? 100
        : 0;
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
            aria-label="${escapeHtml(t("btnDelete"))} ${escapeHtml(label)}"
            title="${escapeHtml(t("btnDelete"))}"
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
  el("delete-dialog-body").textContent = t("deleteConfirmMsg", { label, jobId });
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
    setComposerFeedback(t("fbDeletedJob", { jobId }), "ok");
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
  const isNewJob = state.currentJobId !== jobId;
  closeEventStream();
  state.currentJobId = jobId;
  state.logs = [];
  state.selectedSectionId = null;
  if (isNewJob) {
    state.pdfPage = 1;
    state.pdfMaxPages = 1;
    state.pdfRenderedKey.left = "";
    state.pdfRenderedKey.right = "";
  }
  clearAgentStreamCard();
  el("chunk-inspector-body").innerHTML =
    `<div class="inspector-placeholder">${escapeHtml(t("inspectorPlaceholder"))}</div>`;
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
      ? t("step2Summary", { sections: detail.sections.length, chunks: detail.total_chunks })
      : t("step2MetaDefault");
  if (activeSec && job.status === "IN_PROGRESS") {
    el("step-meta-translate").textContent = t("step3Translating", { section: activeSec });
  } else {
    el("step-meta-translate").textContent =
      detail.total_chunks > 0
        ? t("step3ChunksSaved", { done: detail.completed_chunks, total: detail.total_chunks })
        : t("step3MetaDefault");
  }
  const hasOutputs = job.outputs && (job.outputs.mono_pdf || job.outputs.bilingual_pdf);
  el("step-meta-render").textContent = hasOutputs ? t("step4Ready") : t("step4MetaDefault");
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

function updateDownloadLinks(detail) {
  const job = detail.job;
  const outputs = job.outputs || {};
  const hasMono = Boolean(outputs.mono_pdf);
  const hasBi = Boolean(outputs.bilingual_pdf);

  const dlMono = el("download-mono");
  const dlBi = el("download-bi");
  dlMono.classList.toggle("disabled", !hasMono);
  dlBi.classList.toggle("disabled", !hasBi);

  if (hasMono) {
    dlMono.href = `/api/jobs/${job.job_id}/pdf/mono?download=true`;
    dlMono.setAttribute("download", "");
  } else {
    dlMono.href = "#";
    dlMono.removeAttribute("download");
  }

  if (hasBi) {
    dlBi.href = `/api/jobs/${job.job_id}/pdf/bilingual?download=true`;
    dlBi.setAttribute("download", "");
  } else {
    dlBi.href = "#";
    dlBi.removeAttribute("download");
  }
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
  const pageText = job.pages ? `pages ${job.pages}` : `${job.page_count} pp`;
  el("job-subtitle").textContent = `${basename(job.source_pdf_path)} · ${pageText} · ${job.output_mode}`;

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
  el("resume-btn-label").textContent =
    job.status === "INSPECTED" ? t("btnStartTranslation") : t("btnResume");
  el("cancel-btn").classList.toggle("hidden", !isRunning);

  // Alert banner
  if (job.error_message) {
    showAlert(job.error_message, job.status === "CANCELLED" ? "warning" : "error");
  } else if (!job.needs_translation && job.skip_reason) {
    showAlert(t("fbSkippedReason", { reason: job.skip_reason }), "warning");
  } else {
    showAlert("", "info");
  }

  renderStepper(detail);

  // KPI strip
  el("kpi-pages").textContent = `${job.page_count} pp`;
  el("kpi-engine").textContent = job.is_scanned
    ? t("kpiScanned", { engine: job.recommended_engine })
    : job.recommended_engine;
  el("kpi-lang").textContent = `${job.detected_primary_lang || "auto"} -> ${job.target_lang}`;
  el("kpi-ratio").textContent = t("kpiRatio", { pct: (job.target_lang_ratio * 100).toFixed(1) });

  const doneSecs = detail.sections.filter((s) =>
    ["TRANSLATED", "SKIPPED"].includes(s.status)
  ).length;
  el("kpi-progress").textContent =
    detail.sections.length > 0
      ? `${doneSecs}/${detail.sections.length} sec · ${detail.completed_chunks}/${detail.total_chunks}`
      : t("kpiPendingExtract");
  const pct =
    detail.total_chunks > 0
      ? Math.round((detail.completed_chunks / detail.total_chunks) * 100)
      : job.status === "COMPLETED"
        ? 100
        : 0;
  el("kpi-progress-bar").style.width = `${pct}%`;

  updateElapsedTimer(detail);
  el("kpi-tool-calls").textContent = t("kpiMcpCalls", { count: tel.tool_calls_count || 0 });
  el("kpi-tokens").textContent = formatNumber(tel.total_tokens || 0);
  el("kpi-tokens-breakdown").textContent = t("kpiTokensBreakdown", {
    inTok: formatNumber(tel.input_tokens),
    outTok: formatNumber(tel.output_tokens),
    thinkTok: formatNumber(tel.thinking_tokens),
  });

  el("tab-count-sections").textContent = String(detail.sections.length);
  el("download-logs-link").href = `/api/jobs/${job.job_id}/logs?download=true`;

  updateDownloadLinks(detail);
  renderSectionsTable(detail);
  renderGlossary(detail.glossary || {});

  // Only render PDF preview images when the PDF Preview tab is active so job switching never triggers unnecessary fetches.
  if (state.workspaceTab === "pdf") {
    renderPdfPreview(detail);
  }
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

  if (tab === "pdf" && state.currentDetail) {
    renderPdfPreview(state.currentDetail);
  }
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
    container.innerHTML = `<div class="logs-empty">${escapeHtml(
      state.logs.length === 0 ? t("logsEmpty") : t("logsNoMatch")
    )}</div>`;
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
          <summary>${escapeHtml(t("inspectPayload"))}</summary>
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
    tr.innerHTML = `<td colspan="4" class="panel-hint">${escapeHtml(t("sectionsPending"))}</td>`;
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
  body.innerHTML = `<div class="inspector-placeholder">${escapeHtml(t("loadingChunks"))}</div>`;

  try {
    const res = await fetch(`/api/jobs/${jobId}/sections/${encodeURIComponent(sectionId)}`);
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const data = await res.json();
    el("inspector-title").textContent = data.section?.title || t("chunkInspectorTitle");

    if (!data.chunks || data.chunks.length === 0) {
      body.innerHTML = `<div class="inspector-placeholder">${escapeHtml(t("noChunksFound"))}</div>`;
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
          : `<span class="panel-hint">${escapeHtml(t("notTranslatedYet"))}</span>`;

      card.innerHTML = `
        <div class="chunk-card-head">
          <span class="mono-tag">${escapeHtml(chunk.chunk_id)} · ${escapeHtml(chunk.block_type)}</span>
          <div class="job-item-actions">${cacheBadge}${actionBadge}</div>
        </div>
        ${phBadges ? `<div class="chunk-ph-list">${phBadges}</div>` : ""}
        <div class="chunk-cols">
          <div>
            <span class="chunk-col-label">${escapeHtml(t("chunkSourceLabel"))}</span>
            <pre class="chunk-text">${escapeHtml(chunk.source_masked_text)}</pre>
          </div>
          <div>
            <span class="chunk-col-label">${escapeHtml(t("chunkOutputLabel"))}</span>
            <pre class="chunk-text">${translatedDisplay}</pre>
          </div>
        </div>
      `;
      body.appendChild(card);
    });
  } catch (err) {
    body.innerHTML = `<div class="inspector-placeholder">${escapeHtml(err.message)}</div>`;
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
    wrap.innerHTML = `<span class="panel-hint">${escapeHtml(
      entries.length === 0 ? t("glossaryEmpty") : t("glossaryNoMatch")
    )}</span>`;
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

/* Lazy Continuous PDF Page Stack + Dual-Pane Sync (Zero Unintended Downloads) */
async function fetchPdfMeta(jobId, variant, signature) {
  const key = `${jobId}:${variant}:${signature}`;
  if (state.pdfMetaCache[key]) {
    return state.pdfMetaCache[key];
  }
  const res = await fetch(`/api/jobs/${jobId}/pdf/${variant}/meta`);
  if (!res.ok) {
    return null;
  }
  const meta = await res.json();
  state.pdfMetaCache[key] = meta;
  return meta;
}

function desiredRenderScale() {
  if (state.pdfFitWidth) return 1.5;
  return Math.min(2.5, Math.max(0.85, 1.5 * state.pdfZoom));
}

function applyZoomToStacks({ preserveScroll = true } = {}) {
  el("pdf-zoom-label").textContent = state.pdfFitWidth
    ? t("pdfFitWidth")
    : `${Math.round(state.pdfZoom * 100)}%`;

  const sides = ["left", "right"];
  const savedRatios = {};
  if (preserveScroll) {
    sides.forEach((side) => {
      const vp = el(`viewport-${side}`);
      savedRatios[side] = {
        rx: vp.scrollWidth > vp.clientWidth
          ? vp.scrollLeft / Math.max(1, vp.scrollWidth - vp.clientWidth)
          : 0,
        ry: vp.scrollHeight > vp.clientHeight
          ? vp.scrollTop / Math.max(1, vp.scrollHeight - vp.clientHeight)
          : 0,
      };
    });
  }

  const stackWidth = state.pdfFitWidth ? "100%" : `${Math.round(state.pdfZoom * 100)}%`;
  const targetScale = desiredRenderScale();

  sides.forEach((side) => {
    const stack = el(`stack-${side}`);
    stack.style.width = stackWidth;
    stack.querySelectorAll("img.pdf-page-img[data-loaded='1']").forEach((img) => {
      const prevScale = parseFloat(img.dataset.scale || "1.5");
      if (Math.abs(targetScale - prevScale) >= 0.3 && img.dataset.baseUrl) {
        const nextUrl = `${img.dataset.baseUrl}?scale=${targetScale.toFixed(2)}`;
        img.dataset.scale = targetScale.toFixed(2);
        img.src = nextUrl;
      }
    });
  });

  if (preserveScroll) {
    requestAnimationFrame(() => {
      sides.forEach((side) => {
        const vp = el(`viewport-${side}`);
        const ratio = savedRatios[side];
        if (!ratio) return;
        vp.scrollLeft = ratio.rx * Math.max(0, vp.scrollWidth - vp.clientWidth);
        vp.scrollTop = ratio.ry * Math.max(0, vp.scrollHeight - vp.clientHeight);
      });
    });
  }
}

function disconnectPaneObserver(side) {
  if (state.pdfObservers[side]) {
    state.pdfObservers[side].disconnect();
    state.pdfObservers[side] = null;
  }
}

function showPanePlaceholder(side, message) {
  disconnectPaneObserver(side);
  state.pdfRenderedKey[side] = "";
  state.pdfStackPages[side] = 0;
  const stack = el(`stack-${side}`);
  const ph = el(`placeholder-${side}`);
  const statusEl = el(`${side}-pane-status`);
  stack.innerHTML = "";
  stack.classList.add("hidden");
  ph.textContent = message;
  ph.classList.remove("hidden");
  statusEl.textContent = t("pdfPending");
}

function buildPdfPageStack(side, jobId, variant, meta) {
  const renderKey = `${jobId}:${variant}:${meta.page_count}`;
  const stack = el(`stack-${side}`);
  const ph = el(`placeholder-${side}`);
  const viewport = el(`viewport-${side}`);
  const statusEl = el(`${side}-pane-status`);

  ph.classList.add("hidden");
  stack.classList.remove("hidden");
  state.pdfStackPages[side] = meta.page_count;

  if (state.pdfRenderedKey[side] === renderKey && stack.children.length === meta.page_count) {
    applyZoomToStacks({ preserveScroll: true });
    updateVisiblePageIndicator(side);
    return;
  }

  disconnectPaneObserver(side);
  state.pdfRenderedKey[side] = renderKey;
  stack.innerHTML = "";

  const ratios = Array.isArray(meta.page_aspect_ratios) ? meta.page_aspect_ratios : [];
  const scaleStr = desiredRenderScale().toFixed(2);

  for (let p = 1; p <= meta.page_count; p++) {
    const slot = document.createElement("div");
    slot.className = "pdf-page-slot";
    slot.dataset.page = String(p);
    const ratio = ratios[p - 1] && ratios[p - 1] > 0.2 ? ratios[p - 1] : 0.7727;
    slot.style.aspectRatio = String(ratio);

    const badge = document.createElement("span");
    badge.className = "pdf-page-badge tabular";
    badge.textContent = String(p);

    const loading = document.createElement("span");
    loading.className = "pdf-page-loading";
    loading.textContent = t("pdfLoadingPage");

    const img = document.createElement("img");
    img.className = "pdf-page-img";
    img.alt = `Page ${p}`;
    img.dataset.page = String(p);
    img.dataset.baseUrl = `/api/jobs/${jobId}/pdf/${variant}/page/${p}`;
    img.addEventListener("load", () => {
      loading.classList.add("hidden");
    });
    img.addEventListener("error", () => {
      loading.textContent = t("pdfErrorRender");
      loading.classList.remove("hidden");
    });

    slot.appendChild(badge);
    slot.appendChild(loading);
    slot.appendChild(img);
    stack.appendChild(slot);
  }

  applyZoomToStacks({ preserveScroll: false });
  viewport.scrollTop = 0;
  viewport.scrollLeft = 0;
  statusEl.textContent = `1 / ${meta.page_count}`;

  const observer = new IntersectionObserver(
    (entries) => {
      const currentScale = desiredRenderScale().toFixed(2);
      entries.forEach((entry) => {
        if (!entry.isIntersecting) return;
        const img = entry.target.querySelector("img.pdf-page-img");
        if (!img || img.dataset.loaded === "1") return;
        img.dataset.loaded = "1";
        img.dataset.scale = currentScale;
        img.src = `${img.dataset.baseUrl}?scale=${currentScale}`;
      });
    },
    {
      root: viewport,
      rootMargin: "600px 0px",
      threshold: 0.01,
    }
  );

  stack.querySelectorAll(".pdf-page-slot").forEach((slot) => observer.observe(slot));
  state.pdfObservers[side] = observer;
}

function updateVisiblePageIndicator(side) {
  const viewport = el(`viewport-${side}`);
  const stack = el(`stack-${side}`);
  const total = state.pdfStackPages[side] || 0;
  if (!total || stack.children.length === 0) return;

  const thresholdY = viewport.scrollTop + 36;
  let visiblePage = 1;
  for (const slot of stack.children) {
    if (slot.offsetTop <= thresholdY) {
      visiblePage = parseInt(slot.dataset.page || "1", 10);
    } else {
      break;
    }
  }
  el(`${side}-pane-status`).textContent = `${visiblePage} / ${total}`;
  if (side === "left") {
    state.pdfPage = visiblePage;
    el("pdf-page-input").value = String(visiblePage);
    el("pdf-prev-btn").disabled = visiblePage <= 1;
    el("pdf-next-btn").disabled = visiblePage >= state.pdfMaxPages;
  }
}

function handleViewportScroll(side) {
  updateVisiblePageIndicator(side);
  if (state.pdfView !== "dual" || !state.pdfSyncScroll) return;
  if (state.pdfSyncLock === side) return;

  const other = side === "left" ? "right" : "left";
  const src = el(`viewport-${side}`);
  const dst = el(`viewport-${other}`);
  if (!dst || dst.classList.contains("hidden")) return;

  const maxSrcY = Math.max(0, src.scrollHeight - src.clientHeight);
  const maxSrcX = Math.max(0, src.scrollWidth - src.clientWidth);
  const ratioY = maxSrcY > 0 ? src.scrollTop / maxSrcY : 0;
  const ratioX = maxSrcX > 0 ? src.scrollLeft / maxSrcX : 0;

  state.pdfSyncLock = other;
  dst.scrollTop = ratioY * Math.max(0, dst.scrollHeight - dst.clientHeight);
  dst.scrollLeft = ratioX * Math.max(0, dst.scrollWidth - dst.clientWidth);

  requestAnimationFrame(() => {
    if (state.pdfSyncLock === other) {
      state.pdfSyncLock = null;
    }
  });
}

function scrollPaneToPage(side, pageNum) {
  const viewport = el(`viewport-${side}`);
  const stack = el(`stack-${side}`);
  const total = state.pdfStackPages[side] || 0;
  if (!total || !stack) return;
  const clamped = Math.max(1, Math.min(total, pageNum));
  const slot = stack.querySelector(`.pdf-page-slot[data-page="${clamped}"]`);
  if (!slot) return;
  viewport.scrollTop = Math.max(0, slot.offsetTop - 8);
}

function scrollToPdfPage(pageNum) {
  const clamped = Math.max(1, Math.min(state.pdfMaxPages, pageNum));
  state.pdfPage = clamped;
  el("pdf-page-input").value = String(clamped);
  el("pdf-prev-btn").disabled = clamped <= 1;
  el("pdf-next-btn").disabled = clamped >= state.pdfMaxPages;

  if (state.pdfView === "dual" && state.pdfSyncScroll) {
    state.pdfSyncLock = "right";
    scrollPaneToPage("left", clamped);
    scrollPaneToPage("right", clamped);
    requestAnimationFrame(() => {
      if (state.pdfSyncLock === "right") state.pdfSyncLock = null;
    });
  } else {
    scrollPaneToPage("left", clamped);
  }
}

async function renderPdfPreview(detail) {
  if (!detail || !detail.job) return;
  const renderSeq = ++state.pdfRenderSeq;
  const job = detail.job;
  const outputs = job.outputs || {};
  const hasMono = Boolean(outputs.mono_pdf);
  const hasBi = Boolean(outputs.bilingual_pdf);
  const signature = `${outputs.mono_pdf || ""}|${outputs.bilingual_pdf || ""}`;

  updateDownloadLinks(detail);

  const panes = el("pdf-panes");
  const paneLeft = el("pane-left");
  const paneRight = el("pane-right");
  el("pdf-sync-wrap").classList.toggle("hidden", state.pdfView !== "dual");

  let leftVariant = "original";
  let rightVariant = null;

  if (state.pdfView === "dual") {
    panes.classList.remove("single");
    paneLeft.classList.remove("hidden");
    paneRight.classList.remove("hidden");
    el("pane-left-label").textContent = t("paneOriginal");
    leftVariant = "original";
    if (hasMono) {
      el("pane-right-label").textContent = t("paneMono");
      rightVariant = "mono";
    } else if (hasBi) {
      el("pane-right-label").textContent = t("paneBilingual");
      rightVariant = "bilingual";
    } else {
      el("pane-right-label").textContent = t("paneOutput");
      rightVariant = null;
    }
  } else {
    panes.classList.add("single");
    paneRight.classList.add("hidden");
    paneLeft.classList.remove("hidden");
    if (state.pdfView === "bilingual") {
      el("pane-left-label").textContent = t("paneBilingual");
      leftVariant = hasBi ? "bilingual" : null;
    } else if (state.pdfView === "mono") {
      el("pane-left-label").textContent = t("paneMono");
      leftVariant = hasMono ? "mono" : null;
    } else {
      el("pane-left-label").textContent = t("paneOriginal");
      leftVariant = "original";
    }
  }

  const [leftMeta, rightMeta] = await Promise.all([
    leftVariant ? fetchPdfMeta(job.job_id, leftVariant, signature) : Promise.resolve(null),
    rightVariant ? fetchPdfMeta(job.job_id, rightVariant, signature) : Promise.resolve(null),
  ]);
  if (state.pdfRenderSeq !== renderSeq) return;

  const maxPages = Math.max(
    1,
    leftMeta?.page_count || 0,
    rightMeta?.page_count || 0
  );
  state.pdfMaxPages = maxPages;
  if (state.pdfPage > maxPages) state.pdfPage = maxPages;
  if (state.pdfPage < 1) state.pdfPage = 1;

  el("pdf-page-input").value = String(state.pdfPage);
  el("pdf-page-input").max = String(maxPages);
  el("pdf-total-pages").textContent = t("pdfPageOf", { total: maxPages });
  el("pdf-prev-btn").disabled = state.pdfPage <= 1;
  el("pdf-next-btn").disabled = state.pdfPage >= maxPages;

  if (leftVariant && leftMeta) {
    buildPdfPageStack("left", job.job_id, leftVariant, leftMeta);
  } else {
    showPanePlaceholder("left", t("pdfNotRenderedHint"));
  }

  if (state.pdfView === "dual") {
    if (rightVariant && rightMeta) {
      buildPdfPageStack("right", job.job_id, rightVariant, rightMeta);
    } else {
      showPanePlaceholder("right", t("pdfNotRenderedHint"));
    }
  }
}

function stepPdfPage(delta) {
  if (!state.currentDetail) return;
  scrollToPdfPage(state.pdfPage + delta);
}

function toggleTheaterMode() {
  const shell = el("app-shell");
  const active = shell.classList.toggle("theater-mode");
  const btn = el("theater-btn");
  btn.setAttribute("aria-pressed", active ? "true" : "false");
  el("theater-btn-label").textContent = active ? t("btnExitTheater") : t("btnTheater");
}

/* Initialization & Event Wiring */
function setupEventListeners() {
  el("ui-lang-select").addEventListener("change", (e) => {
    setLocale(e.target.value, { persist: true });
    refreshHealth();
    renderQuotaDisplay();
    renderModelFamilyDropdown();
    renderJobsList();
    if (state.currentDetail) {
      renderJobDetail(state.currentDetail);
      renderLogs();
      el("theater-btn-label").textContent = el("app-shell").classList.contains("theater-mode")
        ? t("btnExitTheater")
        : t("btnTheater");
    }
  });

  el("quota-pill-btn").addEventListener("click", () => {
    const panel = el("quota-panel-card");
    const open = panel.classList.toggle("hidden");
    el("quota-pill-btn").setAttribute("aria-expanded", open ? "false" : "true");
  });
  el("quota-close-btn").addEventListener("click", () => {
    el("quota-panel-card").classList.add("hidden");
    el("quota-pill-btn").setAttribute("aria-expanded", "false");
  });
  el("quota-refresh-btn").addEventListener("click", () => fetchAgyInfo({ refresh: true }));
  el("refresh-models-btn").addEventListener("click", () => fetchAgyInfo({ refresh: true }));
  el("model-family-select").addEventListener("change", () => syncEffortDropdownForFamily());
  el("model-effort-select").addEventListener("change", updateResolvedModelPreview);

  el("register-mcp-btn").addEventListener("click", () => handleRegisterMcp({ force: false }));
  el("setup-guide-btn").addEventListener("click", () => {
    const card = el("setup-wizard-card");
    const opening = card.classList.contains("hidden");
    if (opening) {
      card.dataset.manualOpen = "1";
      card.classList.remove("hidden");
      if (state.lastHealth) updateSetupWizard(state.lastHealth, { forceShow: true });
    } else {
      card.dataset.manualOpen = "0";
      state.setupWizardDismissed = true;
      card.classList.add("hidden");
    }
  });
  el("setup-dismiss-btn").addEventListener("click", () => {
    const card = el("setup-wizard-card");
    card.dataset.manualOpen = "0";
    state.setupWizardDismissed = true;
    card.classList.add("hidden");
  });
  el("setup-recheck-btn").addEventListener("click", refreshHealth);
  el("setup-copy-cmd-btn").addEventListener("click", async () => {
    const cmd = el("setup-install-cmd").textContent || "";
    await navigator.clipboard.writeText(cmd);
    setComposerFeedback(t("setupCopiedCmd"), "ok");
  });
  el("setup-register-mcp-btn").addEventListener("click", () => {
    const isForce = Boolean(state.lastHealth?.mcp_registered);
    handleRegisterMcp({ force: isForce });
  });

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
    const { model: m, effort: ef } = getSelectedModelAndEffort();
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
    setComposerFeedback(t("fbCopiedLogs"), "ok");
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
    setComposerFeedback(t("fbCopiedGlossary"), "ok");
  });

  // PDF view mode, pagination & zoom controls
  document.querySelectorAll("[data-pdf-view]").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.pdfView = btn.dataset.pdfView;
      document.querySelectorAll("[data-pdf-view]").forEach((b) =>
        b.classList.toggle("active", b === btn)
      );
      if (state.currentDetail) renderPdfPreview(state.currentDetail);
    });
  });

  el("pdf-prev-btn").addEventListener("click", () => stepPdfPage(-1));
  el("pdf-next-btn").addEventListener("click", () => stepPdfPage(1));
  el("pdf-page-input").addEventListener("change", (e) => {
    const val = parseInt(e.target.value, 10);
    if (!Number.isNaN(val) && state.currentDetail) {
      scrollToPdfPage(val);
    }
  });
  el("pdf-zoom-out-btn").addEventListener("click", () => {
    state.pdfFitWidth = false;
    state.pdfZoom = Math.max(0.5, Number((state.pdfZoom - 0.15).toFixed(2)));
    applyZoomToStacks({ preserveScroll: true });
  });
  el("pdf-zoom-in-btn").addEventListener("click", () => {
    state.pdfFitWidth = false;
    state.pdfZoom = Math.min(2.25, Number((state.pdfZoom + 0.15).toFixed(2)));
    applyZoomToStacks({ preserveScroll: true });
  });
  el("pdf-fit-btn").addEventListener("click", () => {
    state.pdfFitWidth = true;
    state.pdfZoom = 1.0;
    applyZoomToStacks({ preserveScroll: true });
  });
  el("pdf-sync-toggle").addEventListener("change", (e) => {
    state.pdfSyncScroll = e.target.checked;
    if (state.pdfSyncScroll && state.pdfView === "dual") {
      scrollPaneToPage("right", state.pdfPage);
    }
  });
  el("viewport-left").addEventListener("scroll", () => handleViewportScroll("left"), {
    passive: true,
  });
  el("viewport-right").addEventListener("scroll", () => handleViewportScroll("right"), {
    passive: true,
  });
  ["viewport-left", "viewport-right"].forEach((vpId) => {
    el(vpId).addEventListener(
      "wheel",
      (e) => {
        if (!(e.ctrlKey || e.metaKey)) return;
        e.preventDefault();
        state.pdfFitWidth = false;
        const step = e.deltaY < 0 ? 0.1 : -0.1;
        state.pdfZoom = Math.max(0.5, Math.min(2.25, Number((state.pdfZoom + step).toFixed(2))));
        applyZoomToStacks({ preserveScroll: true });
      },
      { passive: false }
    );
  });
  document.addEventListener("keydown", (e) => {
    if (state.workspaceTab !== "pdf") return;
    const tag = document.activeElement?.tagName;
    if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return;
    if (e.key === "ArrowLeft") stepPdfPage(-1);
    if (e.key === "ArrowRight") stepPdfPage(1);
  });
}

(async function bootstrap() {
  const initialLocale = detectBrowserLocale();
  setLocale(initialLocale, { persist: false });
  el("ui-lang-select").value = initialLocale;

  initTheme();
  setupEventListeners();
  renderModelFamilyDropdown();
  await Promise.all([refreshHealth(), loadJobs()]);
  fetchAgyInfo();
  if (state.jobs.length > 0 && !state.currentJobId) {
    await selectJob(state.jobs[0].job.job_id);
  }
})();
