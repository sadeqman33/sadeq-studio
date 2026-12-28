/* Sadeq Studio — Interactive Timestamped Video Review & AI Feedback Loop */
(function (root) {
  'use strict';

  const FRAME_STEP = 0.033;
  const BIG_STEP = 1.0;
  const STATUS_POLL_MS = 4000;
  const EPS = 1e-6;

  const CATEGORY_META = {
    caption: { label: 'كابشن', color: 'var(--cat-caption)' },
    card: { label: 'كارت وموشن', color: 'var(--cat-card)' },
    audio: { label: 'صوت وSFX', color: 'var(--cat-audio)' },
    cut: { label: 'قص وتوقيت', color: 'var(--cat-cut)' },
    color: { label: 'ألوان وعزل', color: 'var(--cat-color)' },
    general: { label: 'عام', color: 'var(--cat-general)' },
  };

  function isFiniteNum(v) {
    return typeof v === 'number' ? Number.isFinite(v) : (v !== null && v !== '' && typeof v !== 'boolean' && Number.isFinite(Number(v)));
  }

  function formatTimecode(sec) {
    const s = Math.max(0, Number.isFinite(Number(sec)) ? Number(sec) : 0);
    const mins = Math.floor(s / 60);
    const rem = s - mins * 60;
    const whole = Math.floor(rem);
    const hundredths = Math.floor((rem - whole) * 100 + 0.0001);
    return (
      String(mins).padStart(2, '0') +
      ':' +
      String(whole).padStart(2, '0') +
      '.' +
      String(Math.min(99, hundredths)).padStart(2, '0')
    );
  }

  function parseReviewRoute(pathname, search) {
    let pid = '';
    let wid = '';
    const path = String(pathname || '').replace(/\/+$/, '');
    const m = path.match(/^\/review\/([^/]+)\/([^/]+)$/);
    if (m) {
      pid = decodeURIComponent(m[1]);
      wid = decodeURIComponent(m[2]);
    }
    try {
      const qs = new URLSearchParams(search || '');
      if (!pid) pid = qs.get('project') || qs.get('pid') || '';
      if (!wid) wid = qs.get('work') || qs.get('wid') || '';
    } catch (_) {
      // ignore malformed query strings
    }
    return { pid: pid.trim(), wid: wid.trim() };
  }

  function buildClipMap(work) {
    const tl = work && Array.isArray(work.timeline) ? work.timeline : [];
    const mapped = [];
    let cursor = 0;
    for (let idx = 0; idx < tl.length; idx += 1) {
      const clip = tl[idx];
      if (!clip || typeof clip !== 'object') continue;
      const srcStart = isFiniteNum(clip.start) ? Number(clip.start) : 0;
      const srcEnd = isFiniteNum(clip.end) ? Number(clip.end) : srcStart;
      const rawSpeed = isFiniteNum(clip.speed) ? Number(clip.speed) : 1.0;
      const speed = rawSpeed > 0 ? rawSpeed : 1.0;
      const tlDur = Math.max(0, srcEnd - srcStart) / speed;
      const tlStart = cursor;
      const tlEnd = cursor + tlDur;
      const clipId = String(clip.id || ('clip_' + String(idx + 1).padStart(3, '0')));
      mapped.push({
        clip_index: idx,
        clip_id: clipId,
        origin_clip_id: String(clip._origin_clip_id || clipId),
        asset: clip.asset || null,
        src_start: srcStart,
        src_end: srcEnd,
        speed: speed,
        tl_start: tlStart,
        tl_end: tlEnd,
        raw: clip,
      });
      cursor = tlEnd;
    }
    return { clips: mapped, totalDuration: cursor };
  }

  function resolveContextAtTime(work, t) {
    const ts = Math.max(0, isFiniteNum(t) ? Number(t) : 0);
    const ctx = {
      t: Number(ts.toFixed(4)),
      clip_index: null,
      clip_id: null,
      asset: null,
      source_t: null,
      speed: null,
      caption_phrase: null,
      active_layers: [],
      active_beats: [],
    };
    if (!work || typeof work !== 'object') return ctx;

    const { clips } = buildClipMap(work);
    let activeSeg = null;
    const lastIdx = clips.length - 1;
    for (let i = 0; i < clips.length; i += 1) {
      const seg = clips[i];
      if (i < lastIdx) {
        if (ts >= seg.tl_start - EPS && ts < seg.tl_end - EPS) {
          activeSeg = seg;
          break;
        }
      } else if (ts >= seg.tl_start - EPS && ts <= seg.tl_end + EPS) {
        activeSeg = seg;
        break;
      }
    }

    const activeMacroIds = new Set();
    if (activeSeg) {
      const localT = Math.max(0, ts - activeSeg.tl_start);
      const srcT = Math.min(activeSeg.src_end, Math.max(activeSeg.src_start, activeSeg.src_start + localT * activeSeg.speed));
      ctx.clip_index = activeSeg.clip_index;
      ctx.clip_id = activeSeg.clip_id;
      ctx.asset = activeSeg.asset;
      ctx.source_t = Number(srcT.toFixed(4));
      ctx.speed = Number(activeSeg.speed.toFixed(4));
      if (activeSeg.raw.sourceMacroId) activeMacroIds.add(String(activeSeg.raw.sourceMacroId));
      const cam = activeSeg.raw.camera;
      if (cam && typeof cam === 'object' && cam.sourceMacroId) {
        if (isFiniteNum(cam.at)) {
          const cs = Number(cam.at);
          const ce = cs + (isFiniteNum(cam.hold) ? Number(cam.hold) : Math.max(0.5, activeSeg.tl_end - cs));
          if (ts >= cs - EPS && ts <= ce + EPS) activeMacroIds.add(String(cam.sourceMacroId));
        } else {
          activeMacroIds.add(String(cam.sourceMacroId));
        }
      }
    }

    const cap = work.caption_track;
    if (cap && typeof cap === 'object' && cap.enabled !== false && Array.isArray(cap.phrases)) {
      let chosen = null;
      for (const p of cap.phrases) {
        if (!p || !isFiniteNum(p.start) || !isFiniteNum(p.end)) continue;
        const ps = Number(p.start);
        const pe = Number(p.end);
        if (ts >= ps - EPS && ts <= pe + EPS) {
          if (!chosen || (ts >= ps - EPS && ts < pe - EPS)) {
            chosen = p;
            if (ts >= ps - EPS && ts < pe - EPS) break;
          }
        }
      }
      if (chosen) {
        ctx.caption_phrase = {
          id: chosen.id || null,
          start: Number(chosen.start),
          end: Number(chosen.end),
          text: String(chosen.text || ''),
        };
      }
    }

    const compiledBeatWindows = {};
    const layers = Array.isArray(work.layers) ? work.layers : [];
    for (const l of layers) {
      if (!l || typeof l !== 'object' || l.enabled === false) continue;
      if (!isFiniteNum(l.start) || !isFiniteNum(l.end)) continue;
      const ls = Number(l.start);
      const le = Number(l.end);
      if (l.sourceMacroId) {
        const key = String(l.sourceMacroId);
        const prev = compiledBeatWindows[key];
        compiledBeatWindows[key] = prev ? [Math.min(prev[0], ls), Math.max(prev[1], le)] : [ls, le];
      }
      if (ts >= ls - EPS && ts <= le + EPS) {
        if (l.sourceMacroId) activeMacroIds.add(String(l.sourceMacroId));
        ctx.active_layers.push({
          id: l.id || null,
          type: l.type || 'layer',
          name: String(l.name || l.type || ''),
          sourceMacroId: l.sourceMacroId || null,
          start: ls,
          end: le,
        });
      }
    }

    const v2Clips = Array.isArray(work.v2_clips) ? work.v2_clips : [];
    for (const vc of v2Clips) {
      if (!vc || !isFiniteNum(vc.at)) continue;
      const vs = Number(vc.at);
      const vd = isFiniteNum(vc.duration) ? Number(vc.duration) : Math.max(0, Number(vc.end || 0) - Number(vc.start || 0));
      if (vc.sourceMacroId) {
        const key = String(vc.sourceMacroId);
        const prev = compiledBeatWindows[key];
        compiledBeatWindows[key] = prev ? [Math.min(prev[0], vs), Math.max(prev[1], vs + vd)] : [vs, vs + vd];
      }
      if (ts >= vs - EPS && ts <= vs + vd + EPS && vc.sourceMacroId) {
        activeMacroIds.add(String(vc.sourceMacroId));
      }
    }

    const beats = work.edit_spec && Array.isArray(work.edit_spec.beats) ? work.edit_spec.beats : [];
    const seenBeats = new Set();
    for (let i = 0; i < beats.length; i += 1) {
      const b = beats[i];
      if (!b || typeof b !== 'object') continue;
      const bid = String(b.id || ('beat_' + (i + 1)));
      if (seenBeats.has(bid)) continue;
      let bs = null;
      let be = null;
      if (compiledBeatWindows[bid]) {
        bs = compiledBeatWindows[bid][0];
        be = compiledBeatWindows[bid][1];
      } else if (isFiniteNum(b.start) && isFiniteNum(b.end)) {
        bs = Number(b.start);
        be = Number(b.end);
      } else if (isFiniteNum(b.at)) {
        bs = Number(b.at);
        const dur = isFiniteNum(b.duration) ? Number(b.duration) : (b.macro === 'camera_punch_in' && isFiniteNum(b.hold) ? Number(b.hold) : 2.5);
        be = bs + dur;
      } else if (b.at_clip) {
        const seg = clips.find((c) => c.clip_id === b.at_clip || c.origin_clip_id === b.at_clip);
        if (seg) {
          bs = seg.tl_start + (isFiniteNum(b.offset) ? Number(b.offset) : 0);
          be = isFiniteNum(b.duration) ? bs + Number(b.duration) : seg.tl_end;
        }
      }
      const hitMacro = activeMacroIds.has(bid);
      const hitTime = bs !== null && be !== null && ts >= bs - EPS && ts <= be + EPS;
      if (hitMacro || hitTime) {
        seenBeats.add(bid);
        ctx.active_beats.push({
          id: bid,
          macro: b.macro || 'beat',
          at: bs,
          duration: bs !== null && be !== null ? Number(Math.max(0, be - bs).toFixed(4)) : null,
          summary: String(b.headline || b.title || b.text || b.quote || b.label || b.macro || ''),
        });
      }
    }

    return ctx;
  }

  function extractBeatWindows(work) {
    if (!work || typeof work !== 'object') return [];
    const out = [];
    const seen = new Set();
    const layers = Array.isArray(work.layers) ? work.layers : [];
    for (const l of layers) {
      if (!l || l.enabled === false || !isFiniteNum(l.start) || !isFiniteNum(l.end)) continue;
      if (l.type === 'text' && !l.sourceMacroId) continue;
      const key = l.sourceMacroId || l.id;
      if (seen.has(key)) continue;
      seen.add(key);
      out.push({
        id: key,
        label: String(l.name || l.type || 'Beat'),
        start: Number(l.start),
        end: Number(l.end),
      });
    }
    const beats = work.edit_spec && Array.isArray(work.edit_spec.beats) ? work.edit_spec.beats : [];
    for (let i = 0; i < beats.length; i += 1) {
      const b = beats[i];
      if (!b) continue;
      const bid = String(b.id || ('beat_' + (i + 1)));
      if (seen.has(bid)) continue;
      if (isFiniteNum(b.at)) {
        const s = Number(b.at);
        const d = isFiniteNum(b.duration) ? Number(b.duration) : 2.0;
        seen.add(bid);
        out.push({ id: bid, label: String(b.macro || bid), start: s, end: s + d });
      }
    }
    return out;
  }

  const exportedApi = {
    FRAME_STEP,
    BIG_STEP,
    CATEGORY_META,
    formatTimecode,
    parseReviewRoute,
    buildClipMap,
    resolveContextAtTime,
    extractBeatWindows,
  };

  if (typeof module !== 'undefined' && module.exports) {
    module.exports = exportedApi;
  }
  if (typeof window !== 'undefined') {
    window.SadeqReviewHelpers = exportedApi;
  }
  if (typeof document === 'undefined') {
    return;
  }

  // --- Browser Controller ---
  const SVG_NS = 'http://www.w3.org/2000/svg';
  const $ = (id) => document.getElementById(id);

  const els = {
    loadingBanner: $('loadingBanner'),
    loadingText: $('loadingText'),
    syncIndicator: $('syncIndicator'),
    syncText: $('syncText'),
    workTitle: $('workTitle'),
    projectBadge: $('projectBadge'),
    stylePackBadge: $('stylePackBadge'),
    approvalBadge: $('approvalBadge'),
    studioStorageBadge: $('reviewStudioStorageBadge'),
    studioStorageText: $('reviewStudioStorageText'),
    headerFileSizeBadge: $('reviewHeaderFileSizeBadge'),
    headerFileSizeText: $('reviewHeaderFileSizeText'),
    openSourceChatBtn: $('openSourceChatBtn'),
    openSourceChatLabel: $('openSourceChatLabel'),
    downloadMp4Btn: $('downloadMp4Btn'),
    openTimelineBtn: $('openTimelineBtn'),

    driveTargetPill: $('driveTargetPill'),
    driveTargetText: $('driveTargetText'),
    localSizePill: $('localSizePill'),
    approveBtn: $('approveBtn'),
    approveBtnLabel: $('approveBtnLabel'),
    rejectBtn: $('rejectBtn'),
    rejectBtnLabel: $('rejectBtnLabel'),
    archiveDriveBtn: $('archiveDriveBtn'),
    archiveDriveLabel: $('archiveDriveLabel'),
    fastDeleteBtn: $('fastDeleteBtn'),
    fastDeleteLabel: $('fastDeleteLabel'),

    copyPromptBtn: $('copyPromptBtn'),
    openCountBadge: $('openCountBadge'),
    queueSendBtn: $('queueSendBtn'),

    voiceRecordBtn: $('voiceRecordBtn'),
    voiceRecordLabel: $('voiceRecordLabel'),
    voiceReviewHint: $('voiceReviewHint'),
    voiceRecTimer: $('voiceRecTimer'),
    voiceDraftWrap: $('voiceDraftWrap'),
    voiceDraftTitle: $('voiceDraftTitle'),
    voiceDraftList: $('voiceDraftList'),
    voiceAcceptSendBtn: $('voiceAcceptSendBtn'),
    voiceRedoBtn: $('voiceRedoBtn'),
    voiceDiscardBtn: $('voiceDiscardBtn'),

    liveJobBanner: $('liveJobBanner'),
    liveJobText: $('liveJobText'),
    errorBanner: $('errorBanner'),
    errorText: $('errorText'),
    retryLoadBtn: $('retryLoadBtn'),

    versionPills: $('versionPills'),
    versionSelect: $('versionSelect'),
    exportMetaLabel: $('exportMetaLabel'),
    compareToggleBtn: $('compareToggleBtn'),
    compareControls: $('compareControls'),
    compareBeforeSelect: $('compareBeforeSelect'),
    compareAfterSelect: $('compareAfterSelect'),

    videoStage: $('videoStage'),
    singlePlayerWrap: $('singlePlayerWrap'),
    frameViewport: $('frameViewport'),
    reviewVideo: $('reviewVideo'),
    pinOverlay: $('pinOverlay'),
    activeNotePins: $('activeNotePins'),
    draftPinMarker: $('draftPinMarker'),
    draftPinLabel: $('draftPinLabel'),
    compareWrap: $('compareWrap'),
    compareBeforeLabel: $('compareBeforeLabel'),
    compareAfterLabel: $('compareAfterLabel'),
    compareBeforeVideo: $('compareBeforeVideo'),
    compareAfterVideo: $('compareAfterVideo'),
    noExportState: $('noExportState'),
    emptyOpenTimelineBtn: $('emptyOpenTimelineBtn'),

    timecodeReadout: $('timecodeReadout'),
    frameReadout: $('frameReadout'),
    timelineRail: $('timelineRail'),
    railClips: $('railClips'),
    railBeats: $('railBeats'),
    railProgress: $('railProgress'),
    railNotePins: $('railNotePins'),
    railPlayhead: $('railPlayhead'),
    railTooltip: $('railTooltip'),

    playBtn: $('playBtn'),
    stepBackSecBtn: $('stepBackSecBtn'),
    stepBackFrameBtn: $('stepBackFrameBtn'),
    stepFwdFrameBtn: $('stepFwdFrameBtn'),
    stepFwdSecBtn: $('stepFwdSecBtn'),
    dropNoteBtn: $('dropNoteBtn'),
    speedSelect: $('speedSelect'),
    muteBtn: $('muteBtn'),

    composerTime: $('composerTime'),
    draftPinChip: $('draftPinChip'),
    draftPinCoords: $('draftPinCoords'),
    clearDraftPinBtn: $('clearDraftPinBtn'),
    draftPinHint: $('draftPinHint'),
    contextPill: $('contextPill'),
    ctxClipBadge: $('ctxClipBadge'),
    contextPillBody: $('contextPillBody'),
    categoryChips: $('categoryChips'),
    useRangeToggle: $('useRangeToggle'),
    rangeInputs: $('rangeInputs'),
    composerEndTime: $('composerEndTime'),
    setEndNowBtn: $('setEndNowBtn'),
    noteForm: $('noteForm'),
    noteText: $('noteText'),
    submitNoteBtn: $('submitNoteBtn'),

    notesFilterTabs: $('notesFilterTabs'),
    tabOpenCount: $('tabOpenCount'),
    tabResolvedCount: $('tabResolvedCount'),
    tabAllCount: $('tabAllCount'),
    notesList: $('notesList'),
    agentPromptPreview: $('agentPromptPreview'),

    resolveDialog: $('resolveDialog'),
    resolveForm: $('resolveForm'),
    resolveNotePreview: $('resolveNotePreview'),
    resolveInput: $('resolveInput'),
    resolveCancelBtn: $('resolveCancelBtn'),
    resolveCloseBtn: $('resolveCloseBtn'),
    toast: $('toast'),
  };

  const state = {
    pid: '',
    wid: '',
    projectName: '',
    workTitle: '',
    stylePack: null,
    exports: [],
    latestExport: null,
    activeVersion: null,
    compareMode: false,
    compareBeforeVersion: null,
    compareAfterVersion: null,
    work: null,
    decision: null,
    workflowStatus: 'needs_review',
    workflowStatusAr: '',
    localSizeBytes: 0,
    localSizeMb: 0,
    exportsSizeBytes: 0,
    exportsSizeMb: 0,
    localMp4Exists: false,
    latestExportSizeBytes: 0,
    latestExportSizeMb: 0,
    studioStorage: null,
    driveTarget: null,
    driveArchive: null,
    isArchived: false,
    review: {
      schema_version: 1,
      project_id: '',
      work_id: '',
      approved: false,
      approved_at: null,
      approved_export: null,
      notes: [],
    },
    agentBrief: {
      open_count: 0,
      total_count: 0,
      approved: false,
      notes_with_context: [],
      prompt_ar: '',
    },
    currentTime: 0,
    duration: 0,
    draftCategory: 'general',
    draftPin: null,
    filter: 'open',
    selectedNoteId: null,
    resolvingNoteId: null,
    lastStatus: null,
    lastContextKey: '',
    toastTimer: null,
    rafId: null,
    pollTimer: null,
    scrubbing: false,
    busy: false,
    confirmDeleteArmed: false,
    confirmDeleteTimer: null,
    voiceRecording: false,
    voiceRecorder: null,
    voiceStream: null,
    voiceChunks: [],
    voiceStartedAt: 0,
    voiceEvents: [],
    voiceTimerId: null,
    voiceDrafts: [],
  };

  function showToast(message, tone) {
    if (!els.toast) return;
    els.toast.textContent = message;
    els.toast.classList.remove('is-error', 'is-success');
    if (tone === true || tone === 'error') els.toast.classList.add('is-error');
    if (tone === 'success') els.toast.classList.add('is-success');
    els.toast.hidden = false;
    if (state.toastTimer) clearTimeout(state.toastTimer);
    state.toastTimer = setTimeout(() => {
      els.toast.hidden = true;
    }, (tone === true || tone === 'error') ? 4200 : 3000);
  }

  function showError(message) {
    if (!els.errorBanner || !els.errorText) return;
    if (!message) {
      els.errorBanner.hidden = true;
      return;
    }
    els.errorText.textContent = message;
    els.errorBanner.hidden = false;
  }

  function setLoading(isLoading, label) {
    if (!els.loadingBanner) return;
    if (label && els.loadingText) els.loadingText.textContent = label;
    els.loadingBanner.hidden = !isLoading;
  }

  function formatMb(mbVal, bytesVal) {
    const mb = isFiniteNum(mbVal)
      ? Number(mbVal)
      : (isFiniteNum(bytesVal) ? Number(bytesVal) / (1024 * 1024) : 0);
    if (mb >= 1024) return (mb / 1024).toFixed(2) + ' GB';
    if (mb >= 100) return Math.round(mb) + ' MB';
    if (mb >= 1) return mb.toFixed(1) + ' MB';
    if (mb > 0) return mb.toFixed(2) + ' MB';
    return '0 MB';
  }

  function apiBase() {
    return '/api/review/' + encodeURIComponent(state.pid) + '/' + encodeURIComponent(state.wid);
  }

  async function apiGet(url) {
    const res = await fetch(url, { credentials: 'same-origin' });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      throw new Error(data.error || ('تعذّر تحميل البيانات (' + res.status + ')'));
    }
    return data;
  }

  async function apiPost(url, payload) {
    const res = await fetch(url, {
      method: 'POST',
      credentials: 'same-origin',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      throw new Error(data.error || ('تعذّر تنفيذ الطلب (' + res.status + ')'));
    }
    return data;
  }

  function primaryVideo() {
    return state.compareMode ? els.compareAfterVideo : els.reviewVideo;
  }

  function getExportByVersion(version) {
    return state.exports.find((e) => e && e.version === version) || null;
  }

  function getActiveExport() {
    return getExportByVersion(state.activeVersion) || state.latestExport || state.exports[state.exports.length - 1] || null;
  }

  function effectiveDuration() {
    const vid = primaryVideo();
    if (vid && Number.isFinite(vid.duration) && vid.duration > 0) {
      return vid.duration;
    }
    if (state.duration > 0) return state.duration;
    const { totalDuration } = buildClipMap(state.work);
    return totalDuration > 0 ? totalDuration : 0;
  }

  function formatExportDate(raw) {
    if (!raw) return '';
    try {
      const d = typeof raw === 'number' ? new Date(raw > 1e12 ? raw : raw * 1000) : new Date(raw);
      if (Number.isNaN(d.getTime())) return String(raw);
      return d.toLocaleString('ar-IQ', { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' });
    } catch (_) {
      return String(raw);
    }
  }

  function updateTimelineLinkUrls() {
    const url = '/?project=' + encodeURIComponent(state.pid) + '&work=' + encodeURIComponent(state.wid);
    if (els.openTimelineBtn) els.openTimelineBtn.href = url;
    if (els.emptyOpenTimelineBtn) els.emptyOpenTimelineBtn.href = url;
  }

  function updateDownloadLinks() {
    const exp = getActiveExport();
    if (!els.downloadMp4Btn) return;
    if (exp && exp.url) {
      els.downloadMp4Btn.href = exp.url;
      const safeTitle = (state.workTitle || state.wid || 'sadeq-video').replace(/[^\w\u0600-\u06FF-]+/g, '-').slice(0, 60);
      els.downloadMp4Btn.setAttribute('download', safeTitle + '-' + exp.version + '.mp4');
      els.downloadMp4Btn.setAttribute('aria-disabled', 'false');
    } else {
      els.downloadMp4Btn.href = '#';
      els.downloadMp4Btn.removeAttribute('download');
      els.downloadMp4Btn.setAttribute('aria-disabled', 'true');
    }
  }

  function setMuteIcon(muted) {
    if (!els.muteBtn) return;
    els.muteBtn.textContent = '';
    const svg = document.createElementNS(SVG_NS, 'svg');
    svg.setAttribute('class', 'ico');
    svg.setAttribute('viewBox', '0 0 24 24');
    svg.setAttribute('fill', 'none');
    svg.setAttribute('stroke', 'currentColor');
    svg.setAttribute('stroke-width', '1.8');
    svg.setAttribute('stroke-linecap', 'round');
    svg.setAttribute('stroke-linejoin', 'round');
    svg.setAttribute('aria-hidden', 'true');

    const poly = document.createElementNS(SVG_NS, 'polygon');
    poly.setAttribute('points', '11 5 6 9 2 9 2 15 6 15 11 19 11 5');
    svg.appendChild(poly);

    const lines = muted ? ['m22 9-6 6', 'm16 9 6 6'] : ['M15.54 8.46a5 5 0 0 1 0 7.07'];
    lines.forEach((d) => {
      const p = document.createElementNS(SVG_NS, 'path');
      p.setAttribute('d', d);
      svg.appendChild(p);
    });
    els.muteBtn.appendChild(svg);
  }

  function renderHeaderAndDecisionStrip() {
    document.title = (state.workTitle ? state.workTitle + ' · ' : '') + 'مراجعة الفيديو • Sadeq Studio';
    if (els.workTitle) els.workTitle.textContent = state.workTitle || state.wid || 'مراجعة الفيديو';
    if (els.projectBadge) {
      els.projectBadge.textContent = state.projectName || '';
      els.projectBadge.hidden = !state.projectName;
    }
    if (els.stylePackBadge) {
      els.stylePackBadge.textContent = state.stylePack ? ('ستايل: ' + state.stylePack) : '';
      els.stylePackBadge.hidden = !state.stylePack;
    }

    const decision = state.decision || (state.review && state.review.decision) || (state.review && state.review.approved ? 'approved' : null);
    const isApproved = decision === 'approved' || Boolean(state.review && state.review.approved);
    const isRejected = decision === 'rejected';
    const isArchived = Boolean(state.isArchived || (state.driveArchive && state.driveArchive.archived));
    const localCleaned = Boolean(state.driveArchive && state.driveArchive.local_cleaned);

    if (els.approvalBadge) {
      els.approvalBadge.dataset.approved = isApproved ? 'true' : 'false';
      els.approvalBadge.dataset.decision = isApproved ? 'approved' : (isRejected ? 'rejected' : 'pending');
      if (isApproved) {
        els.approvalBadge.textContent = '✓ موافق عليه' + (isArchived ? ' · مؤرشف' : '');
      } else if (isRejected) {
        els.approvalBadge.textContent = '✕ مرفوض';
      } else {
        els.approvalBadge.textContent = state.workflowStatusAr || 'بانتظار المراجعة';
      }
    }

    if (els.openSourceChatBtn) {
      const sc = state.review && state.review.source_chat;
      if (sc && sc.url) {
        els.openSourceChatBtn.href = sc.url;
        els.openSourceChatBtn.hidden = false;
        if (els.openSourceChatLabel) els.openSourceChatLabel.textContent = sc.label || 'المحادثة';
      } else {
        els.openSourceChatBtn.hidden = true;
      }
    }

    if (els.approveBtn) {
      els.approveBtn.setAttribute('aria-pressed', isApproved ? 'true' : 'false');
    }
    if (els.approveBtnLabel) {
      els.approveBtnLabel.textContent = isApproved ? 'تمت الموافقة' : 'موافقة';
    }

    if (els.rejectBtn) {
      els.rejectBtn.setAttribute('aria-pressed', isRejected ? 'true' : 'false');
    }
    if (els.rejectBtnLabel) {
      els.rejectBtnLabel.textContent = isRejected ? 'مرفوض' : 'رفض';
    }

    // Drive Target Pill & Local Size Pill
    if (els.driveTargetPill && els.driveTargetText) {
      els.driveTargetPill.classList.remove('is-hub', 'is-archived');
      if (isArchived) {
        const archLbl = (state.driveArchive && (state.driveArchive.short_label || state.driveArchive.folder_label))
          || (state.driveTarget && (state.driveTarget.short_label || state.driveTarget.label))
          || 'Google Drive';
        els.driveTargetPill.classList.add('is-archived');
        els.driveTargetText.textContent = 'مؤرشف ✓ · ' + archLbl;
        els.driveTargetPill.title = (state.driveArchive && state.driveArchive.relative_path) || archLbl;
      } else if (state.driveTarget) {
        if (state.driveTarget.is_existing_hub) els.driveTargetPill.classList.add('is-hub');
        const destLbl = state.driveTarget.short_label || state.driveTarget.label || 'Sadeq Studio';
        els.driveTargetText.textContent = 'Drive: ' + destLbl;
        els.driveTargetPill.title = 'وجهة الأرشفة: ' + (state.driveTarget.relative_path || destLbl);
      } else {
        els.driveTargetText.textContent = 'Drive: Sadeq Studio';
      }
    }

    if (els.studioStorageText && state.studioStorage) {
      const sb = Number(state.studioStorage.studio_data_bytes);
      const sLabel = Number.isFinite(sb) && sb >= 0
        ? formatMb(sb / (1024 * 1024), sb)
        : (isFiniteNum(state.studioStorage.studio_data_gb) ? Number(state.studioStorage.studio_data_gb).toFixed(2) + ' GB' : '—');
      els.studioStorageText.textContent = 'مساحة Studio: ' + sLabel;
      if (els.studioStorageBadge) {
        const expGb = Number(state.studioStorage.exports_gb || 0);
        const cacheMb = Number(state.studioStorage.cache_and_assets_mb || 0);
        els.studioStorageBadge.title = 'إجمالي مساحة Sadeq Studio: ' + sLabel + ' · التصديرات: ' + expGb.toFixed(2) + ' GB · الكاش والمكتبات: ' + cacheMb.toFixed(1) + ' MB · اضغط لفتح مكتبة التنظيف';
      }
    }

    if (els.headerFileSizeBadge && els.headerFileSizeText) {
      const activeExp = getActiveExport();
      const activeExpBytes = activeExp && isFiniteNum(activeExp.size_bytes) ? Number(activeExp.size_bytes) : 0;
      const activeExpMb = activeExp && isFiniteNum(activeExp.size_mb) ? Number(activeExp.size_mb) : 0;
      const expCleaned = Boolean(activeExp && activeExp.local_cleaned && !activeExp.local_exists);
      els.headerFileSizeBadge.classList.remove('is-cleaned');
      if ((expCleaned || (localCleaned && Number(state.exportsSizeBytes || 0) === 0)) && activeExpBytes === 0) {
        els.headerFileSizeBadge.classList.add('is-cleaned');
        els.headerFileSizeText.textContent = 'حجم الملف: منظّف محلياً ✓';
        els.headerFileSizeBadge.title = 'النسخة المحلية منظّفة ومحفوظة بأمان على Google Drive';
      } else if (activeExpBytes > 0 || activeExpMb > 0) {
        const szStr = formatMb(activeExpMb, activeExpBytes);
        els.headerFileSizeText.textContent = 'حجم الملف: ' + szStr;
        els.headerFileSizeBadge.title = 'حجم ملف النسخة المعروضة (' + (activeExp ? activeExp.version : '') + '): ' + szStr;
      } else if (state.latestExportSizeBytes > 0 || state.exportsSizeBytes > 0 || state.localSizeBytes > 0) {
        const fb = state.latestExportSizeBytes > 0 ? state.latestExportSizeBytes : (state.exportsSizeBytes > 0 ? state.exportsSizeBytes : state.localSizeBytes);
        const szStr = formatMb(fb / (1024 * 1024), fb);
        els.headerFileSizeText.textContent = 'حجم الملف: ' + szStr;
        els.headerFileSizeBadge.title = 'حجم ملفات الفيديو المحلية: ' + szStr;
      } else {
        els.headerFileSizeText.textContent = 'حجم الملف: بدون تصدير';
        els.headerFileSizeBadge.title = 'لم يُصدَّر ملف MP4 لهذا الفيديو بعد';
      }
    }

    if (els.localSizePill) {
      els.localSizePill.classList.remove('is-cleaned');
      if (localCleaned && Number(state.exportsSizeBytes || 0) === 0) {
        els.localSizePill.hidden = false;
        els.localSizePill.dir = 'rtl';
        els.localSizePill.classList.add('is-cleaned');
        els.localSizePill.textContent = '✓ تم تنظيف المحلي';
      } else if (state.exportsSizeBytes > 0 || state.localSizeBytes > 0) {
        els.localSizePill.hidden = false;
        els.localSizePill.dir = 'ltr';
        const mb = state.exportsSizeBytes > 0 ? state.exportsSizeMb : state.localSizeMb;
        const b = state.exportsSizeBytes > 0 ? state.exportsSizeBytes : state.localSizeBytes;
        els.localSizePill.textContent = formatMb(mb, b);
        els.localSizePill.title = 'إجمالي حجم التصدير المحلي لهذا العمل';
      } else {
        els.localSizePill.hidden = true;
      }
    }

    if (els.archiveDriveBtn && els.archiveDriveLabel) {
      const hasExport = state.exports.length > 0 || state.localMp4Exists;
      els.archiveDriveBtn.classList.toggle('is-archived', isArchived && localCleaned);
      if (isArchived && localCleaned) {
        els.archiveDriveBtn.disabled = true;
        els.archiveDriveLabel.textContent = 'مؤرشف وتم تنظيف الذاكرة ✓';
      } else {
        els.archiveDriveBtn.disabled = !hasExport;
        els.archiveDriveLabel.textContent = isArchived
          ? 'تنظيف النسخة المحلية'
          : 'أرشفة للدرايف وتنظيف الذاكرة';
      }
    }

    const notes = Array.isArray(state.review && state.review.notes) ? state.review.notes : [];
    const openCount = notes.filter((n) => n && n.status !== 'resolved').length;
    if (els.openCountBadge) els.openCountBadge.textContent = String(openCount);
    updateDownloadLinks();
    updateTimelineLinkUrls();
  }

  function renderVersionBar() {
    const exportsList = state.exports;
    const latestVer = (state.latestExport && state.latestExport.version) || (exportsList.length ? exportsList[exportsList.length - 1].version : null);

    if (els.versionPills) {
      els.versionPills.textContent = '';
      if (!exportsList.length) {
        const emptySpan = document.createElement('span');
        emptySpan.className = 'muted-meta';
        emptySpan.textContent = 'لا توجد تصديرات بعد';
        els.versionPills.appendChild(emptySpan);
      } else {
        exportsList.forEach((exp, idx) => {
          const btn = document.createElement('button');
          btn.type = 'button';
          btn.className = 'version-pill' + (exp.version === state.activeVersion ? ' active' : '');
          btn.setAttribute('role', 'tab');
          btn.setAttribute('aria-selected', exp.version === state.activeVersion ? 'true' : 'false');
          btn.dataset.version = exp.version;

          const label = document.createElement('span');
          label.textContent = 'v' + (idx + 1);
          btn.appendChild(label);

          if (exp.version === latestVer) {
            const tag = document.createElement('span');
            tag.className = 'ver-latest';
            tag.textContent = 'الأحدث';
            btn.appendChild(tag);
          }

          btn.title = exp.version + (exp.renderer ? ' · ' + exp.renderer : '');
          btn.addEventListener('click', () => selectVersion(exp.version));
          els.versionPills.appendChild(btn);
        });
      }
    }

    if (els.versionSelect) {
      els.versionSelect.textContent = '';
      exportsList.forEach((exp, idx) => {
        const opt = document.createElement('option');
        opt.value = exp.version;
        opt.textContent = 'v' + (idx + 1) + ' — ' + exp.version;
        if (exp.version === state.activeVersion) opt.selected = true;
        els.versionSelect.appendChild(opt);
      });
      els.versionSelect.hidden = exportsList.length <= 5;
    }

    const active = getActiveExport();
    if (els.exportMetaLabel) {
      if (active) {
        const parts = [active.version];
        if (active.renderer) parts.push(active.renderer);
        if (active.size_mb > 0) parts.push(formatMb(active.size_mb, active.size_bytes));
        if (active.created_at) parts.push(formatExportDate(active.created_at));
        els.exportMetaLabel.textContent = parts.join(' · ');
      } else {
        els.exportMetaLabel.textContent = '';
      }
    }

    const canCompare = exportsList.length >= 2;
    if (els.compareToggleBtn) {
      els.compareToggleBtn.disabled = !canCompare;
      els.compareToggleBtn.setAttribute('aria-pressed', state.compareMode ? 'true' : 'false');
      if (!canCompare && state.compareMode) {
        state.compareMode = false;
      }
    }

    if (els.compareBeforeSelect && els.compareAfterSelect) {
      els.compareBeforeSelect.textContent = '';
      els.compareAfterSelect.textContent = '';
      exportsList.forEach((exp, idx) => {
        const text = 'v' + (idx + 1) + ' (' + exp.version + ')';
        const o1 = document.createElement('option');
        o1.value = exp.version;
        o1.textContent = text;
        if (exp.version === state.compareBeforeVersion) o1.selected = true;
        els.compareBeforeSelect.appendChild(o1);

        const o2 = document.createElement('option');
        o2.value = exp.version;
        o2.textContent = text;
        if (exp.version === state.compareAfterVersion) o2.selected = true;
        els.compareAfterSelect.appendChild(o2);
      });
    }
  }

  function applyAspectRatio() {
    const ratio = (state.work && state.work.ratio === '16:9') ? '16:9' : '9:16';
    if (els.videoStage) els.videoStage.dataset.ratio = ratio;
    if (els.frameViewport) els.frameViewport.dataset.ratio = ratio;
  }

  function loadVideoSourcePreserveTime(videoEl, url, targetTime) {
    if (!videoEl || !url) return;
    const currentSrc = videoEl.getAttribute('data-src-url') || '';
    if (currentSrc === url) return;
    const wasPlaying = !videoEl.paused;
    videoEl.setAttribute('data-src-url', url);
    videoEl.src = url;
    videoEl.load();
    const onMeta = () => {
      videoEl.removeEventListener('loadedmetadata', onMeta);
      const dur = Number.isFinite(videoEl.duration) ? videoEl.duration : 0;
      if (videoEl === els.reviewVideo && videoEl.videoWidth > 0 && videoEl.videoHeight > 0 && els.frameViewport) {
        els.frameViewport.style.aspectRatio = videoEl.videoWidth + ' / ' + videoEl.videoHeight;
      }
      if (dur > 0) {
        state.duration = dur;
        const clamped = Math.min(dur, Math.max(0, targetTime || 0));
        try { videoEl.currentTime = clamped; } catch (_) {}
      }
      renderRailTracks();
      syncTimeUi(videoEl.currentTime || 0);
      if (wasPlaying) {
        videoEl.play().catch(() => {});
      }
    };
    videoEl.addEventListener('loadedmetadata', onMeta);
  }

  function renderPlayerStage() {
    applyAspectRatio();
    const hasExports = state.exports.length > 0;
    if (els.noExportState) els.noExportState.hidden = hasExports;
    if (els.singlePlayerWrap) els.singlePlayerWrap.hidden = !hasExports || state.compareMode;
    if (els.compareWrap) els.compareWrap.hidden = !hasExports || !state.compareMode;
    if (els.compareControls) els.compareControls.hidden = !hasExports || !state.compareMode;

    if (!hasExports) {
      const { totalDuration } = buildClipMap(state.work);
      state.duration = totalDuration;
      renderRailTracks();
      syncTimeUi(state.currentTime);
      return;
    }

    if (state.compareMode) {
      pauseAll();
      const beforeExp = getExportByVersion(state.compareBeforeVersion) || state.exports[Math.max(0, state.exports.length - 2)];
      const afterExp = getExportByVersion(state.compareAfterVersion) || state.exports[state.exports.length - 1];
      if (beforeExp) {
        if (els.compareBeforeLabel) els.compareBeforeLabel.textContent = beforeExp.version;
        loadVideoSourcePreserveTime(els.compareBeforeVideo, beforeExp.url, state.currentTime);
      }
      if (afterExp) {
        if (els.compareAfterLabel) els.compareAfterLabel.textContent = afterExp.version;
        loadVideoSourcePreserveTime(els.compareAfterVideo, afterExp.url, state.currentTime);
      }
    } else {
      const active = getActiveExport();
      if (active && active.url) {
        loadVideoSourcePreserveTime(els.reviewVideo, active.url, state.currentTime);
      }
    }
  }

  function selectVersion(version) {
    if (!version || version === state.activeVersion) return;
    const savedT = state.currentTime;
    state.activeVersion = version;
    renderHeaderAndDecisionStrip();
    renderVersionBar();
    updateDownloadLinks();
    if (!state.compareMode) {
      const exp = getExportByVersion(version);
      if (exp && exp.url) {
        loadVideoSourcePreserveTime(els.reviewVideo, exp.url, savedT);
      }
    }
  }

  function toggleCompareMode() {
    if (state.exports.length < 2) return;
    pauseAll();
    state.compareMode = !state.compareMode;
    if (state.compareMode) {
      if (!state.compareBeforeVersion || !getExportByVersion(state.compareBeforeVersion)) {
        state.compareBeforeVersion = state.exports[state.exports.length - 2].version;
      }
      if (!state.compareAfterVersion || !getExportByVersion(state.compareAfterVersion)) {
        state.compareAfterVersion = state.exports[state.exports.length - 1].version;
      }
    }
    renderVersionBar();
    renderPlayerStage();
  }

  function pauseAll() {
    [els.reviewVideo, els.compareBeforeVideo, els.compareAfterVideo].forEach((v) => {
      if (v && !v.paused) {
        try { v.pause(); } catch (_) {}
      }
    });
    updatePlayButtonUi();
  }

  function togglePlay() {
    const vid = primaryVideo();
    if (!vid || !vid.src) return;
    if (vid.paused) {
      const speed = Number(els.speedSelect ? els.speedSelect.value : 1) || 1;
      vid.playbackRate = speed;
      if (state.compareMode && els.compareBeforeVideo) {
        els.compareBeforeVideo.playbackRate = speed;
        try { els.compareBeforeVideo.currentTime = vid.currentTime; } catch (_) {}
        els.compareBeforeVideo.play().catch(() => {});
      }
      vid.play().catch(() => {});
    } else {
      pauseAll();
    }
    updatePlayButtonUi();
  }

  function updatePlayButtonUi() {
    const vid = primaryVideo();
    const playing = Boolean(vid && !vid.paused && !vid.ended);
    if (els.playBtn) {
      els.playBtn.textContent = playing ? '❚❚' : '▶';
      els.playBtn.setAttribute('aria-label', playing ? 'إيقاف مؤقت' : 'تشغيل');
    }
    if (els.frameViewport) {
      els.frameViewport.classList.toggle('is-playing', playing);
    }
    if (playing && !state.rafId) {
      const tick = () => {
        const curVid = primaryVideo();
        if (!curVid || curVid.paused || curVid.ended) {
          state.rafId = null;
          updatePlayButtonUi();
          return;
        }
        if (state.compareMode && els.compareBeforeVideo) {
          if (Math.abs(els.compareBeforeVideo.currentTime - curVid.currentTime) > 0.08) {
            try { els.compareBeforeVideo.currentTime = curVid.currentTime; } catch (_) {}
          }
        }
        syncTimeUi(curVid.currentTime);
        state.rafId = requestAnimationFrame(tick);
      };
      state.rafId = requestAnimationFrame(tick);
    } else if (!playing && state.rafId) {
      cancelAnimationFrame(state.rafId);
      state.rafId = null;
    }
  }

  function seekTo(seconds, shouldPause) {
    const dur = effectiveDuration();
    const clamped = dur > 0 ? Math.min(dur, Math.max(0, Number(seconds) || 0)) : Math.max(0, Number(seconds) || 0);
    if (shouldPause) pauseAll();
    const targets = state.compareMode ? [els.compareAfterVideo, els.compareBeforeVideo] : [els.reviewVideo];
    targets.forEach((v) => {
      if (v && v.src && v.readyState >= 1) {
        try { v.currentTime = clamped; } catch (_) {}
      }
    });
    syncTimeUi(clamped);
  }

  function stepBy(deltaSec) {
    pauseAll();
    seekTo(state.currentTime + deltaSec, true);
  }

  function renderRailTracks() {
    const dur = effectiveDuration();
    if (els.railClips) {
      els.railClips.textContent = '';
      if (dur > 0 && state.work) {
        const { clips } = buildClipMap(state.work);
        for (let i = 1; i < clips.length; i += 1) {
          const pct = (clips[i].tl_start / dur) * 100;
          if (pct <= 0 || pct >= 100) continue;
          const div = document.createElement('span');
          div.className = 'rail-clip-divider';
          div.style.left = pct.toFixed(3) + '%';
          els.railClips.appendChild(div);
        }
      }
    }
    if (els.railBeats) {
      els.railBeats.textContent = '';
      if (dur > 0 && state.work) {
        const beats = extractBeatWindows(state.work);
        beats.forEach((b) => {
          const left = Math.max(0, Math.min(100, (b.start / dur) * 100));
          const width = Math.max(0.8, Math.min(100 - left, ((b.end - b.start) / dur) * 100));
          const span = document.createElement('span');
          span.className = 'rail-beat-span';
          span.style.left = left.toFixed(3) + '%';
          span.style.width = width.toFixed(3) + '%';
          span.title = b.label + ' (' + formatTimecode(b.start) + ')';
          els.railBeats.appendChild(span);
        });
      }
    }
    renderRailPins();
  }

  function renderRailPins() {
    if (!els.railNotePins) return;
    els.railNotePins.textContent = '';
    const dur = effectiveDuration();
    const notes = Array.isArray(state.review && state.review.notes) ? state.review.notes : [];
    if (!notes.length || dur <= 0) return;

    notes.forEach((note) => {
      const pct = Math.max(0.5, Math.min(99.5, (Number(note.t || 0) / dur) * 100));
      const cat = CATEGORY_META[note.category] || CATEGORY_META.general;
      const pin = document.createElement('button');
      pin.type = 'button';
      pin.className = 'rail-pin' +
        (note.status === 'resolved' ? ' resolved' : '') +
        (note.id === state.selectedNoteId ? ' active' : '');
      pin.style.left = pct.toFixed(3) + '%';
      pin.style.setProperty('--pin-color', cat.color);
      pin.title = '[' + formatTimecode(note.t) + '] ' + cat.label + ': ' + note.text;
      pin.setAttribute('aria-label', 'انتقال إلى ملاحظة ' + formatTimecode(note.t));
      pin.addEventListener('pointerdown', (e) => e.stopPropagation());
      pin.addEventListener('click', (e) => {
        e.stopPropagation();
        selectNote(note.id, true);
      });
      els.railNotePins.appendChild(pin);
    });
  }

  function renderVideoNotePins(currentT) {
    if (!els.activeNotePins) return;
    els.activeNotePins.textContent = '';
    const notes = Array.isArray(state.review && state.review.notes) ? state.review.notes : [];
    notes.forEach((note) => {
      if (!isFiniteNum(note.x) || !isFiniteNum(note.y)) return;
      const isSelected = note.id === state.selectedNoteId;
      const isNear = Math.abs(Number(note.t || 0) - currentT) <= 0.65 ||
        (isFiniteNum(note.end_t) && currentT >= Number(note.t) - 0.15 && currentT <= Number(note.end_t) + 0.15);
      if (!isSelected && !isNear) return;

      const cat = CATEGORY_META[note.category] || CATEGORY_META.general;
      const marker = document.createElement('div');
      marker.className = 'target-pin note-pin' +
        (isSelected ? ' is-selected' : '') +
        (note.status === 'resolved' ? ' is-resolved' : '');
      marker.style.left = Number(note.x).toFixed(2) + '%';
      marker.style.top = Number(note.y).toFixed(2) + '%';
      marker.style.setProperty('--pin-color', cat.color);
      marker.title = note.text;

      const ring = document.createElement('span');
      ring.className = 'pin-ring';
      const core = document.createElement('span');
      core.className = 'pin-core';
      const tag = document.createElement('span');
      tag.className = 'pin-tag';
      tag.textContent = note.text.slice(0, 28) + (note.text.length > 28 ? '…' : '');

      marker.appendChild(ring);
      marker.appendChild(core);
      marker.appendChild(tag);
      marker.addEventListener('click', (e) => {
        e.stopPropagation();
        selectNote(note.id, false);
      });
      els.activeNotePins.appendChild(marker);
    });
  }

  function renderContextPill(t) {
    const ctx = resolveContextAtTime(state.work, t);
    const key = JSON.stringify([
      ctx.clip_index,
      ctx.clip_id,
      ctx.caption_phrase ? ctx.caption_phrase.id : null,
      ctx.active_beats.map((b) => b.id),
      ctx.active_layers.map((l) => l.id),
    ]);

    if (els.ctxClipBadge) {
      if (ctx.clip_id !== null) {
        const srcText = ctx.source_t !== null ? (' · src ' + ctx.source_t.toFixed(2) + 's') : '';
        els.ctxClipBadge.textContent = 'مقطع #' + (ctx.clip_index + 1) + ' (' + ctx.clip_id + srcText + ')';
      } else {
        els.ctxClipBadge.textContent = '';
      }
    }

    if (key === state.lastContextKey) return;
    state.lastContextKey = key;

    if (!els.contextPillBody) return;
    els.contextPillBody.textContent = '';

    const items = [];
    ctx.active_beats.forEach((b) => {
      items.push({
        cls: 'ctx-badge is-beat',
        text: 'Beat: ' + b.macro + (b.summary && b.summary !== b.macro ? ' — ' + b.summary.slice(0, 32) : ''),
      });
    });
    ctx.active_layers.slice(0, 3).forEach((l) => {
      items.push({
        cls: 'ctx-badge is-layer',
        text: 'طبقة: ' + (l.name || l.type) + ' (' + l.type + ')',
      });
    });
    if (ctx.caption_phrase && ctx.caption_phrase.text) {
      items.push({
        cls: 'ctx-badge is-caption',
        text: 'كابشن: «' + ctx.caption_phrase.text.slice(0, 44) + '»',
      });
    }

    if (!items.length) {
      const span = document.createElement('span');
      span.className = 'ctx-empty';
      span.textContent = ctx.clip_id
        ? ('المقطع النشط فقط (' + ctx.clip_id + ') — ماكو كارت أو كابشن ظاهر عند هاللحظة.')
        : 'حرّك المؤشر على الفيديو حتى يظهر السياق النشط هنا.';
      els.contextPillBody.appendChild(span);
      return;
    }

    items.forEach((item) => {
      const badge = document.createElement('span');
      badge.className = item.cls;
      badge.textContent = item.text;
      els.contextPillBody.appendChild(badge);
    });
  }

  function syncTimeUi(t) {
    const cur = Math.max(0, Number.isFinite(Number(t)) ? Number(t) : 0);
    state.currentTime = cur;
    const dur = effectiveDuration();
    const pct = dur > 0 ? Math.max(0, Math.min(100, (cur / dur) * 100)) : 0;

    if (els.timecodeReadout) {
      els.timecodeReadout.textContent = formatTimecode(cur) + ' / ' + formatTimecode(dur);
    }
    if (els.frameReadout) {
      els.frameReadout.textContent = 'F ' + Math.round(cur / FRAME_STEP);
    }
    if (els.composerTime) {
      els.composerTime.textContent = formatTimecode(cur);
    }
    if (els.railProgress) {
      els.railProgress.style.width = pct.toFixed(3) + '%';
    }
    if (els.railPlayhead) {
      els.railPlayhead.style.left = pct.toFixed(3) + '%';
    }
    if (els.timelineRail) {
      els.timelineRail.setAttribute('aria-valuemax', dur.toFixed(2));
      els.timelineRail.setAttribute('aria-valuenow', cur.toFixed(2));
    }

    renderContextPill(cur);
    renderVideoNotePins(cur);
  }

  function setDraftPin(xPct, yPct) {
    if (xPct === null || yPct === null) {
      state.draftPin = null;
      if (els.draftPinMarker) els.draftPinMarker.hidden = true;
      if (els.draftPinChip) els.draftPinChip.hidden = true;
      if (els.draftPinHint) els.draftPinHint.hidden = false;
      return;
    }
    const x = Number(Math.max(0, Math.min(100, xPct)).toFixed(1));
    const y = Number(Math.max(0, Math.min(100, yPct)).toFixed(1));
    state.draftPin = { x, y };
    if (els.draftPinMarker) {
      els.draftPinMarker.style.left = x + '%';
      els.draftPinMarker.style.top = y + '%';
      els.draftPinMarker.hidden = false;
    }
    if (els.draftPinLabel) els.draftPinLabel.textContent = x + '%, ' + y + '%';
    if (els.draftPinCoords) els.draftPinCoords.textContent = 'X ' + x + '% · Y ' + y + '%';
    if (els.draftPinChip) els.draftPinChip.hidden = false;
    if (els.draftPinHint) els.draftPinHint.hidden = true;
  }

  function handleVideoOverlayClick(e) {
    if (!els.pinOverlay) return;
    const rect = els.pinOverlay.getBoundingClientRect();
    if (rect.width <= 0 || rect.height <= 0) return;

    if (els.reviewVideo && !els.reviewVideo.paused) {
      pauseAll();
    }

    const xPct = ((e.clientX - rect.left) / rect.width) * 100;
    const yPct = ((e.clientY - rect.top) / rect.height) * 100;
    setDraftPin(xPct, yPct);
    if (els.noteText) {
      els.noteText.focus();
    }
  }

  function renderNotesList() {
    const allNotes = Array.isArray(state.review && state.review.notes) ? state.review.notes : [];
    const openNotes = allNotes.filter((n) => n && n.status !== 'resolved');
    const resolvedNotes = allNotes.filter((n) => n && n.status === 'resolved');

    if (els.tabOpenCount) els.tabOpenCount.textContent = String(openNotes.length);
    if (els.tabResolvedCount) els.tabResolvedCount.textContent = String(resolvedNotes.length);
    if (els.tabAllCount) els.tabAllCount.textContent = String(allNotes.length);
    if (els.openCountBadge) els.openCountBadge.textContent = String(openNotes.length);

    let visible = allNotes;
    if (state.filter === 'open') visible = openNotes;
    else if (state.filter === 'resolved') visible = resolvedNotes;

    const sorted = [...visible].sort((a, b) => Number(a.t || 0) - Number(b.t || 0));

    if (!els.notesList) return;
    els.notesList.textContent = '';

    if (!sorted.length) {
      const empty = document.createElement('div');
      empty.className = 'notes-empty';
      empty.textContent = state.filter === 'open'
        ? 'ماكو ملاحظات مفتوحة. اضغط على أي لحظة بالفيديو واكتب تعديلك، أو اضغط موافقة فوق ✓'
        : state.filter === 'resolved'
          ? 'ماكو ملاحظات منجزة بعد.'
          : 'بعد ما ضفت أي ملاحظات على هالفيديو.';
      els.notesList.appendChild(empty);
      return;
    }

    sorted.forEach((note) => {
      const cat = CATEGORY_META[note.category] || CATEGORY_META.general;
      const isResolved = note.status === 'resolved';
      const card = document.createElement('article');
      card.className = 'note-card' +
        (isResolved ? ' is-resolved' : '') +
        (note.id === state.selectedNoteId ? ' is-selected' : '');
      card.setAttribute('role', 'listitem');
      card.dataset.noteId = note.id;

      const head = document.createElement('div');
      head.className = 'note-card-head';

      const tc = document.createElement('span');
      tc.className = 'note-tc';
      tc.dir = 'ltr';
      tc.textContent = isFiniteNum(note.end_t)
        ? (formatTimecode(note.t) + ' → ' + formatTimecode(note.end_t))
        : formatTimecode(note.t);
      head.appendChild(tc);

      const catTag = document.createElement('span');
      catTag.className = 'note-cat-tag';
      const dot = document.createElement('i');
      dot.className = 'dot cat-' + (CATEGORY_META[note.category] ? note.category : 'general');
      catTag.appendChild(dot);
      catTag.appendChild(document.createTextNode(cat.label));
      head.appendChild(catTag);

      if (isFiniteNum(note.x) && isFiniteNum(note.y)) {
        const pinBadge = document.createElement('span');
        pinBadge.className = 'note-pin-badge';
        pinBadge.dir = 'ltr';
        pinBadge.textContent = '◎ ' + Number(note.x).toFixed(0) + '%, ' + Number(note.y).toFixed(0) + '%';
        head.appendChild(pinBadge);
      }

      if (note.export_version) {
        const ver = document.createElement('span');
        ver.className = 'note-ver-tag';
        ver.dir = 'ltr';
        ver.textContent = note.export_version;
        head.appendChild(ver);
      }

      card.appendChild(head);

      const body = document.createElement('p');
      body.className = 'note-body';
      body.textContent = note.text;
      card.appendChild(body);

      const ctx = note.context || {};
      const ctxChips = [];
      if (ctx.clip_id) ctxChips.push('مقطع: ' + ctx.clip_id + (isFiniteNum(ctx.source_t) ? ' @' + Number(ctx.source_t).toFixed(2) + 's' : ''));
      if (Array.isArray(ctx.active_beats) && ctx.active_beats.length) {
        ctxChips.push('Beat: ' + ctx.active_beats.map((b) => b.macro || b.id).join('، '));
      }
      if (ctx.caption_phrase && ctx.caption_phrase.text) {
        ctxChips.push('«' + String(ctx.caption_phrase.text).slice(0, 34) + '»');
      }
      if (ctxChips.length) {
        const ctxRow = document.createElement('div');
        ctxRow.className = 'note-context-row';
        ctxChips.forEach((label) => {
          const ch = document.createElement('span');
          ch.className = 'note-ctx-chip';
          ch.textContent = label;
          ctxRow.appendChild(ch);
        });
        card.appendChild(ctxRow);
      }

      if (isResolved && note.resolution) {
        const resBox = document.createElement('div');
        resBox.className = 'note-resolution';
        resBox.textContent = '✓ تم التنفيذ: ' + note.resolution;
        card.appendChild(resBox);
      }

      const actions = document.createElement('div');
      actions.className = 'note-actions';

      if (!isResolved) {
        const resolveBtn = document.createElement('button');
        resolveBtn.type = 'button';
        resolveBtn.className = 'btn tiny accent-soft';
        resolveBtn.textContent = '✓ تم التنفيذ';
        resolveBtn.addEventListener('click', (e) => {
          e.stopPropagation();
          openResolveDialog(note);
        });
        actions.appendChild(resolveBtn);
      } else {
        const reopenBtn = document.createElement('button');
        reopenBtn.type = 'button';
        reopenBtn.className = 'btn tiny';
        reopenBtn.textContent = '↺ إعادة فتح';
        reopenBtn.addEventListener('click', (e) => {
          e.stopPropagation();
          reopenNote(note.id);
        });
        actions.appendChild(reopenBtn);
      }

      const delBtn = document.createElement('button');
      delBtn.type = 'button';
      delBtn.className = 'btn tiny danger';
      delBtn.textContent = 'حذف';
      delBtn.addEventListener('click', (e) => {
        e.stopPropagation();
        deleteNoteById(note.id);
      });
      actions.appendChild(delBtn);

      card.appendChild(actions);

      card.addEventListener('click', () => {
        selectNote(note.id, true);
      });

      els.notesList.appendChild(card);
    });
  }

  function renderPromptPreview() {
    if (!els.agentPromptPreview) return;
    const text = (state.agentBrief && state.agentBrief.prompt_ar) || 'ماكو ملاحظات مفتوحة حالياً.';
    els.agentPromptPreview.textContent = text;
  }

  function selectNote(noteId, shouldSeek) {
    state.selectedNoteId = noteId;
    const notes = Array.isArray(state.review && state.review.notes) ? state.review.notes : [];
    const note = notes.find((n) => n && n.id === noteId);
    if (note && shouldSeek) {
      seekTo(Number(note.t || 0), true);
    }
    renderNotesList();
    renderRailPins();
    renderVideoNotePins(state.currentTime);
    if (els.notesList && noteId) {
      const safeId = (typeof CSS !== 'undefined' && typeof CSS.escape === 'function')
        ? CSS.escape(noteId)
        : String(noteId).replace(/"/g, '\\"');
      const card = els.notesList.querySelector('[data-note-id="' + safeId + '"]');
      if (card && typeof card.scrollIntoView === 'function') {
        card.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
      }
    }
  }

  function applyPayload(data, options) {
    const opts = options || {};
    const prevLatest = state.latestExport ? state.latestExport.version : null;

    state.projectName = data.project_name || state.projectName || state.pid;
    state.workTitle = data.work_title || state.workTitle || state.wid;
    state.stylePack = data.style_pack !== undefined ? data.style_pack : state.stylePack;
    if (Array.isArray(data.exports)) {
      state.exports = data.exports;
    }
    if (data.latest_export !== undefined) {
      state.latestExport = data.latest_export;
    } else if (state.exports.length) {
      state.latestExport = state.exports[state.exports.length - 1];
    }
    if (data.work) state.work = data.work;
    if (data.review) state.review = data.review;
    if (data.agent_brief) state.agentBrief = data.agent_brief;

    if (data.decision !== undefined) state.decision = data.decision;
    else if (data.review && data.review.decision !== undefined) state.decision = data.review.decision;
    if (data.workflow_status !== undefined) state.workflowStatus = data.workflow_status;
    if (data.workflow_status_ar !== undefined) state.workflowStatusAr = data.workflow_status_ar;
    if (data.local_size_bytes !== undefined) state.localSizeBytes = Number(data.local_size_bytes) || 0;
    if (data.local_size_mb !== undefined) state.localSizeMb = Number(data.local_size_mb) || 0;
    if (data.exports_size_bytes !== undefined) state.exportsSizeBytes = Number(data.exports_size_bytes) || 0;
    if (data.exports_size_mb !== undefined) state.exportsSizeMb = Number(data.exports_size_mb) || 0;
    if (data.latest_export_size_bytes !== undefined) state.latestExportSizeBytes = Number(data.latest_export_size_bytes) || 0;
    if (data.latest_export_size_mb !== undefined) state.latestExportSizeMb = Number(data.latest_export_size_mb) || 0;
    if (data.studio_storage && typeof data.studio_storage === 'object') state.studioStorage = data.studio_storage;
    if (data.local_mp4_exists !== undefined) state.localMp4Exists = Boolean(data.local_mp4_exists);
    if (data.drive_target !== undefined) state.driveTarget = data.drive_target;
    if (data.drive_archive !== undefined) state.driveArchive = data.drive_archive;
    if (data.is_archived !== undefined) state.isArchived = Boolean(data.is_archived);
    else if (state.driveArchive && state.driveArchive.archived) state.isArchived = true;

    const newLatest = state.latestExport ? state.latestExport.version : null;
    if (!state.activeVersion || !getExportByVersion(state.activeVersion)) {
      state.activeVersion = newLatest;
    } else if (opts.autoSwitchLatest && newLatest && newLatest !== prevLatest) {
      state.activeVersion = newLatest;
      if (state.compareMode && state.exports.length >= 2) {
        state.compareBeforeVersion = prevLatest || state.exports[state.exports.length - 2].version;
        state.compareAfterVersion = newLatest;
      }
      showToast('✨ وصلت نسخة تصدير جديدة (' + newLatest + ')! تگدر تقارنها مع النسخة السابقة.', 'success');
    }

    renderHeaderAndDecisionStrip();
    renderVersionBar();
    renderPlayerStage();
    renderRailTracks();
    renderNotesList();
    renderPromptPreview();
    state.lastContextKey = '';
    syncTimeUi(state.currentTime);
  }

  async function loadReviewSession(options) {
    const opts = options || {};
    if (!state.pid || !state.wid) {
      showError('الرابط ناقص — افتح المراجعة من الاستوديو عبر /review/<pid>/<wid> أو ?project=...&work=...');
      return;
    }
    if (!opts.silent) setLoading(true, 'جاري تحميل جلسة المراجعة…');
    showError('');
    try {
      const data = await apiGet(apiBase());
      applyPayload(data, opts);
    } catch (err) {
      showError(err.message || 'تعذّر تحميل بيانات المراجعة');
    } finally {
      if (!opts.silent) setLoading(false);
    }
  }

  async function handleNoteSubmit(e) {
    e.preventDefault();
    if (state.busy) return;
    const text = els.noteText ? els.noteText.value.trim() : '';
    if (!text) {
      showToast('اكتب نص الملاحظة أولاً', true);
      if (els.noteText) els.noteText.focus();
      return;
    }

    let endT = null;
    if (els.useRangeToggle && els.useRangeToggle.checked && els.composerEndTime) {
      const rawEnd = els.composerEndTime.value.trim();
      if (rawEnd !== '') {
        const parsed = Number(rawEnd);
        if (!Number.isFinite(parsed) || parsed < state.currentTime) {
          showToast('وقت النهاية لازم يكون أكبر أو يساوي الوقت الحالي', true);
          return;
        }
        endT = Number(parsed.toFixed(3));
      }
    }

    const activeExp = getActiveExport();
    const payload = {
      t: Number(state.currentTime.toFixed(3)),
      end_t: endT,
      x: state.draftPin ? state.draftPin.x : null,
      y: state.draftPin ? state.draftPin.y : null,
      category: state.draftCategory,
      text: text,
      export_version: activeExp ? activeExp.version : null,
    };

    state.busy = true;
    if (els.submitNoteBtn) els.submitNoteBtn.disabled = true;
    try {
      const res = await apiPost(apiBase() + '/note', payload);
      if (els.noteText) els.noteText.value = '';
      setDraftPin(null, null);
      if (els.useRangeToggle) els.useRangeToggle.checked = false;
      if (els.rangeInputs) els.rangeInputs.hidden = true;
      if (els.composerEndTime) els.composerEndTime.value = '';
      if (res && res.note && res.note.id) {
        state.selectedNoteId = res.note.id;
      }
      if (res && res.review && res.agent_brief) {
        applyPayload(res);
      } else {
        await loadReviewSession({ silent: true });
      }
      showToast('تم حفظ الملاحظة عند ' + formatTimecode(payload.t) + ' ✓', 'success');
    } catch (err) {
      showToast(err.message || 'تعذّر حفظ الملاحظة', true);
    } finally {
      state.busy = false;
      if (els.submitNoteBtn) els.submitNoteBtn.disabled = false;
    }
  }

  function openResolveDialog(note) {
    state.resolvingNoteId = note.id;
    if (els.resolveNotePreview) {
      els.resolveNotePreview.textContent = '[' + formatTimecode(note.t) + '] ' + note.text;
    }
    if (els.resolveInput) els.resolveInput.value = '';
    if (els.resolveDialog && typeof els.resolveDialog.showModal === 'function') {
      els.resolveDialog.showModal();
      if (els.resolveInput) els.resolveInput.focus();
    } else {
      resolveNoteIds([note.id], '');
    }
  }

  async function resolveNoteIds(noteIds, resolution) {
    try {
      const res = await apiPost(apiBase() + '/resolve', {
        note_ids: noteIds,
        resolution: resolution || '',
      });
      if (res && res.review && res.agent_brief) {
        applyPayload(res);
      } else {
        await loadReviewSession({ silent: true });
      }
      showToast('تم تعليم الملاحظة كمنجزة ✓', 'success');
    } catch (err) {
      showToast(err.message || 'تعذّر تحديث حالة الملاحظة', true);
    }
  }

  async function reopenNote(noteId) {
    try {
      const res = await apiPost(apiBase() + '/resolve', {
        note_ids: [noteId],
        resolution: '',
        reopen: true,
        status: 'open',
      });
      if (res && res.review && res.agent_brief) {
        applyPayload(res);
      } else {
        await loadReviewSession({ silent: true });
      }
      showToast('تمت إعادة فتح الملاحظة ↺');
    } catch (err) {
      showToast(err.message || 'تعذّر إعادة فتح الملاحظة', true);
    }
  }

  async function deleteNoteById(noteId) {
    try {
      const res = await apiPost(apiBase() + '/delete', { note_id: noteId });
      if (state.selectedNoteId === noteId) state.selectedNoteId = null;
      if (res && res.review && res.agent_brief) {
        applyPayload(res);
      } else {
        await loadReviewSession({ silent: true });
      }
      showToast('تم حذف الملاحظة');
    } catch (err) {
      showToast(err.message || 'تعذّر حذف الملاحظة', true);
    }
  }

  async function submitDecision(action) {
    const activeExp = getActiveExport();
    const curDecision = state.decision || (state.review && state.review.decision) || (state.review && state.review.approved ? 'approved' : null);
    let nextDecision = action;
    if (action === 'approve' && curDecision === 'approved') nextDecision = 'clear';
    if (action === 'reject' && curDecision === 'rejected') nextDecision = 'clear';

    try {
      let res;
      try {
        res = await apiPost(apiBase() + '/decision', {
          decision: nextDecision,
          export_version: activeExp ? activeExp.version : null,
        });
      } catch (decErr) {
        if (action === 'approve') {
          res = await apiPost(apiBase() + '/approve', {
            approved: nextDecision === 'approve',
            export_version: activeExp ? activeExp.version : null,
          });
        } else {
          throw decErr;
        }
      }
      if (res && (res.review || res.agent_brief)) {
        applyPayload(res);
      } else {
        await loadReviewSession({ silent: true });
      }
      if (nextDecision === 'approve') {
        showToast('✓ تمت الموافقة على العمل بنجاح!', 'success');
      } else if (nextDecision === 'reject') {
        showToast('تم رفض النسخة — تگدر تضيف ملاحظاتك للإيجنت');
      } else {
        showToast('رجع العمل إلى حالة «بانتظار المراجعة»');
      }
    } catch (err) {
      showToast(err.message || 'تعذّر تحديث قرار المراجعة', true);
    }
  }

  async function handleArchiveDriveAndClean() {
    if (!els.archiveDriveBtn) return;
    const activeExp = getActiveExport();
    els.archiveDriveBtn.disabled = true;
    if (els.archiveDriveLabel) els.archiveDriveLabel.textContent = 'جاري الأرشفة والتحقق…';
    try {
      const res = await apiPost('/api/drive/archive', {
        project_id: state.pid,
        work_id: state.wid,
        export_version: activeExp ? activeExp.version : undefined,
        clean_local: true,
      });
      const dest = (res.drive_target && (res.drive_target.short_label || res.drive_target.label)) || 'Google Drive';
      const freedMb = Number(res.freed_mb || 0);
      if (freedMb > 0) {
        showToast('✓ تمت الأرشفة إلى ' + dest + ' وتنظيف ' + formatMb(freedMb, res.freed_bytes) + ' من جهازك', 'success');
      } else {
        showToast('✓ تم التحقق والأرشفة إلى ' + dest, 'success');
      }
      await loadReviewSession({ silent: true });
    } catch (err) {
      showToast('تعذرت الأرشفة إلى الدرايف: ' + (err.message || err), true);
      renderHeaderAndDecisionStrip();
    }
  }

  function disarmFastDelete() {
    clearTimeout(state.confirmDeleteTimer);
    state.confirmDeleteArmed = false;
    if (els.fastDeleteBtn) els.fastDeleteBtn.classList.remove('is-confirming');
    if (els.fastDeleteLabel) els.fastDeleteLabel.textContent = 'حذف سريع';
  }

  async function handleFastDeleteWork() {
    if (!els.fastDeleteBtn) return;
    if (!state.confirmDeleteArmed) {
      state.confirmDeleteArmed = true;
      els.fastDeleteBtn.classList.add('is-confirming');
      if (els.fastDeleteLabel) els.fastDeleteLabel.textContent = 'تأكيد الحذف؟';
      state.confirmDeleteTimer = setTimeout(disarmFastDelete, 4200);
      return;
    }

    clearTimeout(state.confirmDeleteTimer);
    state.confirmDeleteArmed = false;
    els.fastDeleteBtn.disabled = true;
    if (els.fastDeleteLabel) els.fastDeleteLabel.textContent = 'جاري الحذف…';

    try {
      const res = await apiPost('/api/work/delete', {
        project_id: state.pid,
        work_id: state.wid,
        confirm: true,
      });
      const freedLabel = formatMb(res.freed_mb, res.freed_bytes);
      showToast('تم حذف الفيديو وتوفير ' + freedLabel + ' — جاري العودة لمكتبة الفيديوهات…', 'success');
      setTimeout(() => {
        window.location.href = '/hub';
      }, 850);
    } catch (err) {
      showToast('تعذر حذف الفيديو: ' + (err.message || err), true);
      els.fastDeleteBtn.disabled = false;
      disarmFastDelete();
    }
  }

  async function copyAgentPrompt() {
    const text = (state.agentBrief && state.agentBrief.prompt_ar) || '';
    if (!text) {
      showToast('ماكو نص جاهز للنسخ حالياً', true);
      return;
    }
    try {
      if (navigator.clipboard && typeof navigator.clipboard.writeText === 'function') {
        await navigator.clipboard.writeText(text);
      } else {
        const ta = document.createElement('textarea');
        ta.value = text;
        ta.style.position = 'fixed';
        ta.style.opacity = '0';
        document.body.appendChild(ta);
        ta.select();
        document.execCommand('copy');
        ta.remove();
      }
      showToast('تم نسخ ملاحظات الإيجنت! الصقها بالمحادثة حتى ينفّذ التعديلات ✦', 'success');
    } catch (_) {
      showToast('تعذّر النسخ التلقائي — افتح معاينة البرومبت وانسخه يدوياً', true);
    }
  }

  async function pollProjectStatus() {
    if (!state.pid || document.hidden) return;
    try {
      const st = await apiGet('/api/status/' + encodeURIComponent(state.pid));
      const prev = state.lastStatus;
      state.lastStatus = st;

      const isRunning = Boolean(st && st.running);
      if (els.liveJobBanner) {
        els.liveJobBanner.hidden = !isRunning;
        if (isRunning && els.liveJobText && st.job && st.job.message) {
          els.liveJobText.textContent = st.job.message + ' — ستتحدث الصفحة تلقائياً عند الانتهاء.';
        }
      }
      if (els.syncIndicator && els.syncText) {
        els.syncIndicator.classList.toggle('syncing', isRunning);
        els.syncText.textContent = isRunning ? 'جاري التصدير…' : 'متصل محلياً';
      }

      if (prev) {
        const exportChanged = st.export_count !== prev.export_count;
        const jobFinished = Boolean(prev.running) && !isRunning;
        const updatedChanged = st.updated_at !== prev.updated_at;
        if (exportChanged || jobFinished || updatedChanged) {
          await loadReviewSession({ silent: true, autoSwitchLatest: exportChanged || jobFinished });
        }
      }
    } catch (_) {
      // Quietly tolerate transient local restart
    }
  }

  function wireTimelineRail() {
    if (!els.timelineRail) return;
    const timeFromClientX = (clientX) => {
      const rect = els.timelineRail.getBoundingClientRect();
      if (rect.width <= 0) return 0;
      const ratio = Math.max(0, Math.min(1, (clientX - rect.left) / rect.width));
      return ratio * effectiveDuration();
    };

    els.timelineRail.addEventListener('pointerdown', (e) => {
      state.scrubbing = true;
      els.timelineRail.setPointerCapture(e.pointerId);
      seekTo(timeFromClientX(e.clientX), true);
    });

    els.timelineRail.addEventListener('pointermove', (e) => {
      const t = timeFromClientX(e.clientX);
      if (els.railTooltip) {
        const rect = els.timelineRail.getBoundingClientRect();
        const pct = rect.width > 0 ? Math.max(2, Math.min(98, ((e.clientX - rect.left) / rect.width) * 100)) : 0;
        els.railTooltip.style.left = pct.toFixed(2) + '%';
        els.railTooltip.textContent = formatTimecode(t);
        els.railTooltip.hidden = false;
      }
      if (state.scrubbing) {
        seekTo(t, true);
      }
    });

    els.timelineRail.addEventListener('pointerup', (e) => {
      if (state.scrubbing) {
        state.scrubbing = false;
        try { els.timelineRail.releasePointerCapture(e.pointerId); } catch (_) {}
      }
    });

    els.timelineRail.addEventListener('pointerleave', () => {
      if (!state.scrubbing && els.railTooltip) {
        els.railTooltip.hidden = true;
      }
    });
  }

  function isEditableElement(el) {
    if (!el) return false;
    const tag = el.tagName;
    return tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || el.isContentEditable;
  }

  function wireKeyboardShortcuts() {
    document.addEventListener('keydown', (e) => {
      if (e.isComposing) return;

      if ((e.metaKey || e.ctrlKey) && e.key === 'Enter' && document.activeElement === els.noteText) {
        e.preventDefault();
        if (els.noteForm) els.noteForm.requestSubmit();
        return;
      }

      if (e.key === 'Escape') {
        if (state.draftPin) setDraftPin(null, null);
        if (state.confirmDeleteArmed) disarmFastDelete();
        return;
      }

      if (isEditableElement(document.activeElement)) return;
      if (e.metaKey || e.ctrlKey || e.altKey) return;

      if (e.code === 'Space' || e.key === ' ') {
        e.preventDefault();
        togglePlay();
      } else if (e.key === 'ArrowRight') {
        e.preventDefault();
        stepBy(e.shiftKey ? BIG_STEP : FRAME_STEP);
      } else if (e.key === 'ArrowLeft') {
        e.preventDefault();
        stepBy(-(e.shiftKey ? BIG_STEP : FRAME_STEP));
      } else if (e.code === 'KeyN' || e.key === 'n' || e.key === 'N') {
        e.preventDefault();
        pauseAll();
        if (els.noteText) {
          els.noteText.focus();
          els.noteText.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
        }
      }
    });
  }

  function bindEvents() {
    if (els.copyPromptBtn) els.copyPromptBtn.addEventListener('click', copyAgentPrompt);
    if (els.approveBtn) els.approveBtn.addEventListener('click', () => submitDecision('approve'));
    if (els.rejectBtn) els.rejectBtn.addEventListener('click', () => submitDecision('reject'));
    if (els.archiveDriveBtn) els.archiveDriveBtn.addEventListener('click', handleArchiveDriveAndClean);
    if (els.fastDeleteBtn) els.fastDeleteBtn.addEventListener('click', handleFastDeleteWork);
    if (els.retryLoadBtn) els.retryLoadBtn.addEventListener('click', () => loadReviewSession());

    document.addEventListener('click', (e) => {
      if (state.confirmDeleteArmed && !e.target.closest('#fastDeleteBtn')) {
        disarmFastDelete();
      }
    });

    if (els.versionSelect) {
      els.versionSelect.addEventListener('change', () => selectVersion(els.versionSelect.value));
    }
    if (els.compareToggleBtn) els.compareToggleBtn.addEventListener('click', toggleCompareMode);
    if (els.compareBeforeSelect) {
      els.compareBeforeSelect.addEventListener('change', () => {
        state.compareBeforeVersion = els.compareBeforeSelect.value;
        renderPlayerStage();
      });
    }
    if (els.compareAfterSelect) {
      els.compareAfterSelect.addEventListener('change', () => {
        state.compareAfterVersion = els.compareAfterSelect.value;
        renderPlayerStage();
      });
    }

    if (els.pinOverlay) {
      els.pinOverlay.addEventListener('click', handleVideoOverlayClick);
      els.pinOverlay.addEventListener('keydown', (e) => {
        if (e.key === 'Enter') {
          e.preventDefault();
          pauseAll();
          setDraftPin(50, 50);
          if (els.noteText) els.noteText.focus();
        }
      });
    }

    if (els.clearDraftPinBtn) {
      els.clearDraftPinBtn.addEventListener('click', () => setDraftPin(null, null));
    }

    if (els.playBtn) els.playBtn.addEventListener('click', togglePlay);
    if (els.stepBackFrameBtn) els.stepBackFrameBtn.addEventListener('click', () => stepBy(-FRAME_STEP));
    if (els.stepFwdFrameBtn) els.stepFwdFrameBtn.addEventListener('click', () => stepBy(FRAME_STEP));
    if (els.stepBackSecBtn) els.stepBackSecBtn.addEventListener('click', () => stepBy(-BIG_STEP));
    if (els.stepFwdSecBtn) els.stepFwdSecBtn.addEventListener('click', () => stepBy(BIG_STEP));
    if (els.dropNoteBtn) {
      els.dropNoteBtn.addEventListener('click', () => {
        pauseAll();
        if (els.noteText) els.noteText.focus();
      });
    }

    if (els.speedSelect) {
      els.speedSelect.addEventListener('change', () => {
        const rate = Number(els.speedSelect.value) || 1;
        [els.reviewVideo, els.compareBeforeVideo, els.compareAfterVideo].forEach((v) => {
          if (v) v.playbackRate = rate;
        });
      });
    }

    if (els.muteBtn) {
      els.muteBtn.addEventListener('click', () => {
        const vid = primaryVideo();
        if (!vid) return;
        const muted = !vid.muted;
        if (els.reviewVideo) els.reviewVideo.muted = muted;
        if (els.compareAfterVideo) els.compareAfterVideo.muted = muted;
        els.muteBtn.setAttribute('aria-pressed', muted ? 'true' : 'false');
        setMuteIcon(muted);
      });
    }

    [els.reviewVideo, els.compareAfterVideo].forEach((vid) => {
      if (!vid) return;
      vid.addEventListener('play', () => {
        updatePlayButtonUi();
        recordVoiceTimelineEvent(vid);
      });
      vid.addEventListener('pause', () => {
        updatePlayButtonUi();
        recordVoiceTimelineEvent(vid);
      });
      vid.addEventListener('ended', () => {
        updatePlayButtonUi();
        recordVoiceTimelineEvent(vid);
      });
      vid.addEventListener('timeupdate', () => {
        if (vid === primaryVideo() && !state.scrubbing) {
          syncTimeUi(vid.currentTime);
        }
      });
      vid.addEventListener('seeked', () => {
        if (vid === primaryVideo()) {
          syncTimeUi(vid.currentTime);
          recordVoiceTimelineEvent(vid);
        }
      });
    });

    if (els.queueSendBtn) {
      els.queueSendBtn.addEventListener('click', handleQueueSendToAgent);
    }
    if (els.voiceRecordBtn) {
      els.voiceRecordBtn.addEventListener('click', toggleVoiceRecording);
    }
    if (els.voiceAcceptSendBtn) {
      els.voiceAcceptSendBtn.addEventListener('click', commitVoiceDraftsAndSend);
    }
    if (els.voiceRedoBtn) {
      els.voiceRedoBtn.addEventListener('click', () => {
        clearVoiceDrafts();
        toggleVoiceRecording();
      });
    }
    if (els.voiceDiscardBtn) {
      els.voiceDiscardBtn.addEventListener('click', clearVoiceDrafts);
    }

    if (els.categoryChips) {
      els.categoryChips.addEventListener('click', (e) => {
        const btn = e.target.closest('[data-category]');
        if (!btn) return;
        const cat = btn.dataset.category;
        if (!CATEGORY_META[cat]) return;
        state.draftCategory = cat;
        els.categoryChips.querySelectorAll('[data-category]').forEach((el) => {
          const on = el.dataset.category === cat;
          el.classList.toggle('active', on);
          el.setAttribute('aria-checked', on ? 'true' : 'false');
        });
      });
    }

    if (els.useRangeToggle) {
      els.useRangeToggle.addEventListener('change', () => {
        const on = els.useRangeToggle.checked;
        if (els.rangeInputs) els.rangeInputs.hidden = !on;
        if (on && els.composerEndTime && !els.composerEndTime.value) {
          els.composerEndTime.value = (state.currentTime + 1.0).toFixed(2);
        }
      });
    }

    if (els.setEndNowBtn) {
      els.setEndNowBtn.addEventListener('click', () => {
        if (els.composerEndTime) els.composerEndTime.value = state.currentTime.toFixed(2);
      });
    }

    if (els.noteForm) {
      els.noteForm.addEventListener('submit', handleNoteSubmit);
    }

    if (els.notesFilterTabs) {
      els.notesFilterTabs.addEventListener('click', (e) => {
        const btn = e.target.closest('[data-filter]');
        if (!btn) return;
        state.filter = btn.dataset.filter;
        els.notesFilterTabs.querySelectorAll('[data-filter]').forEach((el) => {
          const on = el.dataset.filter === state.filter;
          el.classList.toggle('active', on);
          el.setAttribute('aria-selected', on ? 'true' : 'false');
        });
        renderNotesList();
      });
    }

    if (els.resolveForm) {
      els.resolveForm.addEventListener('submit', (e) => {
        e.preventDefault();
        const nid = state.resolvingNoteId;
        const resText = els.resolveInput ? els.resolveInput.value.trim() : '';
        if (els.resolveDialog && els.resolveDialog.open) els.resolveDialog.close();
        state.resolvingNoteId = null;
        if (nid) resolveNoteIds([nid], resText);
      });
    }

    [els.resolveCancelBtn, els.resolveCloseBtn].forEach((btn) => {
      if (!btn) return;
      btn.addEventListener('click', () => {
        state.resolvingNoteId = null;
        if (els.resolveDialog && els.resolveDialog.open) els.resolveDialog.close();
      });
    });

    wireTimelineRail();
    wireKeyboardShortcuts();
  }

  function recordVoiceTimelineEvent(vid) {
    if (!state.voiceRecording) return;
    const target = vid || primaryVideo();
    const audioSec = Math.max(0, (performance.now() - state.voiceStartedAt) / 1000);
    const vTime = target && Number.isFinite(target.currentTime) ? target.currentTime : state.currentTime;
    const playing = Boolean(target && !target.paused && !target.ended);
    const rate = target && Number.isFinite(target.playbackRate) ? target.playbackRate : 1.0;
    state.voiceEvents.push({
      audio_sec: Number(audioSec.toFixed(3)),
      video_t: Number(Math.max(0, vTime).toFixed(3)),
      playing: playing,
      rate: rate,
    });
  }

  function setVoiceHint(text) {
    if (!els.voiceReviewHint) return;
    els.voiceReviewHint.textContent = text || '';
    els.voiceReviewHint.hidden = !text;
  }

  function clearVoiceDrafts() {
    state.voiceDrafts = [];
    if (els.voiceDraftList) els.voiceDraftList.textContent = '';
    if (els.voiceDraftWrap) els.voiceDraftWrap.hidden = true;
    setVoiceHint('');
  }

  function renderVoiceDrafts() {
    if (!els.voiceDraftList || !els.voiceDraftWrap) return;
    els.voiceDraftList.textContent = '';
    if (!state.voiceDrafts.length) {
      els.voiceDraftWrap.hidden = true;
      return;
    }
    els.voiceDraftWrap.hidden = false;
    if (els.voiceDraftTitle) {
      els.voiceDraftTitle.textContent = 'مسودة الملاحظات الصوتية (' + state.voiceDrafts.length + ')';
    }
    state.voiceDrafts.forEach((draft, idx) => {
      const row = document.createElement('div');
      row.className = 'voice-draft-item';

      const meta = document.createElement('div');
      meta.className = 'voice-draft-meta';

      const tcBtn = document.createElement('button');
      tcBtn.type = 'button';
      tcBtn.className = 'voice-draft-tc';
      tcBtn.dir = 'ltr';
      tcBtn.textContent = formatTimecode(draft.t);
      tcBtn.title = 'الانتقال إلى هذه الثانية';
      tcBtn.addEventListener('click', () => seekTo(draft.t, true));
      meta.appendChild(tcBtn);

      const catMeta = CATEGORY_META[draft.category] || CATEGORY_META.general;
      const catTag = document.createElement('span');
      catTag.className = 'muted-meta';
      catTag.textContent = catMeta.label;
      meta.appendChild(catTag);

      const delBtn = document.createElement('button');
      delBtn.type = 'button';
      delBtn.className = 'btn tiny ghost';
      delBtn.textContent = '×';
      delBtn.title = 'حذف هذه المسودة';
      delBtn.addEventListener('click', () => {
        state.voiceDrafts.splice(idx, 1);
        renderVoiceDrafts();
      });
      meta.appendChild(delBtn);

      row.appendChild(meta);

      const inp = document.createElement('input');
      inp.type = 'text';
      inp.className = 'voice-draft-input';
      inp.value = draft.text || '';
      inp.addEventListener('input', () => {
        state.voiceDrafts[idx].text = inp.value;
      });
      row.appendChild(inp);

      els.voiceDraftList.appendChild(row);
    });
  }

  function blobToBase64(blob) {
    return new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.onloadend = () => resolve(String(reader.result || ''));
      reader.onerror = () => reject(new Error('تعذّر قراءة التسجيل الصوتي'));
      reader.readAsDataURL(blob);
    });
  }

  async function toggleVoiceRecording() {
    if (state.voiceRecording) {
      if (state.voiceRecorder && state.voiceRecorder.state !== 'inactive') {
        recordVoiceTimelineEvent(primaryVideo());
        state.voiceRecorder.stop();
      }
      return;
    }
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia || typeof MediaRecorder === 'undefined') {
      showToast('المتصفح ما يدعم تسجيل المايك هنا', true);
      return;
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      const mime = MediaRecorder.isTypeSupported('audio/webm;codecs=opus')
        ? 'audio/webm;codecs=opus'
        : (MediaRecorder.isTypeSupported('audio/webm') ? 'audio/webm' : '');
      const rec = mime ? new MediaRecorder(stream, { mimeType: mime }) : new MediaRecorder(stream);
      state.voiceStream = stream;
      state.voiceRecorder = rec;
      state.voiceChunks = [];
      state.voiceEvents = [];
      state.voiceStartedAt = performance.now();
      state.voiceRecording = true;

      recordVoiceTimelineEvent(primaryVideo());

      if (els.voiceRecordBtn) els.voiceRecordBtn.setAttribute('aria-pressed', 'true');
      if (els.voiceRecordLabel) els.voiceRecordLabel.textContent = 'إيقاف وتفريغ';
      setVoiceHint('المايك شغّال · شغّل الفيديو أو أوگفه على أي فريم واحچي تعديلاتك.');
      if (els.voiceRecTimer) {
        els.voiceRecTimer.hidden = false;
        els.voiceRecTimer.textContent = '00:00';
      }
      clearInterval(state.voiceTimerId);
      state.voiceTimerId = setInterval(() => {
        const s = Math.floor((performance.now() - state.voiceStartedAt) / 1000);
        if (els.voiceRecTimer) {
          els.voiceRecTimer.textContent = String(Math.floor(s / 60)).padStart(2, '0') + ':' + String(s % 60).padStart(2, '0');
        }
      }, 250);

      rec.ondataavailable = (ev) => {
        if (ev.data && ev.data.size > 0) state.voiceChunks.push(ev.data);
      };

      rec.onstop = async () => {
        state.voiceRecording = false;
        clearInterval(state.voiceTimerId);
        if (state.voiceStream) {
          state.voiceStream.getTracks().forEach((t) => t.stop());
          state.voiceStream = null;
        }
        if (els.voiceRecordBtn) els.voiceRecordBtn.setAttribute('aria-pressed', 'false');
        if (els.voiceRecordLabel) els.voiceRecordLabel.textContent = 'سجّل بالصوت';
        if (els.voiceRecTimer) els.voiceRecTimer.hidden = true;

        const blob = new Blob(state.voiceChunks, { type: rec.mimeType || 'audio/webm' });
        if (blob.size < 200) {
          setVoiceHint('');
          showToast('التسجيل قصير جداً أو فارغ', true);
          return;
        }
        setVoiceHint('جاري تفريغ صوتك محلياً عبر Whisper وتحديد ثواني كل ملاحظة…');
        try {
          const dataUrl = await blobToBase64(blob);
          const exp = getActiveExport();
          const res = await apiPost(apiBase() + '/voice-notes', {
            audio_b64: dataUrl,
            mime_type: blob.type || 'audio/webm',
            timeline_events: state.voiceEvents,
            current_t: state.currentTime,
            export_version: exp ? exp.version : null,
            auto_add: false,
          });
          state.voiceDrafts = Array.isArray(res.draft_notes) ? res.draft_notes : [];
          renderVoiceDrafts();
          if (state.voiceDrafts.length) {
            setVoiceHint('تم التفريغ محلياً — راجع الثواني واضغط «اعتماد وإرسال».');
            showToast('تم تفريغ ' + state.voiceDrafts.length + ' ملاحظة صوتية بالثواني', 'success');
          } else {
            setVoiceHint('ما تم التقاط كلام واضح بالتسجيل — جرّب مرة ثانية.');
            showToast('ما تم التقاط كلام واضح بالتسجيل', true);
          }
        } catch (err) {
          setVoiceHint('');
          showToast(err.message || 'تعذّر التفريغ الصوتي المحلي', true);
        }
      };

      rec.start(250);
    } catch (err) {
      state.voiceRecording = false;
      showToast('تعذّر فتح المايكروفون: ' + (err.message || err), true);
    }
  }

  async function commitVoiceDraftsAndSend() {
    const valid = state.voiceDrafts.filter((d) => d && String(d.text || '').trim());
    if (!valid.length) return;
    const exp = getActiveExport();
    try {
      for (const item of valid) {
        const res = await apiPost(apiBase() + '/note', {
          t: Number(item.t) || 0,
          text: String(item.text).trim(),
          category: item.category || 'general',
          export_version: exp ? exp.version : null,
        });
        if (res.review) state.review = res.review;
        if (res.agent_brief) state.agentBrief = res.agent_brief;
      }
      clearVoiceDrafts();
      await handleQueueSendToAgent();
      renderHeaderAndDecisionStrip();
      renderRailPins();
      renderNotesList();
      renderPromptPreview();
    } catch (err) {
      showToast(err.message || 'تعذّر حفظ الملاحظات الصوتية', true);
    }
  }

  async function handleQueueSendToAgent() {
    try {
      const data = await apiPost(apiBase() + '/queue-send', {});
      if (data.review) state.review = data.review;
      if (data.agent_brief) state.agentBrief = data.agent_brief;
      renderHeaderAndDecisionStrip();
      renderPromptPreview();
      const promptText = (state.agentBrief && state.agentBrief.prompt_ar) || '';
      if (promptText && navigator.clipboard && navigator.clipboard.writeText) {
        await navigator.clipboard.writeText(promptText).catch(() => {});
      }
      showToast('✦ تم وضع الملاحظات بطابور الإيجنت ونسخ البرومبت الجاهز', 'success');
    } catch (err) {
      showToast(err.message || 'تعذّر إرسال الملاحظات', true);
    }
  }

  function init() {
    const route = parseReviewRoute(window.location.pathname, window.location.search);
    state.pid = route.pid;
    state.wid = route.wid;
    bindEvents();
    loadReviewSession();
    state.pollTimer = setInterval(pollProjectStatus, STATUS_POLL_MS);
    document.addEventListener('visibilitychange', () => {
      if (!document.hidden) pollProjectStatus();
    });
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})(typeof globalThis !== 'undefined' ? globalThis : this);
