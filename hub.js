/* Sadeq Studio — Global Video Hub Controller (XSS-safe DOM construction) */
(function () {
  'use strict';

  const SVG_NS = 'http://www.w3.org/2000/svg';

  const STATUS_LABELS = {
    needs_review: 'بانتظار المراجعة',
    approved: 'موافق عليه',
    rejected: 'مرفوض',
    in_progress: 'قيد العمل',
    ready: 'جاهز',
    complete: 'مكتمل',
  };

  const $ = (id) => document.getElementById(id);

  const els = {
    search: $('hubSearch'),
    refreshBtn: $('hubRefreshBtn'),
    storageBadge: $('hubStorageBadge'),
    storageText: $('hubStorageText'),
    fileSizeBadge: $('hubFileSizeBadge'),
    fileSizeText: $('hubFileSizeText'),
    driveBadge: $('hubDriveBadge'),
    driveText: $('hubDriveText'),
    channelList: $('channelList'),
    channelTotalBadge: $('channelTotalBadge'),
    projectSelect: $('hubProjectSelect'),
    driveSetupBtn: $('driveSetupBtn'),
    archiveApprovedBtn: $('archiveApprovedBtn'),
    archiveApprovedLabel: $('archiveApprovedLabel'),
    statusTabs: $('statusTabs'),
    videoGrid: $('videoGrid'),
    hubEmpty: $('hubEmpty'),
    hubError: $('hubError'),
    hubToast: $('hubToast'),
    cntAll: $('cntAll'),
    cntNeedsReview: $('cntNeedsReview'),
    cntApproved: $('cntApproved'),
    cntRejected: $('cntRejected'),
    cntArchived: $('cntArchived'),
    cntInProgress: $('cntInProgress'),
  };

  const state = {
    status: 'all',
    project: 'all',
    query: '',
    snapshot: null,
    defaultScopeSizeLabel: 'حجم الملفات: —',
    toastTimer: null,
    confirmDeleteKey: null,
    confirmDeleteTimer: null,
    confirmBulkTimer: null,
    confirmingBulk: false,
    busyCards: new Set(),
  };

  function svgIcon(paths) {
    const svg = document.createElementNS(SVG_NS, 'svg');
    svg.setAttribute('class', 'ico');
    svg.setAttribute('viewBox', '0 0 24 24');
    svg.setAttribute('fill', 'none');
    svg.setAttribute('stroke', 'currentColor');
    svg.setAttribute('stroke-width', '2');
    svg.setAttribute('stroke-linecap', 'round');
    svg.setAttribute('stroke-linejoin', 'round');
    svg.setAttribute('aria-hidden', 'true');
    paths.forEach((d) => {
      const p = document.createElementNS(SVG_NS, 'path');
      p.setAttribute('d', d);
      svg.appendChild(p);
    });
    return svg;
  }

  function showToast(msg, tone) {
    if (!els.hubToast) return;
    els.hubToast.textContent = String(msg || '');
    els.hubToast.classList.remove('is-success', 'is-error');
    if (tone === 'success') els.hubToast.classList.add('is-success');
    if (tone === 'error') els.hubToast.classList.add('is-error');
    els.hubToast.hidden = false;
    clearTimeout(state.toastTimer);
    state.toastTimer = setTimeout(() => {
      els.hubToast.hidden = true;
    }, tone === 'error' ? 4200 : 3200);
  }

  function formatDur(sec) {
    const s = Math.max(0, Math.round(Number(sec) || 0));
    const m = Math.floor(s / 60);
    const r = s % 60;
    return m + ':' + String(r).padStart(2, '0');
  }

  function formatMb(mbVal, bytesVal) {
    const mb = Number.isFinite(Number(mbVal))
      ? Number(mbVal)
      : (Number.isFinite(Number(bytesVal)) ? Number(bytesVal) / (1024 * 1024) : 0);
    if (mb >= 1024) return (mb / 1024).toFixed(2) + ' GB';
    if (mb >= 100) return Math.round(mb) + ' MB';
    if (mb >= 1) return mb.toFixed(1) + ' MB';
    if (mb > 0) return mb.toFixed(2) + ' MB';
    return '0 MB';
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

  function syncActiveStatusTab() {
    if (!els.statusTabs) return;
    els.statusTabs.querySelectorAll('[data-status]').forEach((el) => {
      const on = el.dataset.status === state.status;
      el.classList.toggle('active', on);
      el.setAttribute('aria-selected', on ? 'true' : 'false');
    });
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

  function renderTelemetry() {
    const st = (state.snapshot && state.snapshot.storage_summary) || {};
    const totalBytes = Number.isFinite(Number(st.studio_data_bytes))
      ? Number(st.studio_data_bytes)
      : (Number.isFinite(Number(st.total_local_bytes)) ? Number(st.total_local_bytes) : null);
    const totalGb = Number.isFinite(Number(st.studio_data_gb))
      ? Number(st.studio_data_gb)
      : (Number.isFinite(Number(st.total_local_gb)) ? Number(st.total_local_gb) : null);
    const exportsGb = Number.isFinite(Number(st.total_exports_gb)) ? Number(st.total_exports_gb) : null;
    const cacheMb = Number.isFinite(Number(st.cache_and_assets_mb)) ? Number(st.cache_and_assets_mb) : 0;

    if (els.storageText) {
      if (totalBytes !== null && totalBytes < 1024 ** 3) {
        els.storageText.textContent = 'مساحة Sadeq Studio: ' + formatMb(totalBytes / (1024 * 1024), totalBytes);
      } else {
        els.storageText.textContent = totalGb !== null
          ? ('مساحة Sadeq Studio: ' + totalGb.toFixed(2) + ' GB')
          : 'مساحة Sadeq Studio: —';
      }
    }
    if (els.storageBadge && exportsGb !== null) {
      els.storageBadge.title = 'إجمالي مساحة Sadeq Studio: ' + (totalGb || 0).toFixed(2) + ' GB · التصديرات: ' + exportsGb.toFixed(2) + ' GB · الكاش والمكتبات: ' + cacheMb.toFixed(1) + ' MB · المؤرشف: ' + (st.archived_count || 0);
    }

    const videos = (state.snapshot && Array.isArray(state.snapshot.videos)) ? state.snapshot.videos : [];
    const shownBytes = videos.reduce((acc, it) => acc + (Number(it.exports_size_bytes || it.local_size_bytes || 0) || 0), 0);
    const scopeLabel = videos.length
      ? ('حجم المعروض: ' + formatMb(shownBytes / (1024 * 1024), shownBytes))
      : 'حجم الملفات: 0 MB';
    state.defaultScopeSizeLabel = scopeLabel;
    if (els.fileSizeText) {
      els.fileSizeText.textContent = scopeLabel;
    }
    if (els.fileSizeBadge) {
      els.fileSizeBadge.title = 'إجمالي حجم الـ ' + videos.length + ' فيديو المعروضة حالياً (مرّر على أي فيديو لعرض حجم ملفه المباشر)';
    }

    const connected = Boolean(st.drive_connected);
    const rawAcc = String(st.drive_account || 'sadeqman44@gmail.com');
    const shortAcc = rawAcc.includes('@') ? rawAcc.split('@')[0] : rawAcc;
    if (els.driveBadge) {
      els.driveBadge.dataset.connected = connected ? 'true' : 'false';
      els.driveBadge.title = connected
        ? ('Google Drive متصل · ' + (st.drive_root || ''))
        : 'Google Drive غير متصل حالياً على هذا الجهاز';
    }
    if (els.driveText) {
      els.driveText.textContent = connected
        ? ('Drive: ' + shortAcc + ' · Sadeq Studio + MS Group Hub')
        : ('Drive: غير متصل (' + shortAcc + ')');
    }

    if (els.archiveApprovedLabel && !state.confirmingBulk) {
      const cleanableGb = Number(st.approved_cleanable_gb || 0);
      els.archiveApprovedLabel.textContent = cleanableGb >= 0.01
        ? ('أرشفة الموافق عليها وتنظيف المساحة (' + cleanableGb.toFixed(2) + ' GB)')
        : 'أرشفة الموافق عليها وتنظيف المساحة';
    }
  }

  function renderCounts() {
    const c = (state.snapshot && state.snapshot.counts) || {};
    if (els.cntAll) els.cntAll.textContent = String(c.all || 0);
    if (els.cntNeedsReview) els.cntNeedsReview.textContent = String(c.needs_review || 0);
    if (els.cntApproved) els.cntApproved.textContent = String(c.approved || 0);
    if (els.cntRejected) els.cntRejected.textContent = String(c.rejected || 0);
    if (els.cntArchived) els.cntArchived.textContent = String(c.archived || 0);
    if (els.cntInProgress) els.cntInProgress.textContent = String(c.in_progress || 0);
  }

  function renderChannels() {
    const channels = (state.snapshot && state.snapshot.channels) || [];
    const totalAll = (state.snapshot && state.snapshot.counts && state.snapshot.counts.all) || 0;
    const totalNeeds = (state.snapshot && state.snapshot.counts && state.snapshot.counts.needs_review) || 0;

    if (els.channelTotalBadge) {
      els.channelTotalBadge.textContent = String(channels.length);
    }

    if (els.channelList) {
      els.channelList.textContent = '';

      const makeBtn = (pid, name, total, needs, driveLabel) => {
        const btn = document.createElement('button');
        btn.type = 'button';
        btn.className = 'channel-btn' + (state.project === pid ? ' active' : '');
        if (driveLabel) btn.title = name + ' · ' + driveLabel;

        const lbl = document.createElement('span');
        lbl.className = 'channel-name';
        lbl.textContent = name;
        btn.appendChild(lbl);

        const badges = document.createElement('span');
        badges.className = 'channel-badges';
        if (needs > 0) {
          const w = document.createElement('span');
          w.className = 'pill warn';
          w.title = 'بانتظار المراجعة';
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

      els.channelList.appendChild(makeBtn('all', 'كل المشاريع', totalAll, totalNeeds, ''));
      channels.forEach((ch) => {
        const dl = ch.drive_target && ch.drive_target.label ? ('Drive: ' + ch.drive_target.label) : '';
        els.channelList.appendChild(makeBtn(ch.project_id, ch.project_name, ch.total_works, ch.needs_review, dl));
      });
    }

    if (els.projectSelect) {
      els.projectSelect.textContent = '';
      const allOpt = document.createElement('option');
      allOpt.value = 'all';
      allOpt.textContent = 'كل المشاريع (' + totalAll + ')';
      if (state.project === 'all') allOpt.selected = true;
      els.projectSelect.appendChild(allOpt);

      channels.forEach((ch) => {
        const opt = document.createElement('option');
        opt.value = ch.project_id;
        opt.textContent = ch.project_name + ' (' + ch.total_works + ')';
        if (state.project === ch.project_id) opt.selected = true;
        els.projectSelect.appendChild(opt);
      });
    }
  }

  function cardKey(item) {
    return item.project_id + '::' + item.work_id;
  }

  async function handleDecision(item, decision) {
    const key = cardKey(item);
    if (state.busyCards.has(key)) return;
    state.busyCards.add(key);
    try {
      const url = '/api/review/' + encodeURIComponent(item.project_id) + '/' + encodeURIComponent(item.work_id) + '/decision';
      await apiPost(url, { decision: decision });
      showToast(
        decision === 'approve'
          ? ('✓ تمت الموافقة على «' + item.title + '»')
          : ('تم رفض «' + item.title + '»'),
        decision === 'approve' ? 'success' : ''
      );
      await loadHub();
    } catch (err) {
      showToast('تعذر حفظ القرار: ' + (err.message || err), 'error');
    } finally {
      state.busyCards.delete(key);
    }
  }

  async function handleDriveArchive(item, btnEl) {
    const key = cardKey(item);
    if (state.busyCards.has(key)) return;
    state.busyCards.add(key);
    const origText = btnEl ? btnEl.textContent : '';
    if (btnEl) {
      btnEl.disabled = true;
      btnEl.textContent = 'جاري الأرشفة…';
    }
    try {
      const res = await apiPost('/api/drive/archive', {
        project_id: item.project_id,
        work_id: item.work_id,
        clean_local: true,
      });
      const targetLabel = (res.drive_target && (res.drive_target.short_label || res.drive_target.label)) || 'Google Drive';
      const freedMb = Number(res.freed_mb || 0);
      if (freedMb > 0) {
        showToast('✓ تمت الأرشفة إلى ' + targetLabel + ' وتنظيف ' + formatMb(freedMb, res.freed_bytes), 'success');
      } else if (res.already_archived && res.local_cleaned) {
        showToast('✓ مؤرشف مسبقاً في ' + targetLabel + ' والمساحة المحلية نظيفة', 'success');
      } else {
        showToast('✓ تم التحقق والأرشفة إلى ' + targetLabel, 'success');
      }
      await loadHub();
    } catch (err) {
      showToast('تعذرت الأرشفة إلى الدرايف: ' + (err.message || err), 'error');
      if (btnEl) {
        btnEl.disabled = false;
        btnEl.textContent = origText;
      }
    } finally {
      state.busyCards.delete(key);
    }
  }

  function setDeleteBtnLabel(btnEl, label) {
    if (!btnEl) return;
    const lbl = btnEl.querySelector('.btn-delete-label');
    if (lbl) lbl.textContent = label;
    else btnEl.textContent = label;
  }

  function clearDeleteArm() {
    clearTimeout(state.confirmDeleteTimer);
    state.confirmDeleteKey = null;
    if (!els.videoGrid) return;
    els.videoGrid.querySelectorAll('.btn-delete.is-confirming').forEach((b) => {
      b.classList.remove('is-confirming');
      setDeleteBtnLabel(b, 'حذف سريع');
    });
  }

  async function handleFastDelete(item, btnEl, cardEl) {
    const key = cardKey(item);
    if (state.busyCards.has(key)) return;

    if (state.confirmDeleteKey !== key) {
      clearDeleteArm();
      state.confirmDeleteKey = key;
      btnEl.classList.add('is-confirming');
      setDeleteBtnLabel(btnEl, 'تأكيد الحذف؟');
      state.confirmDeleteTimer = setTimeout(clearDeleteArm, 4200);
      return;
    }

    clearTimeout(state.confirmDeleteTimer);
    state.confirmDeleteKey = null;
    state.busyCards.add(key);
    btnEl.disabled = true;
    setDeleteBtnLabel(btnEl, 'جاري الحذف…');

    try {
      const res = await apiPost('/api/work/delete', {
        project_id: item.project_id,
        work_id: item.work_id,
        confirm: true,
      });
      if (cardEl) cardEl.classList.add('is-removing');
      const freedLabel = formatMb(res.freed_mb, res.freed_bytes);
      showToast('تم حذف «' + item.title + '» وتوفير ' + freedLabel + ' من المساحة المحلية', 'success');
      setTimeout(() => {
        loadHub();
      }, 210);
    } catch (err) {
      showToast('تعذر حذف الفيديو: ' + (err.message || err), 'error');
      btnEl.disabled = false;
      btnEl.classList.remove('is-confirming');
      setDeleteBtnLabel(btnEl, 'حذف سريع');
    } finally {
      state.busyCards.delete(key);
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
      const isApproved = item.decision === 'approved' || item.workflow_status === 'approved';
      const isRejected = item.decision === 'rejected' || item.workflow_status === 'rejected';
      const isArchived = Boolean(item.is_archived || (item.drive_archive && item.drive_archive.archived));
      const localCleaned = Boolean(item.drive_archive && item.drive_archive.local_cleaned);
      const hasExport = Boolean(item.local_mp4_exists || item.version_count > 0);

      const card = document.createElement('article');
      card.className = 'video-card'
        + (isApproved ? ' is-approved' : '')
        + (isRejected ? ' is-rejected' : '')
        + (hasQueued ? ' is-queued' : '');
      card.dataset.workId = item.work_id;

      // Thumbnail stage -> opens Review Page directly
      const thumbLink = document.createElement('a');
      thumbLink.className = 'card-thumb-wrap';
      thumbLink.href = item.review_url;
      thumbLink.title = 'فتح صفحة المراجعة';

      if (item.thumb_url) {
        const img = document.createElement('img');
        img.src = item.thumb_url;
        img.alt = item.title;
        img.loading = 'lazy';
        thumbLink.appendChild(img);
      } else {
        const ph = document.createElement('div');
        ph.className = 'thumb-placeholder';
        ph.appendChild(svgIcon(['M5 3l14 9-14 9V3z']));
        const tx = document.createElement('small');
        tx.textContent = 'مسودة بدون تصدير MP4 بعد';
        ph.appendChild(tx);
        thumbLink.appendChild(ph);
      }

      const hoverPill = document.createElement('span');
      hoverPill.className = 'thumb-hover-pill';
      hoverPill.textContent = 'فتح المراجعة';
      thumbLink.appendChild(hoverPill);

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
        qBadge.textContent = 'بانتظار الإيجنت (' + item.pending_send.count + ')';
        thumbLink.appendChild(qBadge);
      }
      card.appendChild(thumbLink);

      // Card Body
      const body = document.createElement('div');
      body.className = 'card-body';

      // Top status pill + project + compact timeline/chat links
      const topRow = document.createElement('div');
      topRow.className = 'card-top-row';

      const stCode = item.workflow_status || 'in_progress';
      const statusPill = document.createElement('span');
      statusPill.className = 'status-pill';
      statusPill.dataset.status = stCode;
      const stDot = document.createElement('i');
      stDot.className = 'sdot st-' + (STATUS_LABELS[stCode] ? stCode : 'in_progress');
      statusPill.appendChild(stDot);
      statusPill.appendChild(document.createTextNode(item.workflow_status_ar || STATUS_LABELS[stCode] || stCode));
      topRow.appendChild(statusPill);

      const topMeta = document.createElement('div');
      topMeta.className = 'card-top-meta';

      const pTag = document.createElement('span');
      pTag.className = 'project-tag';
      pTag.title = item.project_name;
      pTag.textContent = item.project_name;
      topMeta.appendChild(pTag);

      const edLink = document.createElement('a');
      edLink.className = 'card-mini-link';
      edLink.href = item.editor_url;
      edLink.title = 'فتح الفيديو بالتايم لاين';
      edLink.textContent = 'التايم لاين';
      topMeta.appendChild(edLink);

      if (item.source_chat && item.source_chat.url) {
        const chatLink = document.createElement('a');
        chatLink.className = 'card-mini-link';
        chatLink.href = item.source_chat.url;
        chatLink.target = '_blank';
        chatLink.rel = 'noopener noreferrer';
        chatLink.title = item.source_chat.label || 'فتح المحادثة الأصلية';
        chatLink.textContent = 'المحادثة ↗';
        topMeta.appendChild(chatLink);
      }

      topRow.appendChild(topMeta);
      body.appendChild(topRow);

      // Clickable Title
      const titleEl = document.createElement('h2');
      titleEl.className = 'card-title';
      const titleLink = document.createElement('a');
      titleLink.href = item.review_url;
      titleLink.textContent = item.title;
      titleEl.appendChild(titleLink);
      body.appendChild(titleEl);

      // Local size + Drive destination / archive status + date
      const metaStrip = document.createElement('div');
      metaStrip.className = 'card-meta-strip';

      const sizePill = document.createElement('span');
      if (localCleaned && Number(item.exports_size_bytes || 0) === 0) {
        sizePill.className = 'meta-pill size-cleaned';
        sizePill.textContent = '✓ تم تنظيف المحلي';
      } else {
        const mb = Number(item.exports_size_mb || item.local_size_mb || 0);
        const bytes = Number(item.exports_size_bytes || item.local_size_bytes || 0);
        sizePill.className = 'meta-pill size-pill';
        sizePill.dir = 'ltr';
        sizePill.textContent = formatMb(mb, bytes);
        sizePill.title = 'حجم التصدير المحلي على جهازك';
      }
      metaStrip.appendChild(sizePill);

      const target = item.drive_target || null;
      const drivePill = document.createElement('span');
      if (isArchived) {
        const archLabel = (item.drive_archive && (item.drive_archive.short_label || item.drive_archive.folder_label))
          || (target && (target.short_label || target.label))
          || 'Drive';
        drivePill.className = 'meta-pill drive-archived-pill';
        drivePill.textContent = 'مؤرشف ✓ · ' + archLabel;
        drivePill.title = (item.drive_archive && item.drive_archive.relative_path) || archLabel;
      } else if (target) {
        drivePill.className = 'meta-pill ' + (target.is_existing_hub ? 'drive-hub-pill' : 'drive-studio-pill');
        drivePill.textContent = target.short_label || target.label || 'Sadeq Studio';
        drivePill.title = 'وجهة Google Drive: ' + (target.relative_path || target.label || '');
      }
      if (drivePill.textContent) metaStrip.appendChild(drivePill);

      if (item.open_notes > 0) {
        const nb = document.createElement('span');
        nb.className = 'meta-pill notes-badge';
        nb.textContent = item.open_notes + ' ملاحظة';
        metaStrip.appendChild(nb);
      }

      const dt = formatDate(item.updated_at);
      if (dt) {
        const ds = document.createElement('span');
        ds.className = 'meta-date';
        ds.textContent = dt;
        metaStrip.appendChild(ds);
      }
      body.appendChild(metaStrip);

      // Unified 4-Button Action Row
      const actions = document.createElement('div');
      actions.className = 'card-actions';

      // 1. Approve (موافقة)
      const approveBtn = document.createElement('button');
      approveBtn.type = 'button';
      approveBtn.className = 'act-btn btn-approve' + (isApproved ? ' is-active' : '');
      approveBtn.title = 'موافقة على الفيديو';
      approveBtn.appendChild(svgIcon(['M20 6 9 17l-5-5']));
      const appLbl = document.createElement('span');
      appLbl.textContent = 'موافقة';
      approveBtn.appendChild(appLbl);
      approveBtn.addEventListener('click', () => handleDecision(item, 'approve'));
      actions.appendChild(approveBtn);

      // 2. Reject (رفض)
      const rejectBtn = document.createElement('button');
      rejectBtn.type = 'button';
      rejectBtn.className = 'act-btn btn-reject' + (isRejected ? ' is-active' : '');
      rejectBtn.title = 'رفض الفيديو';
      rejectBtn.appendChild(svgIcon(['M18 6 6 18', 'm6 6 12 12']));
      const rejLbl = document.createElement('span');
      rejLbl.textContent = 'رفض';
      rejectBtn.appendChild(rejLbl);
      rejectBtn.addEventListener('click', () => handleDecision(item, 'reject'));
      actions.appendChild(rejectBtn);

      // 3. Drive + Clean (درايف + تنظيف)
      const driveBtn = document.createElement('button');
      driveBtn.type = 'button';
      driveBtn.className = 'act-btn btn-drive' + (isArchived && localCleaned ? ' is-archived' : '');
      if (isArchived && localCleaned) {
        driveBtn.title = 'مؤرشف بالدرايف وتم تنظيف الملف المحلي';
        driveBtn.appendChild(svgIcon(['M20 6 9 17l-5-5']));
        const dl = document.createElement('span');
        dl.textContent = 'مؤرشف ✓';
        driveBtn.appendChild(dl);
        driveBtn.disabled = true;
      } else {
        driveBtn.title = hasExport
          ? ('أرشفة إلى ' + ((target && target.label) || 'Google Drive') + ' وتنظيف MP4 المحلي')
          : 'لا توجد نسخة MP4 مصدّرة للأرشفة بعد';
        driveBtn.disabled = !hasExport;
        driveBtn.appendChild(svgIcon(['M12 13V3', 'm8 7 4-4 4 4', 'M4 15a5 5 0 0 1 2-9.6A7 7 0 0 1 19.5 8 4 4 0 0 1 20 16H5']));
        const dl = document.createElement('span');
        dl.textContent = 'درايف + تنظيف';
        driveBtn.appendChild(dl);
        driveBtn.addEventListener('click', () => handleDriveArchive(item, driveBtn));
      }
      actions.appendChild(driveBtn);

      // 4. Fast Delete (حذف سريع — inline 2-click confirm, ZERO window.alert)
      const delBtn = document.createElement('button');
      delBtn.type = 'button';
      delBtn.className = 'act-btn btn-delete';
      delBtn.title = 'حذف سريع للفيديو وملفات تصديره المحلية بدون لمس المصدر';
      delBtn.appendChild(svgIcon(['M3 6h18', 'M19 6v14c0 1-1 2-2 2H7c-1 0-2-1-2-2V6', 'M8 6V4c0-1 1-2 2-2h4c1 0 2 1 2 2v2']));
      const delLbl = document.createElement('span');
      delLbl.className = 'btn-delete-label';
      delLbl.textContent = 'حذف سريع';
      delBtn.appendChild(delLbl);
      delBtn.addEventListener('click', (e) => {
        e.stopPropagation();
        handleFastDelete(item, delBtn, card);
      });
      actions.appendChild(delBtn);

      body.appendChild(actions);
      card.appendChild(body);
      card.addEventListener('mouseenter', () => {
        if (!els.fileSizeText) return;
        const latestB = Number(item.latest_export_size_bytes || 0);
        const expB = Number(item.exports_size_bytes || 0);
        const locB = Number(item.local_size_bytes || 0);
        const b = latestB > 0 ? latestB : (expB > 0 ? expB : locB);
        els.fileSizeText.textContent = b > 0
          ? ('حجم الملف: ' + formatMb(b / (1024 * 1024), b))
          : (localCleaned ? 'حجم الملف: منظّف محلياً ✓' : 'حجم الملف: مسودة');
      });
      card.addEventListener('mouseleave', () => {
        if (els.fileSizeText) els.fileSizeText.textContent = state.defaultScopeSizeLabel;
      });
      els.videoGrid.appendChild(card);
    });
  }

  function renderAll() {
    renderTelemetry();
    renderCounts();
    renderChannels();
    renderVideos();
    syncActiveStatusTab();
  }

  async function handleDriveSetup() {
    if (!els.driveSetupBtn) return;
    els.driveSetupBtn.disabled = true;
    try {
      const res = await apiPost('/api/drive/setup', { create_folders: true });
      const created = Array.isArray(res.created_folders) ? res.created_folders.length : 0;
      const existing = Array.isArray(res.existing_folders) ? res.existing_folders.length : 0;
      showToast(
        created > 0
          ? ('✓ تم تنظيم فولدرات الدرايف (جديد: ' + created + ' · جاهز: ' + existing + ')')
          : ('✓ فولدرات Google Drive منظمة وجاهزة (' + existing + ' فولدر)'),
        'success'
      );
      await loadHub();
    } catch (err) {
      showToast('تعذر تنظيم فولدرات الدرايف: ' + (err.message || err), 'error');
    } finally {
      els.driveSetupBtn.disabled = false;
    }
  }

  function resetBulkConfirm() {
    clearTimeout(state.confirmBulkTimer);
    state.confirmingBulk = false;
    if (els.archiveApprovedBtn) els.archiveApprovedBtn.classList.remove('is-confirming');
    renderTelemetry();
  }

  async function handleBulkArchiveApproved() {
    if (!els.archiveApprovedBtn) return;
    if (!state.confirmingBulk) {
      state.confirmingBulk = true;
      els.archiveApprovedBtn.classList.add('is-confirming');
      if (els.archiveApprovedLabel) els.archiveApprovedLabel.textContent = 'تأكيد الأرشفة وتنظيف المساحة؟';
      state.confirmBulkTimer = setTimeout(resetBulkConfirm, 4500);
      return;
    }

    clearTimeout(state.confirmBulkTimer);
    state.confirmingBulk = false;
    els.archiveApprovedBtn.classList.remove('is-confirming');
    els.archiveApprovedBtn.disabled = true;
    if (els.archiveApprovedLabel) els.archiveApprovedLabel.textContent = 'جاري الأرشفة…';

    try {
      const payload = { mode: 'approved', clean_local: true };
      if (state.project && state.project !== 'all') payload.project_id = state.project;
      const res = await apiPost('/api/drive/archive', payload);
      const count = Number(res.archived_count || 0);
      const freed = formatMb(res.freed_mb, res.freed_bytes);
      if (count > 0) {
        showToast('✓ تمت أرشفة ' + count + ' فيديو وتوفير ' + freed + ' من المساحة المحلية', 'success');
      } else {
        showToast('ماكو فيديوهات موافق عليها تحتاج أرشفة جديدة حالياً');
      }
      await loadHub();
    } catch (err) {
      showToast('تعذرت الأرشفة الجماعية: ' + (err.message || err), 'error');
    } finally {
      els.archiveApprovedBtn.disabled = false;
      renderTelemetry();
    }
  }

  function bindEvents() {
    if (els.statusTabs) {
      els.statusTabs.addEventListener('click', (e) => {
        const btn = e.target.closest('[data-status]');
        if (!btn) return;
        state.status = btn.dataset.status || 'all';
        syncActiveStatusTab();
        loadHub();
      });
    }
    if (els.projectSelect) {
      els.projectSelect.addEventListener('change', () => {
        state.project = els.projectSelect.value || 'all';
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
        showToast('تم تحديث القائمة وحساب المساحة');
      });
    }
    if (els.driveSetupBtn) {
      els.driveSetupBtn.addEventListener('click', handleDriveSetup);
    }
    if (els.archiveApprovedBtn) {
      els.archiveApprovedBtn.addEventListener('click', handleBulkArchiveApproved);
    }
    document.addEventListener('click', (e) => {
      if (state.confirmDeleteKey && !e.target.closest('.btn-delete')) {
        clearDeleteArm();
      }
    });
  }

  function init() {
    const qs = new URLSearchParams(window.location.search || '');
    if (qs.get('status')) state.status = qs.get('status');
    if (qs.get('project')) state.project = qs.get('project');
    bindEvents();
    syncActiveStatusTab();
    loadHub();
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();
