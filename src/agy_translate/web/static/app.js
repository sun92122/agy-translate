const state = {
  selectedFiles: [],
  activeJobId: null,
  eventSource: null,
  previewVariant: "bilingual",
};

const el = (id) => document.getElementById(id);

async function checkHealth() {
  try {
    const res = await fetch("/api/health");
    const data = await res.json();
    const pill = el("health-pill");
    pill.textContent = data.agy_available
      ? `agy CLI ready (v${data.version})`
      : `agy CLI not on PATH (v${data.version})`;
  } catch {
    el("health-pill").textContent = "Server offline";
  }
}

async function refreshJobs() {
  const res = await fetch("/api/jobs");
  const jobs = await res.json();
  const list = el("jobs-list");
  list.innerHTML = "";
  if (!jobs.length) {
    list.innerHTML = '<li class="empty-note">No jobs yet.</li>';
    return;
  }
  for (const detail of jobs) {
    const j = detail.job;
    const li = document.createElement("li");
    li.className = `job-item ${j.job_id === state.activeJobId ? "active" : ""}`;
    const name = j.source_pdf_path.split(/[\\/]/).pop();
    li.innerHTML = `<span>${name}</span><span class="badge ${j.status}">${j.status}</span>`;
    li.onclick = () => selectJob(j.job_id);
    list.appendChild(li);
  }
}

function renderJobDetail(detail) {
  const j = detail.job;
  el("empty-state").classList.add("hidden");
  el("job-panel").classList.remove("hidden");

  el("job-title").textContent = j.title || j.source_pdf_path.split(/[\\/]/).pop();
  el("job-meta").textContent = `${j.job_id} • Target: ${j.target_lang} • Mode: ${j.output_mode}`;

  const badge = el("status-badge");
  badge.textContent = j.status;
  badge.className = `badge ${j.status}`;

  const canResume = ["INSPECTED", "EXTRACTED", "IN_PROGRESS", "FAILED", "RATE_LIMITED"].includes(j.status);
  el("resume-btn").classList.toggle("hidden", !canResume);

  const warnBox = el("warnings-box");
  if (j.warnings && j.warnings.length) {
    warnBox.textContent = j.warnings.join(" ");
    warnBox.classList.remove("hidden");
  } else {
    warnBox.classList.add("hidden");
  }

  const skipBox = el("skip-box");
  if (j.skip_reason) {
    skipBox.textContent = `Skipped: ${j.skip_reason}`;
    skipBox.classList.remove("hidden");
  } else if (j.error_message) {
    skipBox.textContent = `Error: ${j.error_message}`;
    skipBox.classList.remove("hidden");
  } else {
    skipBox.classList.add("hidden");
  }

  el("m-pages").textContent = j.page_count;
  el("m-lang").textContent = j.detected_primary_lang || "unknown";
  el("m-ratio").textContent = `${(j.target_lang_ratio * 100).toFixed(1)}%`;
  el("m-engine").textContent = j.recommended_engine;

  const totalSec = detail.sections.length;
  const doneSec = detail.sections.filter((s) => s.status === "TRANSLATED" || s.status === "SKIPPED").length;
  el("progress-text").textContent = totalSec ? `${doneSec} / ${totalSec} sections` : "Pending extraction";
  el("progress-fill").style.width = totalSec ? `${Math.round((doneSec / totalSec) * 100)}%` : "0%";

  const secList = el("sections-list");
  secList.innerHTML = "";
  for (const s of detail.sections) {
    const row = document.createElement("div");
    row.className = "sec-row";
    row.innerHTML = `<span>${s.section_id}: ${s.title}</span><span class="badge ${s.status}">${s.status}</span>`;
    secList.appendChild(row);
  }

  const gBody = el("glossary-body");
  const entries = Object.entries(detail.glossary || {});
  if (!entries.length) {
    gBody.innerHTML = '<tr><td colspan="2" class="muted">No glossary entries yet.</td></tr>';
  } else {
    gBody.innerHTML = entries
      .map(([src, tgt]) => `<tr><td>${src}</td><td>${tgt}</td></tr>`)
      .join("");
  }

  const origFrame = el("frame-original");
  const origSrc = `/api/jobs/${j.job_id}/pdf/original`;
  if (!origFrame.src.endsWith(origSrc)) {
    origFrame.src = origSrc;
  }

  const hasBi = Boolean(j.outputs && j.outputs.bilingual_pdf);
  const hasMono = Boolean(j.outputs && j.outputs.mono_pdf);
  el("dl-bilingual").classList.toggle("hidden", !hasBi);
  el("dl-mono").classList.toggle("hidden", !hasMono);
  if (hasBi) el("dl-bilingual").href = `/api/jobs/${j.job_id}/pdf/bilingual`;
  if (hasMono) el("dl-mono").href = `/api/jobs/${j.job_id}/pdf/mono`;

  updateTranslatedPreview(j.job_id, hasBi, hasMono);
}

function updateTranslatedPreview(jobId, hasBi, hasMono) {
  const frame = el("frame-translated");
  const title = el("right-pane-title");
  let variant = state.previewVariant;
  if (variant === "bilingual" && !hasBi && hasMono) variant = "mono";
  if (variant === "mono" && !hasMono && hasBi) variant = "bilingual";

  if ((variant === "bilingual" && hasBi) || (variant === "mono" && hasMono)) {
    title.textContent = variant === "bilingual" ? "Bilingual PDF" : "Monolingual PDF";
    const targetSrc = `/api/jobs/${jobId}/pdf/${variant}`;
    if (!frame.src.endsWith(targetSrc)) frame.src = targetSrc;
  } else {
    title.textContent = "Translated PDF (pending render)";
    frame.removeAttribute("src");
  }
}

