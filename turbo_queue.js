/* Sadeq Studio v0.30.0 — Parallel Production Room · Turbo Queue Controller */
(() => {
  'use strict';

  const MAX_BATCH_ROWS = 6;
  const FAST_POLL_MS = 1500;
  const IDLE_POLL_MS = 12000;
  const MAX_IDLE_POLLS = 2;

  const TEMPLATES = [
    {
      id: 'infinite_spatial_3d',
      label: 'infinite_spatial_3d — الكانفاس المكاني اللانهائي 3D',
      shortLabel: 'الكانفاس المكاني 3D',
    },
    {
      id: 'editorial_bento_pip',
      label: 'editorial_bento_pip — البينتو التحريري وكسر الملل',
      shortLabel: 'البينتو التحريري',
    },
    {
      id: 'royal_travertine_sanctuary',
      label: 'royal_travertine_sanctuary — ملاذ الترافرتين والزجاج السائل',
      shortLabel: 'ملاذ الترافرتين',
    },
  ];

  const DURATIONS = [8, 12, 15, 20, 30];

  const ACCENT_SWATCHES = [
    { hex: '#FF7A45', name: 'كورال الاستوديو' },
    { hex: '#22F28A', name: 'زمردي نيون' },
    { hex: '#D4AF37', name: 'ذهبي ملكي' },
    { hex: '#BDA7FF', name: 'بنفسجي ناعم' },
    { hex: '#38BDF8', name: 'سماوي تقني' },
    { hex: '#FB7185', name: 'وردي حاد' },
  ];

  const RERUN_SCOPES = [
    { value: 'scene_only', rerunFromStage: '3_scene_compile', forceClean: false, label: 'المشهد فقط — احتفظ بالصوت من الكاش' },
    { value: 'from_audio', rerunFromStage: '2_parallel_audio', forceClean: false, label: 'من مرحلة الصوت' },
    { value: 'full_clean', rerunFromStage: '1_script_asr', forceClean: true, label: 'إعادة نظيفة بدون كاش' },
  ];

  const DEFAULT_CTA = 'اكتب AI بالتعليقات';
  const DEFAULT_ACCENT = '#FF7A45';

  const $ = (id) => document.getElementById(id);

  const el = {
    gpuMeterPill: $('gpuMeterPill'),
    gpuMeterValue: $('gpuMeterValue'),
    gpuMeterStatus: $('gpuMeterStatus'),
    gpuMeterBarFill: $('gpuMeterBarFill'),
    lightMeterPill: $('lightMeterPill'),
    lightMeterValue: $('lightMeterValue'),
    lightSlots: $('lightSlots'),
    pollBadge: $('tqPollBadge'),
    pollText: $('tqPollText'),
    refreshBtn: $('tqRefreshBtn'),
    statusFilters: $('tqStatusFilters'),
    cntAll: $('cntAll'),
    cntActive: $('cntActive'),
    cntDraftReady: $('cntDraftReady'),
    cntCompleted: $('cntCompleted'),
    cntIssues: $('cntIssues'),
    errorBanner: $('tqErrorBanner'),
    batchLauncherSection: $('batchLauncherSection'),
    batchToggleBtn: $('batchToggleBtn'),
    batchBody: $('batchBody'),
    batchRowCountBadge: $('batchRowCountBadge'),
    batchRowsContainer: $('batchRowsContainer'),
    addBatchRowBtn: $('addBatchRowBtn'),
    stopAtDraftCheck: $('stopAtDraftCheck'),
    launchBatchBtn: $('launchBatchBtn'),
    launchBatchBtnText: $('launchBatchBtnText'),
    jobList: $('turboJobList'),
    emptyQueue: $('tqEmptyQueue'),
    emptyFilter: $('tqEmptyFilter'),
    demoBatchBtn: $('demoBatchBtn'),
    resetFilterBtn: $('resetFilterBtn'),
    preflightModal: $('preflightModal'),
    preflightModalTitle: $('preflightModalTitle'),
    preflightModalImg: $('preflightModalImg'),
    preflightModalOpenLink: $('preflightModalOpenLink'),
    preflightModalClose: $('preflightModalClose'),
    toast: $('tqToast'),
  };

  let rowSeq = 1;
  const state = {
    filter: 'all',
    jobs: [],
    counts: {
      total: 0,
      queued: 0,
      running: 0,
      draft_ready: 0,
      completed: 0,
      cancelled: 0,
      failed: 0,
    },
    hardware: {
      gpu_in_use: 0,
      gpu_capacity: 1,
      light_in_use: 0,
      light_capacity: 3,
    },
    batchRows: [],
    batchCollapsed: false,
    launching: false,
    openSteerJobs: new Set(),
    mediaPreference: new Map(), // jobId -> 'master' | 'draft'
    busyJobActions: new Set(),
    pollTimer: null,
    idleTicks: 0,
    fetching: false,
    toastTimer: null,
  };

  function createRowModel(overrides = {}) {
    return {
      rowId: `row_${rowSeq++}`,
      topic_ar: overrides.topic_ar ?? '',
      template_id: overrides.template_id ?? TEMPLATES[0].id,
      mode: overrides.mode ?? 'turbo',
      custom_html_path: overrides.custom_html_path ?? '',
      duration_sec: overrides.duration_sec ?? 15,
      cta_ar: overrides.cta_ar ?? DEFAULT_CTA,
    };
  }

  function escapeHtml(str) {
    return String(str ?? '')
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#39;');
  }

  function showToast(msg, kind = 'info') {
    if (!el.toast) return;
    el.toast.textContent = msg;
    el.toast.dataset.kind = kind;
    el.toast.hidden = false;
    clearTimeout(state.toastTimer);
    state.toastTimer = setTimeout(() => {
      el.toast.hidden = true;
    }, 3600);
  }

  function setErrorBanner(msg) {
    if (!el.errorBanner) return;
    if (msg) {
      el.errorBanner.textContent = msg;
      el.errorBanner.hidden = false;
    } else {
      el.errorBanner.textContent = '';
      el.errorBanner.hidden = true;
    }
  }

  function normalizeStatus(raw) {
    const s = String(raw || 'queued').toLowerCase().trim();
    if (s === 'queued' || s === 'pending' || s === 'waiting') return 'queued';
    if (s === 'running' || s === 'active' || s === 'in_progress' || s === 'rendering' || s === 'promoting') return 'running';
    if (s === 'draft_ready' || s === 'draft' || s === 'awaiting_steer' || s === 'needs_steer') return 'draft_ready';
    if (s === 'completed' || s === 'done' || s === 'master_ready' || s === 'succeeded' || s === 'success') return 'completed';
    if (s === 'cancelled' || s === 'canceled' || s === 'stopped' || s === 'aborted') return 'cancelled';
    if (s === 'failed' || s === 'error') return 'failed';
    return 'queued';
  }

  function statusLabelAr(status) {
    switch (status) {
      case 'queued': return 'بالطابور';
      case 'running': return 'جاري التنفيذ';
      case 'draft_ready': return 'مسودة جاهزة للتوجيه';
      case 'completed': return 'مكتمل 60fps';
      case 'cancelled': return 'ملغي';
      case 'failed': return 'فشل';
      default: return 'بالطابور';
    }
  }

  function normalizeStageState(raw) {
    const s = String(raw || 'pending').toLowerCase().trim();
    if (s === 'done' || s === 'completed' || s === 'ok' || s === 'success' || s === 'cached') return 'done';
    if (s === 'running' || s === 'active' || s === 'in_progress') return 'running';
    if (s === 'failed' || s === 'error') return 'failed';
    if (s === 'cancelled' || s === 'canceled' || s === 'skipped') return 'cancelled';
    return 'pending';
  }

  function extractStageDurationMs(stageObj) {
    if (!stageObj || typeof stageObj !== 'object') return null;
    if (Number.isFinite(Number(stageObj.duration_ms))) return Math.max(0, Number(stageObj.duration_ms));
    if (Number.isFinite(Number(stageObj.elapsed_ms))) return Math.max(0, Number(stageObj.elapsed_ms));
    if (Number.isFinite(Number(stageObj.duration_sec))) return Math.max(0, Math.round(Number(stageObj.duration_sec) * 1000));
    if (stageObj.cached === true && normalizeStageState(stageObj.status) === 'done') return 0;
    return null;
  }

  function formatDuration(ms) {
    if (ms === null || ms === undefined || !Number.isFinite(ms)) return '—';
    const val = Math.max(0, Math.round(ms));
    if (val < 1000) return `${val}ms`;
    if (val < 60000) return `${(val / 1000).toFixed(val < 10000 ? 1 : 0)}s`;
    const mins = Math.floor(val / 60000);
    const secs = Math.round((val % 60000) / 1000);
    return `${mins}m ${secs}s`;
  }

  function normalizeStagesMap(rawStages) {
    const map = {};
    if (Array.isArray(rawStages)) {
      rawStages.forEach((item) => {
        if (!item || typeof item !== 'object') return;
        const key = item.id || item.key || item.stage || item.name;
        if (key) map[key] = item;
      });
    } else if (rawStages && typeof rawStages === 'object') {
      Object.entries(rawStages).forEach(([k, v]) => {
        map[k] = (v && typeof v === 'object') ? v : { status: String(v) };
      });
    }
    return map;
  }

  function normalizeJob(raw) {
    const brief = (raw && typeof raw.brief === 'object' && raw.brief) ? raw.brief : {};
    const palette = (brief.palette && typeof brief.palette === 'object') ? brief.palette : {};
    const outputs = (raw && typeof raw.outputs === 'object' && raw.outputs) ? raw.outputs : {};
    const artifacts = (raw && typeof raw.artifacts === 'object' && raw.artifacts) ? raw.artifacts : {};
    const status = normalizeStatus(raw.status);
    const jobId = String(raw.job_id || raw.id || '');
    const mode = String(raw.mode || brief.mode || 'turbo').toLowerCase() === 'hero' ? 'hero' : 'turbo';
    const templateId = String(raw.template_id || brief.template_id || raw.template || TEMPLATES[0].id);
    const qaObj = raw.export_qa || raw.qa || artifacts.qa_report || outputs.export_qa || outputs.qa || null;
    const qaPassed = typeof raw.qa_passed === 'boolean'
      ? raw.qa_passed
      : (typeof outputs.qa_passed === 'boolean'
        ? outputs.qa_passed
        : (qaObj && typeof qaObj.passed === 'boolean' ? qaObj.passed : null));

    return {
      job_id: jobId,
      batch_id: String(raw.batch_id || ''),
      topic_ar: String(raw.topic_ar || brief.topic_ar || brief.headline_ar || raw.title || brief.title || raw.topic || jobId || 'فيديو بدون عنوان'),
      cta_ar: String(raw.cta_ar || brief.cta_ar || raw.cta || DEFAULT_CTA),
      accent: String(raw.accent || raw.accent_color || palette.accent || brief.accent || DEFAULT_ACCENT),
      template_id: templateId,
      mode,
      duration_sec: Number(raw.duration_sec || brief.duration_sec || raw.duration || 15),
      custom_html_path: String(raw.custom_html_path || brief.custom_html_path || ''),
      stop_at_draft: raw.pause_at_draft !== undefined
        ? Boolean(raw.pause_at_draft)
        : (raw.stop_at_draft !== undefined ? Boolean(raw.stop_at_draft) : true),
      project_id: String(raw.project_id || outputs.project_id || ''),
      work_id: String(raw.work_id || outputs.work_id || ''),
      scene_rel_path: String(
        raw.scene_rel_path ||
        artifacts.scene_rel_path ||
        raw.scene_html_rel_path ||
        raw.scene_html_path ||
        raw.html_path ||
        outputs.scene_rel_path ||
        outputs.scene_html_rel_path ||
        ''
      ),
      status,
      current_stage: String(raw.current_stage || ''),
      message: String(raw.message || ''),
      progress: Number(raw.progress || 0),
      stages: normalizeStagesMap(raw.stages),
      draft_mp4_url: String(raw.draft_mp4_url || artifacts.draft_mp4_url || outputs.draft_mp4_url || ''),
      master_mp4_url: String(raw.master_mp4_url || artifacts.master_mp4_url || outputs.master_mp4_url || ''),
      preflight_url: String(raw.preflight_url || artifacts.preflight_url || outputs.preflight_url || ''),
      qa: qaObj,
      qa_passed: qaPassed,
      error: String(raw.error || raw.error_message || ''),
      updated_at: String(raw.updated_at || raw.finished_at || raw.created_at || ''),
      created_at: String(raw.created_at || ''),
    };
  }

  function normalizeQueueResponse(data) {
    const rawJobs = Array.isArray(data?.jobs)
      ? data.jobs
      : (Array.isArray(data?.items) ? data.items : (Array.isArray(data?.queue) ? data.queue : []));
    const jobs = rawJobs.map(normalizeJob);

    const hwSrc = data?.hardware || data?.telemetry || data?.resources || data?.workers || data || {};
    const gpuCap = Math.max(1, Number(hwSrc.gpu_capacity ?? data?.gpu_capacity ?? 1) || 1);
    const gpuInUse = Math.max(0, Number(hwSrc.gpu_in_use ?? data?.gpu_in_use ?? 0) || 0);
    const lightCap = Math.max(1, Number(hwSrc.light_capacity ?? data?.light_capacity ?? 3) || 3);
    const lightInUse = Math.max(0, Number(hwSrc.light_in_use ?? data?.light_in_use ?? 0) || 0);

    const computed = {
      total: jobs.length,
      queued: 0,
      running: 0,
      draft_ready: 0,
      completed: 0,
      cancelled: 0,
      failed: 0,
    };
    jobs.forEach((j) => {
      if (computed[j.status] !== undefined) computed[j.status] += 1;
    });

    const srvCounts = (data && typeof data.counts === 'object' && data.counts) ? data.counts : {};
    const counts = {
      total: Number.isFinite(Number(srvCounts.total)) ? Number(srvCounts.total) : computed.total,
      queued: Number.isFinite(Number(srvCounts.queued)) ? Number(srvCounts.queued) : computed.queued,
      running: Number.isFinite(Number(srvCounts.running)) ? Number(srvCounts.running) : computed.running,
      draft_ready: Number.isFinite(Number(srvCounts.draft_ready)) ? Number(srvCounts.draft_ready) : computed.draft_ready,
      completed: Number.isFinite(Number(srvCounts.completed)) ? Number(srvCounts.completed) : computed.completed,
      cancelled: Number.isFinite(Number(srvCounts.cancelled)) ? Number(srvCounts.cancelled) : computed.cancelled,
      failed: Number.isFinite(Number(srvCounts.failed)) ? Number(srvCounts.failed) : computed.failed,
    };

    return {
      jobs,
      counts,
      hardware: {
        gpu_in_use: gpuInUse,
        gpu_capacity: gpuCap,
        light_in_use: lightInUse,
        light_capacity: lightCap,
      },
    };
  }

  function templateShortLabel(templateId) {
    const found = TEMPLATES.find((t) => t.id === templateId);
    return found ? found.shortLabel : templateId;
  }

  function withVersion(url, ver) {
    if (!url) return '';
    if (!ver) return url;
    const sep = url.includes('?') ? '&' : '?';
    return `${url}${sep}v=${encodeURIComponent(ver)}`;
  }

  function buildSceneInspectorUrl(job) {
    const qs = new URLSearchParams();
    if (job.project_id) qs.set('project', job.project_id);
    if (job.work_id) qs.set('work', job.work_id);
    if (job.scene_rel_path) qs.set('path', job.scene_rel_path);
    const str = qs.toString();
    return str ? `/scene-inspector?${str}` : '/scene-inspector';
  }

  function matchesFilter(job, filter) {
    if (filter === 'all') return true;
    if (filter === 'active') return job.status === 'queued' || job.status === 'running';
    if (filter === 'draft_ready') return job.status === 'draft_ready';
    if (filter === 'completed') return job.status === 'completed';
    if (filter === 'issues') return job.status === 'cancelled' || job.status === 'failed';
    return true;
  }

  /* ──────────────────────────────────────────────────────────────
   * Telemetry & Filter Bar Rendering
   * ────────────────────────────────────────────────────────────── */
  function renderTelemetry() {
    const { gpu_in_use, gpu_capacity, light_in_use, light_capacity } = state.hardware;
    const gpuBusy = gpu_in_use > 0;
    const gpuPct = Math.min(100, Math.round((gpu_in_use / Math.max(1, gpu_capacity)) * 100));

    el.gpuMeterPill.dataset.state = gpuBusy ? 'busy' : 'cool';
    el.gpuMeterValue.textContent = `GPU Metal: ${gpu_in_use}/${gpu_capacity}`;
    el.gpuMeterStatus.textContent = gpuBusy ? 'قيد الرندر — محمي من الاختناق' : 'بارد وجاهز';
    el.gpuMeterBarFill.style.width = `${gpuBusy ? Math.max(gpuPct, 100) : 0}%`;

    el.lightMeterPill.dataset.active = light_in_use > 0 ? 'true' : 'false';
    el.lightMeterValue.textContent = `مسارات الصوت والنص: ${light_in_use}/${light_capacity}`;

    const slotCount = Math.min(12, Math.max(1, light_capacity));
    let slotsHtml = '';
    for (let i = 0; i < slotCount; i += 1) {
      slotsHtml += `<span class="hw-slot${i < light_in_use ? ' active' : ''}"></span>`;
    }
    el.lightSlots.innerHTML = slotsHtml;

    const activeCount = (state.counts.queued || 0) + (state.counts.running || 0);
    const issueCount = (state.counts.cancelled || 0) + (state.counts.failed || 0);

    el.cntAll.textContent = String(state.counts.total || 0);
    el.cntActive.textContent = String(activeCount);
    el.cntDraftReady.textContent = String(state.counts.draft_ready || 0);
    el.cntCompleted.textContent = String(state.counts.completed || 0);
    el.cntIssues.textContent = String(issueCount);

    el.statusFilters.querySelectorAll('.filter-pill').forEach((btn) => {
      const isSelected = btn.dataset.filter === state.filter;
      btn.classList.toggle('active', isSelected);
      btn.setAttribute('aria-selected', isSelected ? 'true' : 'false');
    });
  }

  function updatePollBadge(mode, label) {
    if (!el.pollBadge || !el.pollText) return;
    el.pollBadge.dataset.mode = mode;
    el.pollText.textContent = label;
  }

  /* ──────────────────────────────────────────────────────────────
   * Parallel Batch Launcher Rendering & Events
   * ────────────────────────────────────────────────────────────── */
  function renderBatchRows() {
    const rows = state.batchRows;
    el.batchRowCountBadge.textContent = `${rows.length} / ${MAX_BATCH_ROWS}`;
    el.addBatchRowBtn.disabled = rows.length >= MAX_BATCH_ROWS;

    el.batchRowsContainer.innerHTML = rows.map((row, idx) => {
      const templateOpts = TEMPLATES.map((t) => (
        `<option value="${escapeHtml(t.id)}"${row.template_id === t.id ? ' selected' : ''}>${escapeHtml(t.label)}</option>`
      )).join('');

      const durationOpts = DURATIONS.map((d) => (
        `<option value="${d}"${Number(row.duration_sec) === d ? ' selected' : ''}>${d} ثانية</option>`
      )).join('');

      const isHero = row.mode === 'hero';
      return `
        <div class="batch-row" data-row-id="${escapeHtml(row.rowId)}">
          <div class="batch-row-num" title="فيديو رقم ${idx + 1}">#${idx + 1}</div>

          <label class="field-group">
            <span class="field-label">فكرة أو عنوان الفيديو</span>
            <input
              type="text"
              class="tq-input"
              data-field="topic_ar"
              value="${escapeHtml(row.topic_ar)}"
              placeholder="مثال: 3 أخطاء تدمّر سرعة مونتاجك وكيف تصلّحها…"
              autocomplete="off"
            >
          </label>

          <label class="field-group">
            <span class="field-label">الستايل القالب</span>
            <select class="tq-select" data-field="template_id">
              ${templateOpts}
            </select>
          </label>

          <label class="field-group">
            <span class="field-label">الوضع</span>
            <select class="tq-select" data-field="mode">
              <option value="turbo"${!isHero ? ' selected' : ''}>⚡ Turbo سريع (JSON)</option>
              <option value="hero"${isHero ? ' selected' : ''}>🎬 Hero مخصص</option>
            </select>
          </label>

          <label class="field-group">
            <span class="field-label">المدة</span>
            <select class="tq-select" data-field="duration_sec">
              ${durationOpts}
            </select>
          </label>

          <label class="field-group">
            <span class="field-label">CTA</span>
            <input
              type="text"
              class="tq-input"
              data-field="cta_ar"
              value="${escapeHtml(row.cta_ar)}"
              placeholder="${DEFAULT_CTA}"
              autocomplete="off"
            >
          </label>

          <button
            type="button"
            class="row-remove-btn"
            data-action="remove-row"
            title="${rows.length <= 1 ? 'يجب وجود صف واحد على الأقل' : 'حذف هذا الفيديو من الدفعة'}"
            ${rows.length <= 1 ? 'disabled' : ''}
            aria-label="حذف الصف"
          >×</button>

          <label class="batch-row-custom-html"${isHero ? '' : ' hidden'}>
            <span class="field-label">مسار ملف HTML المخصص للـ Hero (اختياري)</span>
            <input
              type="text"
              class="tq-input"
              dir="ltr"
              data-field="custom_html_path"
              value="${escapeHtml(row.custom_html_path)}"
              placeholder="projects/my-project/works/work-1/scene.html"
              autocomplete="off"
            >
          </label>
        </div>
      `;
    }).join('');
  }

  function bindBatchRowEvents() {
    el.batchRowsContainer.addEventListener('input', (e) => {
      const target = e.target;
      const rowEl = target.closest('.batch-row');
      if (!rowEl) return;
      const row = state.batchRows.find((r) => r.rowId === rowEl.dataset.rowId);
      if (!row) return;
      const field = target.dataset.field;
      if (!field) return;
      row[field] = target.value;
      if (field === 'topic_ar' && target.value.trim()) {
        rowEl.classList.remove('has-error');
      }
    });

    el.batchRowsContainer.addEventListener('change', (e) => {
      const target = e.target;
      const rowEl = target.closest('.batch-row');
      if (!rowEl) return;
      const row = state.batchRows.find((r) => r.rowId === rowEl.dataset.rowId);
      if (!row) return;
      const field = target.dataset.field;
      if (!field) return;
      if (field === 'duration_sec') {
        row.duration_sec = Number(target.value) || 15;
      } else {
        row[field] = target.value;
      }
      if (field === 'mode') {
        const customWrap = rowEl.querySelector('.batch-row-custom-html');
        if (customWrap) customWrap.hidden = row.mode !== 'hero';
      }
    });

    el.batchRowsContainer.addEventListener('click', (e) => {
      const btn = e.target.closest('[data-action="remove-row"]');
      if (!btn || state.batchRows.length <= 1) return;
      const rowEl = btn.closest('.batch-row');
      if (!rowEl) return;
      state.batchRows = state.batchRows.filter((r) => r.rowId !== rowEl.dataset.rowId);
      renderBatchRows();
    });
  }

  async function submitBatch(jobsPayload, isDemo = false) {
    if (state.launching) return;
    state.launching = true;
    el.launchBatchBtn.disabled = true;
    if (el.demoBatchBtn) el.demoBatchBtn.disabled = true;
    el.launchBatchBtnText.textContent = 'جاري إطلاق الدفعة بالتوازي…';
    setErrorBanner('');

    const stopAtDraft = Boolean(el.stopAtDraftCheck.checked);
    const payload = {
      stop_at_draft: stopAtDraft,
      pause_at_draft: stopAtDraft,
      auto_master: !stopAtDraft,
      jobs: jobsPayload.map((item) => {
        const pauseDraft = item.stop_at_draft !== undefined ? Boolean(item.stop_at_draft) : stopAtDraft;
        const obj = {
          topic_ar: item.topic_ar.trim(),
          template_id: item.template_id || TEMPLATES[0].id,
          mode: item.mode === 'hero' ? 'hero' : 'turbo',
          duration_sec: Number(item.duration_sec) || 15,
          cta_ar: (item.cta_ar || DEFAULT_CTA).trim(),
          stop_at_draft: pauseDraft,
          pause_at_draft: pauseDraft,
          auto_master: !pauseDraft,
        };
        if (obj.mode === 'hero' && item.custom_html_path && item.custom_html_path.trim()) {
          obj.custom_html_path = item.custom_html_path.trim();
        }
        return obj;
      }),
    };

    try {
      const res = await fetch('/api/turbo/batch', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        throw new Error(data.error || data.message || `HTTP ${res.status}`);
      }

      const count = payload.jobs.length;
      showToast(
        isDemo
          ? '🚀 تم إطلاق دفعة تجريبية من فيديوهين بالتوازي!'
          : `🚀 تم إطلاق ${count} ${count === 1 ? 'فيديو' : 'فيديوهات'} بالطابور المتوازي`,
        'success'
      );

      if (!isDemo) {
        state.batchRows = [createRowModel()];
        renderBatchRows();
      }
      state.filter = 'all';
      restartPolling(true);
    } catch (err) {
      const msg = `تعذّر إطلاق الدفعة: ${err.message || err}`;
      setErrorBanner(msg);
      showToast(msg, 'error');
    } finally {
      state.launching = false;
      el.launchBatchBtn.disabled = false;
      if (el.demoBatchBtn) el.demoBatchBtn.disabled = false;
      el.launchBatchBtnText.textContent = '🚀 أطلق الدفعة بالتوازي الآن';
    }
  }

  function handleLaunchClick() {
    let firstMissing = null;
    state.batchRows.forEach((row) => {
      const rowEl = el.batchRowsContainer.querySelector(`[data-row-id="${CSS.escape(row.rowId)}"]`);
      const missing = !row.topic_ar.trim();
      if (rowEl) rowEl.classList.toggle('has-error', missing);
      if (missing && !firstMissing) firstMissing = rowEl;
    });

    if (firstMissing) {
      const inp = firstMissing.querySelector('[data-field="topic_ar"]');
      if (inp) inp.focus();
      showToast('اكتب فكرة أو عنوان لكل فيديو بالدفعة قبل الإطلاق', 'error');
      return;
    }

    submitBatch(state.batchRows, false);
  }

  function handleDemoBatchClick() {
    const demoJobs = [
      createRowModel({
        topic_ar: 'ليش 90% من الفيديوهات تفشل بأول 3 ثواني؟',
        template_id: 'infinite_spatial_3d',
        mode: 'turbo',
        duration_sec: 12,
        cta_ar: DEFAULT_CTA,
      }),
      createRowModel({
        topic_ar: 'خريطة بناء محتوى عراقي احترافي بـ 60fps بدون تعقيد',
        template_id: 'editorial_bento_pip',
        mode: 'turbo',
        duration_sec: 12,
        cta_ar: DEFAULT_CTA,
      }),
    ];
    state.batchRows = demoJobs;
    renderBatchRows();
    el.stopAtDraftCheck.checked = true;
    submitBatch(demoJobs, true);
  }

  /* ──────────────────────────────────────────────────────────────
   * 4-Stage Stepper Builder
   * ────────────────────────────────────────────────────────────── */
  function buildFourStages(job) {
    const s = job.stages || {};
    const s1 = s['1_script_asr'] || {};
    const s2 = s['2_parallel_audio'] || {};
    const s3 = s['3_scene_compile'] || {};
    const s4a = s['4a_draft_preview'] || {};
    const s4b = s['4b_master_60fps'] || {};

    const state4a = normalizeStageState(s4a.status);
    const state4b = normalizeStageState(s4b.status);

    let stage4State = state4a;
    let stage4Label = 'مسودة 4s / ماستر 60fps';
    let stage4Obj = s4a;
    let stage4SubBadge = '';

    if (state4b !== 'pending') {
      stage4State = state4b;
      stage4Label = 'ماستر 60fps';
      stage4Obj = s4b;
      if (state4a === 'done') {
        const dMs = extractStageDurationMs(s4a);
        stage4SubBadge = `مسودة ${dMs !== null ? formatDuration(dMs) : ''} ✓`.trim();
      }
    } else if (state4a !== 'pending') {
      stage4Label = state4a === 'done' ? 'مسودة 4s جاهزة' : 'مسودة 4s';
      stage4Obj = s4a;
      if (job.status === 'draft_ready') {
        stage4SubBadge = 'بانتظار 60fps';
      }
    }

    const list = [
      { key: '1_script_asr', num: 1, label: 'نص ولهجة عراقية', obj: s1, state: normalizeStageState(s1.status), subBadge: '' },
      { key: '2_parallel_audio', num: 2, label: 'صوت وفولي متوازي', obj: s2, state: normalizeStageState(s2.status), subBadge: '' },
      { key: '3_scene_compile', num: 3, label: 'تركيب المشهد', obj: s3, state: normalizeStageState(s3.status), subBadge: '' },
      { key: '4_render', num: 4, label: stage4Label, obj: stage4Obj, state: stage4State, subBadge: stage4SubBadge },
    ];

    // Highlight actively executing stage cleanly (including during steer re-runs where old stage dict may exist)
    if (job.status === 'running' && job.current_stage) {
      const targetKey = job.current_stage.startsWith('4') ? '4_render' : job.current_stage;
      const found = list.find((item) => item.key === targetKey);
      const isActivelyRunningMsg = job.message === `Running ${job.current_stage}`;
      if (found && (found.state === 'pending' || isActivelyRunningMsg)) {
        found.state = 'running';
        if (job.current_stage === '4b_master_60fps') {
          found.label = 'ماستر 60fps';
        } else if (job.current_stage === '4a_draft_preview') {
          found.label = 'مسودة 4s';
        }
      }
    }

    return list;
  }

  function renderStepperHtml(job) {
    const steps = buildFourStages(job);
    return steps.map((step) => {
      const cached = Boolean(step.obj && step.obj.cached === true);
      const durationMs = extractStageDurationMs(step.obj);
      const iconText = step.state === 'done'
        ? '✓'
        : (step.state === 'failed'
          ? '✕'
          : (step.state === 'cancelled' ? '—' : String(step.num)));

      const timeDisplay = durationMs !== null ? formatDuration(durationMs) : (step.state === 'running' ? '…' : '—');
      const titleAttr = step.obj && (step.obj.detail || step.obj.message)
        ? ` title="${escapeHtml(step.obj.detail || step.obj.message)}"`
        : '';

      return `
        <div class="stage-step" data-stage="${escapeHtml(step.key)}" data-state="${escapeHtml(step.state)}"${titleAttr}>
          <div class="stage-step-top">
            <span class="stage-icon" aria-hidden="true">${iconText}</span>
            <span class="stage-time" dir="ltr">${escapeHtml(timeDisplay)}</span>
          </div>
          <div class="stage-label">${escapeHtml(step.label)}</div>
          <div class="stage-badges">
            ${cached ? '<span class="cache-chip">⚡ كاش 0ms</span>' : ''}
            ${step.subBadge ? `<span class="substage-chip">${escapeHtml(step.subBadge)}</span>` : ''}
          </div>
        </div>
      `;
    }).join('');
  }

  /* ──────────────────────────────────────────────────────────────
   * QA & Media Preview Rendering (Reconciled In-Place!)
   * ────────────────────────────────────────────────────────────── */
  function renderQaBadgeHtml(job) {
    if (job.qa_passed === null && !job.qa) return '';
    const qa = job.qa || {};
    const warnings = Array.isArray(qa.warnings)
      ? qa.warnings.length
      : (Number(qa.warnings ?? qa.warning_count ?? 0) || 0);
    const failures = Array.isArray(qa.failures)
      ? qa.failures.length
      : (Number(qa.failures ?? qa.failure_count ?? 0) || 0);
    const score = Number.isFinite(Number(qa.score)) ? ` (${Math.round(Number(qa.score))}%)` : '';
    const titleAttr = qa.summary_ar ? ` title="${escapeHtml(qa.summary_ar)}"` : '';

    if (job.qa_passed === false || failures > 0) {
      return `<span class="qa-badge fail"${titleAttr}>✕ Export QA: فشل${failures ? ` (${failures})` : ''}</span>`;
    }
    if (warnings > 0) {
      return `<span class="qa-badge warn"${titleAttr}>⚠ Export QA: ناجح مع ${warnings} تحذير${score}</span>`;
    }
    return `<span class="qa-badge pass"${titleAttr}>✓ Export QA: ناجح${score}</span>`;
  }

  function updateCardMediaSection(cardEl, job) {
    const mediaSlot = cardEl.querySelector('[data-slot="media"]');
    if (!mediaSlot) return;

    const hasDraft = Boolean(job.draft_mp4_url);
    const hasMaster = Boolean(job.master_mp4_url);
    const hasPreflight = Boolean(job.preflight_url);
    const hasAnyMedia = hasDraft || hasMaster || hasPreflight;

    if (!hasAnyMedia) {
      mediaSlot.hidden = true;
      mediaSlot.innerHTML = '';
      delete mediaSlot.dataset.signature;
      return;
    }

    mediaSlot.hidden = false;
    let pref = state.mediaPreference.get(job.job_id);
    if (!pref) {
      pref = hasMaster ? 'master' : 'draft';
    }
    if (pref === 'master' && !hasMaster && hasDraft) pref = 'draft';
    if (pref === 'draft' && !hasDraft && hasMaster) pref = 'master';

    const activeRawUrl = pref === 'master' ? job.master_mp4_url : job.draft_mp4_url;
    const activeVideoUrl = activeRawUrl ? withVersion(activeRawUrl, job.updated_at) : '';
    const preflightUrl = hasPreflight ? withVersion(job.preflight_url, job.updated_at) : '';
    const qaHtml = renderQaBadgeHtml(job);

    const sig = JSON.stringify([activeVideoUrl, preflightUrl, hasDraft, hasMaster, pref, qaHtml]);
    if (mediaSlot.dataset.signature === sig) {
      return; // Preserve live <video> playback position & buffer cleanly!
    }
    mediaSlot.dataset.signature = sig;

    const switchHtml = (hasMaster && hasDraft)
      ? `
        <div class="media-switch-row">
          <button type="button" class="media-tab${pref === 'master' ? ' active' : ''}" data-action="switch-media" data-media-kind="master">ماستر 60fps</button>
          <button type="button" class="media-tab${pref === 'draft' ? ' active' : ''}" data-action="switch-media" data-media-kind="draft">مسودة 4s</button>
        </div>
      `
      : `
        <div class="media-switch-row">
          <span class="meta-chip">${hasMaster ? '🎬 معاينة الماستر 60fps' : (hasDraft ? '⚡ معاينة المسودة (<4s)' : '🖼 لوحة Preflight')}</span>
        </div>
      `;

    const linksHtml = `
      <div class="media-links-row">
        ${hasPreflight ? `
          <button type="button" class="preflight-thumb-btn" data-action="open-preflight" data-url="${escapeHtml(preflightUrl)}" data-title="${escapeHtml(job.topic_ar)}">
            <span>🖼 معاينة preflight_16.png</span>
          </button>
          <a class="tq-btn ghost small" href="${escapeHtml(preflightUrl)}" target="_blank" rel="noopener">فتح الصورة ↗</a>
        ` : ''}
        ${activeVideoUrl ? `
          <a class="tq-btn ghost small" href="${escapeHtml(activeVideoUrl)}" target="_blank" rel="noopener">تنزيل MP4 ↗</a>
        ` : ''}
      </div>
    `;

    mediaSlot.innerHTML = `
      <div class="job-media-box${activeVideoUrl ? '' : ' no-video'}">
        ${activeVideoUrl ? `
          <div class="job-video-wrap">
            <video controls muted playsinline preload="metadata" src="${escapeHtml(activeVideoUrl)}"></video>
          </div>
        ` : ''}
        <div class="job-media-info">
          ${switchHtml}
          ${qaHtml}
          ${linksHtml}
        </div>
      </div>
    `;
  }

  /* ──────────────────────────────────────────────────────────────
   * Steer Drawer Builder
   * ────────────────────────────────────────────────────────────── */
  function renderSteerDrawerHtml(job) {
    const templateOpts = TEMPLATES.map((t) => (
      `<option value="${escapeHtml(t.id)}"${job.template_id === t.id ? ' selected' : ''}>${escapeHtml(t.label)}</option>`
    )).join('');

    const scopeOpts = RERUN_SCOPES.map((sc, i) => (
      `<option value="${escapeHtml(sc.value)}"${i === 0 ? ' selected' : ''}>${escapeHtml(sc.label)}</option>`
    )).join('');

    const accentVal = /^#[0-9a-fA-F]{6}$/.test(job.accent) ? job.accent.toUpperCase() : DEFAULT_ACCENT;
    const swatchesHtml = ACCENT_SWATCHES.map((sw) => (
      `<button
        type="button"
        class="swatch-btn${sw.hex.toUpperCase() === accentVal ? ' active' : ''}"
        style="background:${sw.hex}"
        data-action="pick-swatch"
        data-hex="${sw.hex}"
        title="${escapeHtml(sw.name)} (${sw.hex})"
        aria-label="${escapeHtml(sw.name)}"
      ></button>`
    )).join('');

    return `
      <div class="steer-head">
        <strong>🎛 توجيه فوري — Steer (تعديل سريع مع احترام الكاش)</strong>
        <button type="button" class="tq-btn ghost small" data-action="toggle-steer">إغلاق</button>
      </div>

      <div class="steer-grid">
        <label class="field-group steer-full">
          <span class="field-label">فكرة أو عنوان الفيديو (topic_ar)</span>
          <input type="text" class="tq-input" data-steer="topic_ar" value="${escapeHtml(job.topic_ar)}">
        </label>

        <label class="field-group">
          <span class="field-label">الدعوة للعمل (cta_ar)</span>
          <input type="text" class="tq-input" data-steer="cta_ar" value="${escapeHtml(job.cta_ar)}">
        </label>

        <label class="field-group">
          <span class="field-label">الستايل القالب (template_id)</span>
          <select class="tq-select" data-steer="template_id">${templateOpts}</select>
        </label>

        <div class="field-group steer-full">
          <span class="field-label">لون التمييز (Accent)</span>
          <div class="accent-picker-row">
            ${swatchesHtml}
            <input type="color" class="accent-native-input" data-steer="accent_color" value="${escapeHtml(accentVal)}" aria-label="اختر لون التمييز">
            <input type="text" class="tq-input accent-hex-input" dir="ltr" data-steer="accent_hex" value="${escapeHtml(accentVal)}" maxlength="7" aria-label="كود اللون">
          </div>
        </div>

        <label class="field-group steer-full">
          <span class="field-label">نطاق إعادة التشغيل</span>
          <select class="tq-select" data-steer="rerun_scope">${scopeOpts}</select>
        </label>
      </div>

      <div class="steer-footer">
        <span class="steer-note">اختيار «المشهد فقط» يبقي الصوت من الكاش بـ 0ms ويعيد تركيب المسودة بثوانٍ.</span>
        <button type="button" class="tq-btn coral small" data-action="apply-steer">⚡ طبّق التوجيه (Steer)</button>
      </div>
    `;
  }

  /* ──────────────────────────────────────────────────────────────
   * Job Card Creation & In-Place Reconciliation
   * ────────────────────────────────────────────────────────────── */
  function createJobCardElement(job) {
    const card = document.createElement('article');
    card.className = 'job-card';
    card.dataset.jobId = job.job_id;
    card.innerHTML = `
      <div class="job-head">
        <div class="job-title-wrap">
          <h3 class="job-title" data-slot="title"></h3>
          <div class="job-meta-chips" data-slot="meta"></div>
        </div>
        <span class="job-status-badge" data-slot="status"></span>
      </div>

      <div class="stepper-bar" data-slot="stepper"></div>

      <div class="job-error-box" data-slot="error" hidden></div>

      <div data-slot="media" hidden></div>

      <div class="job-actions" data-slot="actions"></div>

      <div class="steer-drawer" data-slot="steer" hidden></div>
    `;
    patchJobCardElement(card, job);
    return card;
  }

  function patchJobCardElement(card, job) {
    card.dataset.status = job.status;

    const titleEl = card.querySelector('[data-slot="title"]');
    if (titleEl && titleEl.textContent !== job.topic_ar) {
      titleEl.textContent = job.topic_ar;
    }

    const metaEl = card.querySelector('[data-slot="meta"]');
    const idPair = [job.project_id, job.work_id].filter(Boolean).join(' · ') || job.job_id;
    const modeChip = job.mode === 'hero'
      ? '<span class="meta-chip mode-hero">🎬 Hero</span>'
      : '<span class="meta-chip mode-turbo">⚡ Turbo</span>';
    const tplChip = `<span class="meta-chip tpl-chip" title="${escapeHtml(job.template_id)}">${escapeHtml(templateShortLabel(job.template_id))}</span>`;
    const durChip = `<span class="meta-chip" dir="ltr">${escapeHtml(String(job.duration_sec))}s</span>`;
    const accentChip = `<span class="meta-chip" title="لون التمييز ${escapeHtml(job.accent)}"><span class="accent-dot" style="background:${escapeHtml(job.accent)}"></span><span dir="ltr">${escapeHtml(job.accent)}</span></span>`;
    const idChip = idPair ? `<span class="meta-chip id-chip" dir="ltr" title="Job: ${escapeHtml(job.job_id)}">${escapeHtml(idPair)}</span>` : '';
    const metaHtml = `${modeChip}${tplChip}${durChip}${accentChip}${idChip}`;
    if (metaEl && metaEl.dataset.sig !== metaHtml) {
      metaEl.innerHTML = metaHtml;
      metaEl.dataset.sig = metaHtml;
    }

    const statusEl = card.querySelector('[data-slot="status"]');
    if (statusEl) {
      statusEl.dataset.status = job.status;
      const pulse = job.status === 'running' ? '<span class="status-pulse" aria-hidden="true"></span>' : '';
      const statusHtml = `${pulse}<span>${escapeHtml(statusLabelAr(job.status))}</span>`;
      if (statusEl.dataset.sig !== statusHtml) {
        statusEl.innerHTML = statusHtml;
        statusEl.dataset.sig = statusHtml;
      }
    }

    const stepperEl = card.querySelector('[data-slot="stepper"]');
    const stepperHtml = renderStepperHtml(job);
    if (stepperEl && stepperEl.dataset.sig !== stepperHtml) {
      stepperEl.innerHTML = stepperHtml;
      stepperEl.dataset.sig = stepperHtml;
    }

    const errEl = card.querySelector('[data-slot="error"]');
    if (errEl) {
      if (job.error) {
        errEl.textContent = `سبب التوقف: ${job.error}`;
        errEl.hidden = false;
      } else {
        errEl.textContent = '';
        errEl.hidden = true;
      }
    }

    updateCardMediaSection(card, job);

    const actionsEl = card.querySelector('[data-slot="actions"]');
    const isBusy = state.busyJobActions.has(job.job_id);
    const isSteerOpen = state.openSteerJobs.has(job.job_id);
    const inspectorUrl = buildSceneInspectorUrl(job);
    const showPromote = job.status === 'draft_ready';
    const showCancel = job.status === 'queued' || job.status === 'running';

    const actionsHtml = `
      <button type="button" class="tq-btn ${isSteerOpen || showPromote ? 'coral-soft' : 'ghost'}" data-action="toggle-steer" aria-expanded="${isSteerOpen ? 'true' : 'false'}">
        <span>🎛 توجيه فوري — Steer</span>
      </button>
      ${showPromote ? `
        <button type="button" class="tq-btn emerald" data-action="promote-job"${isBusy ? ' disabled' : ''}>
          <span>🚀 اطبخ الماستر 60fps بالخلفية</span>
        </button>
      ` : ''}
      <a class="tq-btn ghost" href="${escapeHtml(inspectorUrl)}" title="افتح هذا المشهد بمحرر 3D التفاعلي بالماوس">
        <span>🎛 افتح بمحرر 3D بالماوس</span>
      </a>
      ${showCancel ? `
        <button type="button" class="tq-btn danger-soft" data-action="cancel-job"${isBusy ? ' disabled' : ''}>
          <span>✕ إيقاف</span>
        </button>
      ` : ''}
    `;
    if (actionsEl && actionsEl.dataset.sig !== actionsHtml) {
      actionsEl.innerHTML = actionsHtml;
      actionsEl.dataset.sig = actionsHtml;
    }

    const steerEl = card.querySelector('[data-slot="steer"]');
    if (steerEl) {
      if (isSteerOpen) {
        if (steerEl.hidden || !steerEl.dataset.hydrated) {
          steerEl.innerHTML = renderSteerDrawerHtml(job);
          steerEl.dataset.hydrated = '1';
        }
        steerEl.hidden = false;
      } else {
        steerEl.hidden = true;
      }
    }
  }

  function renderJobCards() {
    const allJobs = state.jobs;
    const filtered = allJobs.filter((j) => matchesFilter(j, state.filter));

    if (allJobs.length === 0) {
      el.jobList.innerHTML = '';
      el.emptyQueue.hidden = false;
      el.emptyFilter.hidden = true;
      return;
    }

    el.emptyQueue.hidden = true;
    if (filtered.length === 0) {
      el.jobList.innerHTML = '';
      el.emptyFilter.hidden = false;
      return;
    }
    el.emptyFilter.hidden = true;

    const existingMap = new Map();
    el.jobList.querySelectorAll('.job-card[data-job-id]').forEach((node) => {
      existingMap.set(node.dataset.jobId, node);
    });

    const visibleIds = new Set(filtered.map((j) => j.job_id));
    existingMap.forEach((node, id) => {
      if (!visibleIds.has(id)) node.remove();
    });

    filtered.forEach((job, idx) => {
      let card = existingMap.get(job.job_id);
      if (card) {
        patchJobCardElement(card, job);
      } else {
        card = createJobCardElement(job);
      }
      const currentAtIdx = el.jobList.children[idx];
      if (currentAtIdx !== card) {
        el.jobList.insertBefore(card, currentAtIdx || null);
      }
    });
  }

  /* ──────────────────────────────────────────────────────────────
   * Card Actions (Steer, Promote, Cancel, Lightbox)
   * ────────────────────────────────────────────────────────────── */
  async function postJobAction(endpoint, payload, jobId, successMsg) {
    if (state.busyJobActions.has(jobId)) return false;
    state.busyJobActions.add(jobId);
    renderJobCards();
    setErrorBanner('');

    try {
      const res = await fetch(endpoint, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        throw new Error(data.error || data.message || `HTTP ${res.status}`);
      }
      showToast(successMsg, 'success');
      restartPolling(true);
      return true;
    } catch (err) {
      const msg = `تعذّر تنفيذ الأمر: ${err.message || err}`;
      setErrorBanner(msg);
      showToast(msg, 'error');
      return false;
    } finally {
      state.busyJobActions.delete(jobId);
      renderJobCards();
    }
  }

  function openPreflightModal(url, title) {
    el.preflightModalTitle.textContent = title ? `لوحة فحص 16 فريم — ${title}` : 'لوحة فحص 16 فريم (Preflight)';
    el.preflightModalImg.src = url;
    el.preflightModalOpenLink.href = url;
    el.preflightModal.hidden = false;
  }

  function closePreflightModal() {
    el.preflightModal.hidden = true;
    el.preflightModalImg.src = '';
  }

  function bindJobCardEvents() {
    el.jobList.addEventListener('click', async (e) => {
      const actionEl = e.target.closest('[data-action]');
      if (!actionEl) return;

      const action = actionEl.dataset.action;
      const card = actionEl.closest('.job-card');
      const jobId = card?.dataset.jobId || '';
      const job = state.jobs.find((j) => j.job_id === jobId);

      if (action === 'open-preflight') {
        openPreflightModal(actionEl.dataset.url || '', actionEl.dataset.title || '');
        return;
      }

      if (!job || !card) return;

      if (action === 'toggle-steer') {
        const steerEl = card.querySelector('[data-slot="steer"]');
        if (state.openSteerJobs.has(jobId)) {
          state.openSteerJobs.delete(jobId);
          if (steerEl) {
            steerEl.hidden = true;
            delete steerEl.dataset.hydrated;
          }
        } else {
          state.openSteerJobs.add(jobId);
          if (steerEl) {
            steerEl.innerHTML = renderSteerDrawerHtml(job);
            steerEl.dataset.hydrated = '1';
            steerEl.hidden = false;
          }
        }
        patchJobCardElement(card, job);
        return;
      }

      if (action === 'pick-swatch') {
        const hex = (actionEl.dataset.hex || DEFAULT_ACCENT).toUpperCase();
        const drawer = card.querySelector('[data-slot="steer"]');
        if (!drawer) return;
        drawer.querySelectorAll('.swatch-btn').forEach((b) => {
          b.classList.toggle('active', (b.dataset.hex || '').toUpperCase() === hex);
        });
        const colorInp = drawer.querySelector('[data-steer="accent_color"]');
        const hexInp = drawer.querySelector('[data-steer="accent_hex"]');
        if (colorInp) colorInp.value = hex;
        if (hexInp) hexInp.value = hex;
        return;
      }

      if (action === 'switch-media') {
        const kind = actionEl.dataset.mediaKind === 'draft' ? 'draft' : 'master';
        state.mediaPreference.set(jobId, kind);
        updateCardMediaSection(card, job);
        return;
      }

      if (action === 'apply-steer') {
        const drawer = card.querySelector('[data-slot="steer"]');
        if (!drawer) return;
        const topicAr = (drawer.querySelector('[data-steer="topic_ar"]')?.value || '').trim() || job.topic_ar;
        const ctaAr = (drawer.querySelector('[data-steer="cta_ar"]')?.value || '').trim() || DEFAULT_CTA;
        const templateId = drawer.querySelector('[data-steer="template_id"]')?.value || job.template_id;
        const rawHex = (drawer.querySelector('[data-steer="accent_hex"]')?.value || '').trim();
        const accent = /^#[0-9a-fA-F]{6}$/.test(rawHex)
          ? rawHex.toUpperCase()
          : (drawer.querySelector('[data-steer="accent_color"]')?.value || DEFAULT_ACCENT).toUpperCase();
        const rerunScope = drawer.querySelector('[data-steer="rerun_scope"]')?.value || 'scene_only';
        const scopeMeta = RERUN_SCOPES.find((sc) => sc.value === rerunScope) || RERUN_SCOPES[0];
        const briefPatch = {
          topic_ar: topicAr,
          cta_ar: ctaAr,
          template_id: templateId,
          palette: { accent },
        };

        const ok = await postJobAction(
          '/api/turbo/steer',
          {
            job_id: jobId,
            topic_ar: topicAr,
            cta_ar: ctaAr,
            accent,
            template_id: templateId,
            palette: { accent },
            patch: briefPatch,
            overrides: briefPatch,
            rerun_scope: rerunScope,
            rerun_from_stage: scopeMeta.rerunFromStage,
            force_clean: scopeMeta.forceClean,
          },
          jobId,
          '⚡ تم تطبيق التوجيه وإعادة التشغيل مع احترام الكاش'
        );
        if (ok) {
          state.openSteerJobs.delete(jobId);
          delete drawer.dataset.hydrated;
          renderJobCards();
        }
        return;
      }

      if (action === 'promote-job') {
        await postJobAction(
          '/api/turbo/promote',
          { job_id: jobId },
          jobId,
          '🚀 تم إرسال الماستر 60fps للطبخ بالخلفية'
        );
        return;
      }

      if (action === 'cancel-job') {
        await postJobAction(
          '/api/turbo/cancel',
          { job_id: jobId },
          jobId,
          'تم إرسال طلب إيقاف المهمة'
        );
      }
    });

    el.jobList.addEventListener('input', (e) => {
      const target = e.target;
      const steerField = target.dataset?.steer;
      if (steerField !== 'accent_color' && steerField !== 'accent_hex') return;
      const drawer = target.closest('[data-slot="steer"]');
      if (!drawer) return;

      if (steerField === 'accent_color') {
        const hex = target.value.toUpperCase();
        const hexInp = drawer.querySelector('[data-steer="accent_hex"]');
        if (hexInp) hexInp.value = hex;
        drawer.querySelectorAll('.swatch-btn').forEach((b) => {
          b.classList.toggle('active', (b.dataset.hex || '').toUpperCase() === hex);
        });
      } else if (steerField === 'accent_hex') {
        const raw = target.value.trim().toUpperCase();
        if (/^#[0-9A-F]{6}$/.test(raw)) {
          const colorInp = drawer.querySelector('[data-steer="accent_color"]');
          if (colorInp) colorInp.value = raw;
          drawer.querySelectorAll('.swatch-btn').forEach((b) => {
            b.classList.toggle('active', (b.dataset.hex || '').toUpperCase() === raw);
          });
        }
      }
    });
  }

  /* ──────────────────────────────────────────────────────────────
   * Smart Adaptive Queue Polling
   * ────────────────────────────────────────────────────────────── */
  function clearPollTimer() {
    if (state.pollTimer) {
      clearTimeout(state.pollTimer);
      state.pollTimer = null;
    }
  }

  function scheduleNextPoll() {
    clearPollTimer();
    if (document.hidden) {
      updatePollBadge('idle', 'متوقف بالخلفية');
      return;
    }

    const activeCount = (state.counts.queued || 0) + (state.counts.running || 0);
    if (activeCount > 0) {
      state.idleTicks = 0;
      updatePollBadge('live', 'تحديث حي 1.5s');
      state.pollTimer = setTimeout(() => fetchQueue(false), FAST_POLL_MS);
    } else if (state.idleTicks < MAX_IDLE_POLLS) {
      state.idleTicks += 1;
      updatePollBadge('slow', 'هادئ (12s)');
      state.pollTimer = setTimeout(() => fetchQueue(false), IDLE_POLL_MS);
    } else {
      updatePollBadge('idle', 'خامل — اضغط تحديث');
    }
  }

  function restartPolling(immediate = true) {
    state.idleTicks = 0;
    clearPollTimer();
    if (immediate) {
      fetchQueue(true);
    } else {
      scheduleNextPoll();
    }
  }

  async function fetchQueue(isManual = false) {
    if (state.fetching) return;
    state.fetching = true;
    if (isManual) el.refreshBtn.classList.add('is-spinning');

    try {
      const res = await fetch('/api/turbo/queue', { cache: 'no-store' });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        throw new Error(data.error || data.message || `HTTP ${res.status}`);
      }

      const norm = normalizeQueueResponse(data);
      state.jobs = norm.jobs;
      state.counts = norm.counts;
      state.hardware = norm.hardware;
      setErrorBanner('');
      renderTelemetry();
      renderJobCards();
    } catch (err) {
      setErrorBanner(`تعذّر قراءة حالة طابور التوربو (/api/turbo/queue): ${err.message || err}`);
      renderTelemetry();
      renderJobCards();
    } finally {
      state.fetching = false;
      el.refreshBtn.classList.remove('is-spinning');
      scheduleNextPoll();
    }
  }

  /* ──────────────────────────────────────────────────────────────
   * Initialization
   * ────────────────────────────────────────────────────────────── */
  function init() {
    state.batchRows = [createRowModel()];
    renderBatchRows();
    bindBatchRowEvents();
    bindJobCardEvents();

    el.batchToggleBtn.addEventListener('click', () => {
      state.batchCollapsed = !state.batchCollapsed;
      el.batchLauncherSection.classList.toggle('is-collapsed', state.batchCollapsed);
      el.batchBody.hidden = state.batchCollapsed;
      el.batchToggleBtn.setAttribute('aria-expanded', state.batchCollapsed ? 'false' : 'true');
    });

    el.addBatchRowBtn.addEventListener('click', () => {
      if (state.batchRows.length >= MAX_BATCH_ROWS) return;
      const last = state.batchRows[state.batchRows.length - 1];
      state.batchRows.push(createRowModel({
        template_id: last ? last.template_id : TEMPLATES[0].id,
        duration_sec: last ? last.duration_sec : 15,
        cta_ar: last ? last.cta_ar : DEFAULT_CTA,
      }));
      renderBatchRows();
      const inputs = el.batchRowsContainer.querySelectorAll('[data-field="topic_ar"]');
      if (inputs.length) inputs[inputs.length - 1].focus();
    });

    el.launchBatchBtn.addEventListener('click', handleLaunchClick);
    el.demoBatchBtn.addEventListener('click', handleDemoBatchClick);

    el.refreshBtn.addEventListener('click', () => {
      restartPolling(true);
    });

    el.statusFilters.addEventListener('click', (e) => {
      const btn = e.target.closest('.filter-pill');
      if (!btn || !btn.dataset.filter) return;
      state.filter = btn.dataset.filter;
      renderTelemetry();
      renderJobCards();
    });

    el.resetFilterBtn.addEventListener('click', () => {
      state.filter = 'all';
      renderTelemetry();
      renderJobCards();
    });

    el.preflightModalClose.addEventListener('click', closePreflightModal);
    el.preflightModal.addEventListener('click', (e) => {
      if (e.target.dataset.closeModal === 'true') closePreflightModal();
    });
    document.addEventListener('keydown', (e) => {
      if (e.key === 'Escape' && !el.preflightModal.hidden) {
        closePreflightModal();
      }
    });

    document.addEventListener('visibilitychange', () => {
      if (document.hidden) {
        clearPollTimer();
        updatePollBadge('idle', 'متوقف بالخلفية');
      } else {
        restartPolling(true);
      }
    });

    renderTelemetry();
    fetchQueue(true);
  }

  init();
})();
