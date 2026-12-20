/* Sadeq Studio — Global Video Hub Controller (Safe DOM construction) */
(function () {
  'use strict';

  const STATUS_OPTIONS = [
    { value: 'needs_review', label: 'يحتاج مراجعة' },
    { value: 'in_progress', label: 'قيد العمل' },
    { value: 'ready', label: 'جاهز' },
    { value: 'complete', label: 'مكتمل' },
  ];

  const $ = (id) => document.getElementById(id);

  const els = {
    search: $('hubSearch'),
    refreshBtn: $('hubRefreshBtn'),
    channelList: $('channelList'),
    statusTabs: $('statusTabs'),
    videoGrid: $('videoGrid'),
    hubEmpty: $('hubEmpty'),
    hubError: $('hubError'),
    hubToast: $('hubToast'),
    cntAll: $('cntAll'),
    cntNeedsReview: $('cntNeedsReview'),
    cntInProgress: $('cntInProgress'),
    cntPendingSend: $('cntPendingSend'),
    cntReady: $('cntReady'),
    cntComplete: $('cntComplete'),
    sumNeedsReview: $('sumNeedsReview'),
    sumPendingSend: $('sumPendingSend'),
    sumReady: $('sumReady'),
    sumComplete: $('sumComplete'),
  };

  const state = {
    status: 'all',
    project: 'all',
    query: '',
    snapshot: null,
    toastTimer: null,
  };

  function showToast(msg) {
    if (!els.hubToast) return;
    els.hubToast.textContent = String(msg || '');
    els.hubToast.hidden = false;
    clearTimeout(state.toastTimer);
    state.toastTimer = setTimeout(() => {
      els.hubToast.hidden = true;
    }, 2800);
  }

  function formatDur(sec) {
    const s = Math.max(0, Math.round(Number(sec) || 0));
    const m = Math.floor(s / 60);
    const r = s % 60;
    return m + ':' + String(r).padStart(2, '0');
  }

  function formatDate(ts) {
    if (!ts) return '';
    try {
      const d = new Date(ts > 1e12 ? ts : ts * 1000);
      if (Number.isNaN(d.getTime())) return '';
      return d.toLocaleDateString('ar-IQ', { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' });
    } catch (_) {
      return '';
    }
  }

  async function apiGet(url) {
    const resp = await fetch(url, { headers: { Accept: 'application/json' } });
    const data = await resp.json().catch(() => ({}));
    if (!resp.ok) throw new Error(data.error || ('HTTP ' + resp.status));
    return data;
  }

  async function apiPost(url, body) {
    const resp = await fetch(url, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', Accept: 'application/json' },
      body: JSON.stringify(body || {}),
    });
    const data = await resp.json().catch(() => ({}));
    if (!resp.ok) throw new Error(data.error || ('HTTP ' + resp.status));
    return data;
  }

  async function loadHub() {
    if (els.hubError) els.hubError.hidden = true;
    const qs = new URLSearchParams();
    if (state.status && state.status !== 'all') qs.set('status', state.status);
    if (state.project && state.project !== 'all') qs.set('project', state.project);
    if (state.query.trim()) qs.set('q', state.query.trim());
    try {
      const data = await apiGet('/api/hub' + (qs.toString() ? ('?' + qs.toString()) : ''));
      state.snapshot = data;
      renderAll();
    } catch (err) {
      if (els.hubError) {
        els.hubError.textContent = 'تعذر تحميل مكتبة الفيديوهات: ' + (err.message || err);
        els.hubError.hidden = false;
      }
    }
  }

  function renderCounts() {
    const c = (state.snapshot && state.snapshot.counts) || {};
    if (els.cntAll) els.cntAll.textContent = String(c.all || 0);
    if (els.cntNeedsReview) els.cntNeedsReview.textContent = String(c.needs_review || 0);
    if (els.cntInProgress) els.cntInProgress.textContent = String(c.in_progress || 0);
    if (els.cntPendingSend) els.cntPendingSend.textContent = String(c.pending_send || 0);
    if (els.cntReady) els.cntReady.textContent = String(c.ready || 0);
    if (els.cntComplete) els.cntComplete.textContent = String(c.complete || 0);

    if (els.sumNeedsReview) els.sumNeedsReview.textContent = String(c.needs_review || 0);
    if (els.sumPendingSend) els.sumPendingSend.textContent = String(c.pending_send || 0);
    if (els.sumReady) els.sumReady.textContent = String(c.ready || 0);
    if (els.sumComplete) els.sumComplete.textContent = String(c.complete || 0);
  }

  function renderChannels() {
    if (!els.channelList) return;
    els.channelList.textContent = '';
    const channels = (state.snapshot && state.snapshot.channels) || [];
    const totalAll = (state.snapshot && state.snapshot.counts && state.snapshot.counts.all) || 0;

    const makeBtn = (pid, name, total, needs) => {
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'channel-btn' + (state.project === pid ? ' active' : '');
      const lbl = document.createElement('span');
      lbl.className = 'channel-name';
      lbl.textContent = name;
      btn.appendChild(lbl);

      const badges = document.createElement('span');
      badges.className = 'channel-badges';
      if (needs > 0) {
        const w = document.createElement('span');
        w.className = 'pill warn';
        w.title = 'يحتاج مراجعة';
        w.textContent = String(needs);
        badges.appendChild(w);
      }
      const t = document.createElement('span');
      t.className = 'pill';
      t.textContent = String(total);
      badges.appendChild(t);
      btn.appendChild(badges);

      btn.addEventListener('click', () => {
        state.project = pid;
        loadHub();
      });
      return btn;
    };

    els.channelList.appendChild(
      makeBtn('all', 'كل المشاريع', totalAll, (state.snapshot && state.snapshot.counts && state.snapshot.counts.needs_review) || 0)
    );
    channels.forEach((ch) => {
      els.channelList.appendChild(makeBtn(ch.project_id, ch.project_name, ch.total_works, ch.needs_review));
    });
  }

  async function updateStatus(item, nextStatus) {
    try {
      await apiPost('/api/review/' + encodeURIComponent(item.project_id) + '/' + encodeURIComponent(item.work_id) + '/status', {
        workflow_status: nextStatus,
      });
      showToast('تم تحديث حالة «' + item.title + '»');
      loadHub();
    } catch (err) {
      showToast('تعذر تحديث الحالة: ' + (err.message || err));
    }
  }

  function renderVideos() {
    if (!els.videoGrid) return;
    els.videoGrid.textContent = '';
    const videos = (state.snapshot && state.snapshot.videos) || [];
    if (els.hubEmpty) els.hubEmpty.hidden = videos.length > 0;
    if (!videos.length) return;

    videos.forEach((item) => {
      const hasQueued = Boolean(item.pending_send && item.pending_send.count > 0);
      const card = document.createElement('article');
      card.className = 'video-card'
        + (item.workflow_status === 'needs_review' ? ' is-needs-review' : '')
        + (hasQueued ? ' is-queued' : '');

      // Thumbnail link -> opens Review Page directly
      const thumbLink = document.createElement('a');
      thumbLink.className = 'card-thumb-wrap';
      thumbLink.href = item.review_url;
      if (item.thumb_url) {
        const img = document.createElement('img');
        img.src = item.thumb_url;
        img.alt = item.title;
        img.loading = 'lazy';
        thumbLink.appendChild(img);
      } else {
        const ph = document.createElement('div');
        ph.className = 'thumb-placeholder';
        const ic = document.createElement('span');
        ic.textContent = '▷';
        const tx = document.createElement('small');
        tx.textContent = 'مسودة بدون تصدير MP4 بعد';
        ph.appendChild(ic);
        ph.appendChild(tx);
        thumbLink.appendChild(ph);
      }

      if (item.version_count > 0) {
        const vBadge = document.createElement('span');
        vBadge.className = 'thumb-badge-tr';
        vBadge.dir = 'ltr';
        vBadge.textContent = 'V' + item.version_count;
        thumbLink.appendChild(vBadge);
      }
      if (item.duration > 0) {
        const dBadge = document.createElement('span');
        dBadge.className = 'thumb-badge-tl';
        dBadge.dir = 'ltr';
        dBadge.textContent = formatDur(item.duration);
        thumbLink.appendChild(dBadge);
      }
      if (hasQueued) {
        const qBadge = document.createElement('span');
        qBadge.className = 'thumb-badge-bl';
        qBadge.textContent = '✦ بانتظار الإيجنت (' + item.pending_send.count + ')';
        thumbLink.appendChild(qBadge);
      }
      card.appendChild(thumbLink);

      // Card Body
      const body = document.createElement('div');
      body.className = 'card-body';

      const topRow = document.createElement('div');
      topRow.className = 'card-top-row';

      const sel = document.createElement('select');
      sel.className = 'status-select';
      sel.dataset.status = item.workflow_status;
      sel.setAttribute('aria-label', 'حالة الفيديو');
      STATUS_OPTIONS.forEach((opt) => {
        const o = document.createElement('option');
        o.value = opt.value;
        o.textContent = opt.label;
        if (opt.value === item.workflow_status) o.selected = true;
        sel.appendChild(o);
      });
      sel.addEventListener('change', () => updateStatus(item, sel.value));
      topRow.appendChild(sel);

      const pTag = document.createElement('span');
      pTag.className = 'project-tag';
      pTag.title = item.project_name;
      pTag.textContent = item.project_name;
      topRow.appendChild(pTag);
      body.appendChild(topRow);

      const titleEl = document.createElement('h2');
      titleEl.className = 'card-title';
      titleEl.textContent = item.title;
      body.appendChild(titleEl);

      const meta = document.createElement('div');
      meta.className = 'card-meta';
      if (item.open_notes > 0) {
        const nb = document.createElement('span');
        nb.className = 'notes-badge';
        nb.textContent = item.open_notes + ' ملاحظة مفتوحة';
        meta.appendChild(nb);
      } else if (item.total_notes > 0) {
        const nb = document.createElement('span');
        nb.textContent = '✓ ' + item.resolved_notes + ' منجزة';
        meta.appendChild(nb);
      }
      if (item.style_pack) {
        const sp = document.createElement('span');
        sp.textContent = item.style_pack;
        meta.appendChild(sp);
      }
      const dt = formatDate(item.updated_at);
      if (dt) {
        const ds = document.createElement('span');
        ds.textContent = dt;
        meta.appendChild(ds);
      }
      body.appendChild(meta);

      const actions = document.createElement('div');
      actions.className = 'card-actions';

      const revBtn = document.createElement('a');
      revBtn.className = 'btn small ' + (item.workflow_status === 'needs_review' ? 'gold' : 'primary');
      revBtn.href = item.review_url;
      revBtn.textContent = '◎ مراجعة';
      actions.appendChild(revBtn);

      const edBtn = document.createElement('a');
      edBtn.className = 'btn small';
      edBtn.href = item.editor_url;
      edBtn.textContent = '▣ التايم لاين';
      actions.appendChild(edBtn);

      if (item.source_chat && item.source_chat.url) {
        const chatBtn = document.createElement('a');
        chatBtn.className = 'btn small ghost';
        chatBtn.href = item.source_chat.url;
        chatBtn.target = '_blank';
        chatBtn.rel = 'noopener noreferrer';
        chatBtn.textContent = (item.source_chat.label || 'المحادثة') + ' ↗';
        actions.appendChild(chatBtn);
      }

      if (item.workflow_status !== 'complete') {
        const doneBtn = document.createElement('button');
        doneBtn.type = 'button';
        doneBtn.className = 'btn small ghost';
        doneBtn.title = 'تحديد كمكتمل';
        doneBtn.textContent = '✓ إكمال';
        doneBtn.addEventListener('click', () => updateStatus(item, 'complete'));
        actions.appendChild(doneBtn);
      }

      body.appendChild(actions);
      card.appendChild(body);
      els.videoGrid.appendChild(card);
    });
  }

  function renderAll() {
    renderCounts();
    renderChannels();
    renderVideos();
  }

  function bindEvents() {
    if (els.statusTabs) {
      els.statusTabs.addEventListener('click', (e) => {
        const btn = e.target.closest('[data-status]');
        if (!btn) return;
        state.status = btn.dataset.status || 'all';
        els.statusTabs.querySelectorAll('[data-status]').forEach((el) => {
          const on = el.dataset.status === state.status;
          el.classList.toggle('active', on);
          el.setAttribute('aria-selected', on ? 'true' : 'false');
        });
        loadHub();
      });
    }
    if (els.search) {
      let debounce = null;
      els.search.addEventListener('input', () => {
        state.query = els.search.value;
        clearTimeout(debounce);
        debounce = setTimeout(loadHub, 180);
      });
    }
    if (els.refreshBtn) {
      els.refreshBtn.addEventListener('click', () => {
        loadHub();
        showToast('تم تحديث القائمة');
      });
    }
  }

  function init() {
    const qs = new URLSearchParams(window.location.search || '');
    if (qs.get('status')) state.status = qs.get('status');
    if (qs.get('project')) state.project = qs.get('project');
    bindEvents();
    loadHub();
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();