function subscribeEvents(jobId) {
  if (state.eventSource) {
    state.eventSource.close();
    state.eventSource = null;
  }
  const es = new EventSource(`/api/jobs/${jobId}/events`);
  state.eventSource = es;

  es.addEventListener("progress", (ev) => {
    renderJobDetail(JSON.parse(ev.data));
  });
  es.addEventListener("step_update", (ev) => {
    const msg = JSON.parse(ev.data);
    el("activity-line").textContent = msg.step || msg.message || "";
  });
  es.addEventListener("done", (ev) => {
    renderJobDetail(JSON.parse(ev.data));
    el("activity-line").textContent = "Translation complete.";
    refreshJobs();
    es.close();
  });
  es.addEventListener("error", (ev) => {
    if (ev.data) {
      const err = JSON.parse(ev.data);
      el("activity-line").textContent = err.message || "Job stopped.";
    }
    refreshJobs();
    es.close();
  });
}

async function selectJob(jobId) {
  state.activeJobId = jobId;
  const res = await fetch(`/api/jobs/${jobId}`);
  if (!res.ok) return;
  const detail = await res.json();
  renderJobDetail(detail);
  refreshJobs();
  subscribeEvents(jobId);
}

function setupUpload() {
  const dropzone = el("dropzone");
  const fileInput = el("file-input");
  const startBtn = el("start-btn");

  const setFiles = (files) => {
    state.selectedFiles = Array.from(files || []);
    if (state.selectedFiles.length === 0) {
      el("dropzone-label").textContent = "Drop PDF(s) here or click to browse";
    } else if (state.selectedFiles.length === 1) {
      el("dropzone-label").textContent = `Selected: ${state.selectedFiles[0].name}`;
    } else {
      el("dropzone-label").textContent = `Selected: ${state.selectedFiles.length} PDF files`;
    }
    startBtn.disabled = state.selectedFiles.length === 0;
  };

  dropzone.onclick = () => fileInput.click();
  fileInput.onchange = () => setFiles(fileInput.files);
  dropzone.ondragover = (e) => { e.preventDefault(); dropzone.classList.add("dragover"); };
  dropzone.ondragleave = () => dropzone.classList.remove("dragover");
  dropzone.ondrop = (e) => {
    e.preventDefault();
    dropzone.classList.remove("dragover");
    if (e.dataTransfer.files.length) setFiles(e.dataTransfer.files);
  };

  const appendCommonOptions = (form) => {
    form.append("target_lang", el("target-lang").value);
    form.append("output_mode", el("output-mode").value);
    form.append("translate_tables", String(el("translate-tables").checked));
    form.append("translate_captions", String(el("translate-captions").checked));
    form.append("translate_references", String(el("translate-references").checked));
    form.append("force_translate", String(el("force-translate").checked));
    const pagesVal = el("pages-input").value.trim();
    if (pagesVal) form.append("pages", pagesVal);
    form.append("auto_start", "true");
  };

  startBtn.onclick = async () => {
    if (!state.selectedFiles.length) return;
    startBtn.disabled = true;
    const form = new FormData();
    let endpoint = "/api/jobs";
    if (state.selectedFiles.length === 1) {
      form.append("file", state.selectedFiles[0]);
    } else {
      endpoint = "/api/jobs/batch";
      for (const f of state.selectedFiles) {
        form.append("files", f);
      }
    }
    appendCommonOptions(form);

    const res = await fetch(endpoint, { method: "POST", body: form });
    startBtn.disabled = false;
    if (!res.ok) {
      alert("Upload failed.");
      return;
    }
    const payload = await res.json();
    const firstDetail = payload.detail || (payload.jobs && payload.jobs[0] && payload.jobs[0].detail);
    if (firstDetail) {
      await selectJob(firstDetail.job.job_id);
    }
  };

  el("arxiv-btn").onclick = async () => {
    const arxivId = el("arxiv-input").value.trim();
    if (!arxivId) return;
    el("arxiv-btn").disabled = true;
    const form = new FormData();
    form.append("arxiv_id", arxivId);
    appendCommonOptions(form);
    const res = await fetch("/api/jobs/arxiv", { method: "POST", body: form });
    el("arxiv-btn").disabled = false;
    if (!res.ok) {
      alert("arXiv fetch failed.");
      return;
    }
    const payload = await res.json();
    if (payload.detail) {
      await selectJob(payload.detail.job.job_id);
    }
  };

  el("resume-btn").onclick = async () => {
    if (!state.activeJobId) return;
    await fetch(`/api/jobs/${state.activeJobId}/resume`, { method: "POST" });
    subscribeEvents(state.activeJobId);
  };

  el("view-bilingual").onclick = () => {
    state.previewVariant = "bilingual";
    if (state.activeJobId) selectJob(state.activeJobId);
  };
  el("view-mono").onclick = () => {
    state.previewVariant = "mono";
    if (state.activeJobId) selectJob(state.activeJobId);
  };
}

checkHealth();
refreshJobs();
setupUpload();
