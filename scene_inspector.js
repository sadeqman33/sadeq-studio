/* Sadeq Studio — Interactive Scene Inspector Controller (v0.29.0) */
(() => {
  'use strict';

  const STAGE_W = 1080;
  const STAGE_H = 1920;

  const $ = (id) => document.getElementById(id);
  const el = {
    sceneSelect: $('sceneSelect'),
    reloadScenesBtn: $('reloadScenesBtn'),
    saveOverridesBtn: $('saveOverridesBtn'),
    draftRenderBtn: $('draftRenderBtn'),
    draftRenderLabel: $('draftRenderLabel'),
    nodeCountBadge: $('nodeCountBadge'),
    addNodeBtn: $('addNodeBtn'),
    nodeList: $('nodeList'),
    activeNodeTitle: $('activeNodeTitle'),
    nodeEditorFields: $('nodeEditorFields'),
    toggleNodeVisBtn: $('toggleNodeVisBtn'),
    resetNodeBtn: $('resetNodeBtn'),
    deleteNodeBtn: $('deleteNodeBtn'),
    nodeLabelInput: $('nodeLabelInput'),
    nodeDxRange: $('nodeDxRange'),
    nodeDxNum: $('nodeDxNum'),
    nodeDxVal: $('nodeDxVal'),
    nodeDyRange: $('nodeDyRange'),
    nodeDyNum: $('nodeDyNum'),
    nodeDyVal: $('nodeDyVal'),
    nodeScaleRange: $('nodeScaleRange'),
    nodeScaleNum: $('nodeScaleNum'),
    nodeScaleVal: $('nodeScaleVal'),
    nodeRotRange: $('nodeRotRange'),
    nodeRotNum: $('nodeRotNum'),
    nodeRotVal: $('nodeRotVal'),
    nodeTextInput: $('nodeTextInput'),
    clearNodeTextBtn: $('clearNodeTextBtn'),
    nodeColorPicker: $('nodeColorPicker'),
    nodeColorHex: $('nodeColorHex'),
    clearNodeColorBtn: $('clearNodeColorBtn'),
    nodeVisibleCheck: $('nodeVisibleCheck'),
    dragModeNodeBtn: $('dragModeNodeBtn'),
    dragModeCamBtn: $('dragModeCamBtn'),
    stageMetaPill: $('stageMetaPill'),
    dirtyPill: $('dirtyPill'),
    stageViewport: $('stageViewport'),
    stageFrame: $('stageFrame'),
    stageScaler: $('stageScaler'),
    fallbackCanvas: $('fallbackCanvas'),
    sceneIframe: $('sceneIframe'),
    stagePointerLayer: $('stagePointerLayer'),
    dragBadge: $('dragBadge'),
    jumpStartBtn: $('jumpStartBtn'),
    prevFrameBtn: $('prevFrameBtn'),
    playPauseBtn: $('playPauseBtn'),
    playIcon: $('playIcon'),
    playText: $('playText'),
    nextFrameBtn: $('nextFrameBtn'),
    speedBtn: $('speedBtn'),
    timeScrubber: $('timeScrubber'),
    timecodeBadge: $('timecodeBadge'),
    resetCameraBtn: $('resetCameraBtn'),
    camPanXRange: $('camPanXRange'),
    camPanXNum: $('camPanXNum'),
    camPanXVal: $('camPanXVal'),
    camPanYRange: $('camPanYRange'),
    camPanYNum: $('camPanYNum'),
    camPanYVal: $('camPanYVal'),
    camZoomRange: $('camZoomRange'),
    camZoomNum: $('camZoomNum'),
    camZoomVal: $('camZoomVal'),
    camRollRange: $('camRollRange'),
    camRollNum: $('camRollNum'),
    camRollVal: $('camRollVal'),
    metaProjectName: $('metaProjectName'),
    metaProjectId: $('metaProjectId'),
    metaWorkId: $('metaWorkId'),
    metaRelPath: $('metaRelPath'),
    metaUpdatedAt: $('metaUpdatedAt'),
    draftPreviewCard: $('draftPreviewCard'),
    draftTimingPill: $('draftTimingPill'),
    draftVideo: $('draftVideo'),
    draftImage: $('draftImage'),
    draftDownloadLink: $('draftDownloadLink'),
    toast: $('siToast'),
  };

  function defaultOverrides(pid = '', wid = '') {
    return {
      schema: 'sadeq.scene_overrides.v1',
      project_id: pid,
      work_id: wid,
      updated_at: '',
      camera: { zoomOffset: 0.0, panX: 0.0, panY: 0.0, rollDeg: 0.0 },
      nodes: {},
    };
  }

  function defaultFallbackNodes() {
    return {
      hero_title: {
        label: 'عنوان المعاينة الرئيسي',
        dx: 0,
        dy: -310,
        scale: 1.0,
        rotDeg: 0,
        text: 'مفتش المشاهد التفاعلي',
        color: '#F8FAFC',
        visible: true,
      },
      hero_sub: {
        label: 'سطر فرعي تفاعلي',
        dx: 0,
        dy: 340,
        scale: 0.72,
        rotDeg: 0,
        text: 'اسحب بالماوس أو حرّك الكاميرا مباشرة',
        color: '#22F28A',
        visible: true,
      },
    };
  }

  const state = {
    scenes: [],
    currentScene: null,
    overrides: defaultOverrides(),
    selectedNodeId: 'hero_title',
    dragMode: 'node', // 'node' | 'camera'
    stageScale: 0.35,
    time: 0,
    duration: 10,
    fps: 60,
    width: STAGE_W,
    height: STAGE_H,
    playing: false,
    speed: 1.0,
    lastRafTs: 0,
    dirty: false,
    dragging: null,
    toastTimer: 0,
  };
  state.overrides.nodes = defaultFallbackNodes();

  const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));
  const round2 = (v) => Math.round(v * 100) / 100;

  function showToast(msg, kind = 'ok') {
    el.toast.textContent = msg;
    el.toast.className = `si-toast ${kind}`;
    el.toast.hidden = false;
    clearTimeout(state.toastTimer);
    state.toastTimer = setTimeout(() => { el.toast.hidden = true; }, 3400);
  }

  function setDirty(isDirty) {
    state.dirty = isDirty;
    el.dirtyPill.textContent = isDirty ? 'تعديلات غير محفوظة' : 'محفوظ';
    el.dirtyPill.className = `dirty-pill ${isDirty ? 'unsaved' : 'saved'}`;
  }

  function fmtTime(sec) {
    const s = Math.max(0, Number(sec) || 0);
    const m = Math.floor(s / 60);
    const rem = (s - m * 60).toFixed(2).padStart(5, '0');
    return `${String(m).padStart(2, '0')}:${rem}`;
  }

  function updateStageSizing() {
    const rect = el.stageViewport.getBoundingClientRect();
    const availW = Math.max(180, rect.width - 28);
    const availH = Math.max(320, rect.height - 28);
    const scale = Math.min(availW / STAGE_W, availH / STAGE_H);
    state.stageScale = Math.max(0.12, scale);
    el.stageFrame.style.width = `${Math.round(STAGE_W * state.stageScale)}px`;
    el.stageFrame.style.height = `${Math.round(STAGE_H * state.stageScale)}px`;
    el.stageScaler.style.transform = `scale(${state.stageScale})`;
  }

  function postToIframe(payload) {
    if (!state.currentScene || el.sceneIframe.hidden) return;
    const win = el.sceneIframe.contentWindow;
    if (win) win.postMessage(payload, '*');
  }

  function activeSelectionToken() {
    if (state.dragMode === 'camera') return '__camera__';
    return state.selectedNodeId || null;
  }

  function pushOverridesLive() {
    postToIframe({
      type: 'setOverrides',
      overrides: state.overrides,
      selectedNodeId: activeSelectionToken(),
    });
    if (!state.currentScene) renderFallbackFrame(state.time);
  }

  function pushTimeLive() {
    const frame = Math.round(state.time * state.fps);
    el.timeScrubber.value = String(state.time);
    el.timecodeBadge.textContent = `${fmtTime(state.time)} / ${fmtTime(state.duration)} · F${frame}`;
    postToIframe({ type: 'setTime', time: state.time });
    if (!state.currentScene) renderFallbackFrame(state.time);
  }

  // ==========================================================================
  // Built-in Interactive 3D / Canvas Preview (when no HTML scene is selected)
  // ==========================================================================
  function renderFallbackFrame(t) {
    const cv = el.fallbackCanvas;
    const ctx = cv.getContext('2d');
    const W = STAGE_W, H = STAGE_H;
    const cam = state.overrides.camera;

    // Tactile dark obsidian plaster ground with coral & emerald studio light pools
    ctx.fillStyle = '#0c0f16';
    ctx.fillRect(0, 0, W, H);

    const g1 = ctx.createRadialGradient(
      W * (0.28 + 0.08 * Math.sin(t * 0.7)), H * 0.34, 40, W * 0.35, H * 0.36, 780
    );
    g1.addColorStop(0, 'rgba(255, 122, 69, 0.24)');
    g1.addColorStop(1, 'rgba(255, 122, 69, 0)');
    ctx.fillStyle = g1;
    ctx.fillRect(0, 0, W, H);

    const g2 = ctx.createRadialGradient(
      W * (0.72 + 0.07 * Math.cos(t * 0.6)), H * 0.68, 30, W * 0.68, H * 0.66, 760
    );
    g2.addColorStop(0, 'rgba(34, 242, 138, 0.20)');
    g2.addColorStop(1, 'rgba(34, 242, 138, 0)');
    ctx.fillStyle = g2;
    ctx.fillRect(0, 0, W, H);

    ctx.save();
    ctx.translate(W * 0.5 + (cam.panX || 0), H * 0.5 + (cam.panY || 0));
    ctx.rotate(((cam.rollDeg || 0) * Math.PI) / 180);
    const zm = 1 + (cam.zoomOffset || 0);
    ctx.scale(zm, zm);

    // Subtle editorial studio grid
    ctx.strokeStyle = 'rgba(255,255,255,0.045)';
    ctx.lineWidth = 1.5;
    for (let x = -540; x <= 540; x += 90) {
      ctx.beginPath(); ctx.moveTo(x, -960); ctx.lineTo(x, 960); ctx.stroke();
    }
    for (let y = -960; y <= 960; y += 90) {
      ctx.beginPath(); ctx.moveTo(-540, y); ctx.lineTo(540, y); ctx.stroke();
    }

    // Orbiting studio rings
    ctx.save();
    ctx.strokeStyle = 'rgba(255, 122, 69, 0.35)';
    ctx.lineWidth = 2.5;
    ctx.beginPath();
    ctx.ellipse(0, 20, 340, 120, Math.sin(t * 0.45) * 0.22 - 0.18, 0, Math.PI * 2);
    ctx.stroke();
    ctx.strokeStyle = 'rgba(34, 242, 138, 0.32)';
    ctx.beginPath();
    ctx.ellipse(0, 20, 270, 96, Math.cos(t * 0.52) * 0.24 + 0.35, 0, Math.PI * 2);
    ctx.stroke();
    ctx.restore();

    // Real 3D projected rotating isometric titanium prism
    const ax = t * 0.85 + 0.45;
    const ay = t * 1.15;
    const size = 185;
    const verts = [
      [-1, -1, -1], [1, -1, -1], [1, 1, -1], [-1, 1, -1],
      [-1, -1, 1], [1, -1, 1], [1, 1, 1], [-1, 1, 1],
    ].map(([vx, vy, vz]) => {
      const cy = Math.cos(ay), sy = Math.sin(ay);
      const x1 = vx * cy - vz * sy, z1 = vx * sy + vz * cy;
      const cx = Math.cos(ax), sx = Math.sin(ax);
      const y2 = vy * cx - z1 * sx, z2 = vy * sx + z1 * cx;
      const p = 680 / (680 - z2 * size);
      return [x1 * size * p, y2 * size * p + 20, z2];
    });
    const faces = [
      { idx: [0, 1, 2, 3], col: 'rgba(255,122,69,0.22)' },
      { idx: [4, 5, 6, 7], col: 'rgba(34,242,138,0.22)' },
      { idx: [0, 1, 5, 4], col: 'rgba(255,255,255,0.11)' },
      { idx: [2, 3, 7, 6], col: 'rgba(125,211,252,0.14)' },
      { idx: [1, 2, 6, 5], col: 'rgba(255,122,69,0.15)' },
      { idx: [0, 3, 7, 4], col: 'rgba(34,242,138,0.15)' },
    ].sort((a, b) => {
      const za = a.idx.reduce((s, i) => s + verts[i][2], 0);
      const zb = b.idx.reduce((s, i) => s + verts[i][2], 0);
      return za - zb;
    });

    faces.forEach((f) => {
      ctx.beginPath();
      f.idx.forEach((vi, k) => {
        if (k === 0) ctx.moveTo(verts[vi][0], verts[vi][1]);
        else ctx.lineTo(verts[vi][0], verts[vi][1]);
      });
      ctx.closePath();
      ctx.fillStyle = f.col;
      ctx.fill();
      ctx.strokeStyle = 'rgba(248, 250, 252, 0.45)';
      ctx.lineWidth = 2;
      ctx.stroke();
    });
    ctx.restore();

    // Render editable nodes + selection reticle
    const nodes = state.overrides.nodes || {};
    const boxes = {};
    Object.entries(nodes).forEach(([id, n]) => {
      const cx = W * 0.5 + (Number(n.dx) || 0);
      const cy = H * 0.5 + (Number(n.dy) || 0);
      const sc = Number(n.scale) || 1;
      const rot = Number(n.rotDeg) || 0;
      let bw = 420 * sc, bh = 112 * sc;

      if (n.visible !== false && n.text) {
        ctx.save();
        ctx.translate(cx, cy);
        ctx.rotate((rot * Math.PI) / 180);
        ctx.scale(sc, sc);
        ctx.direction = 'rtl';
        ctx.textAlign = 'center';
        ctx.textBaseline = 'middle';
        ctx.font = '800 66px StudioUI, Alexandria, sans-serif';
        const lines = String(n.text).split(/\r?\n/);
        let mw = 280;
        lines.forEach((ln) => { mw = Math.max(mw, ctx.measureText(ln).width + 64); });
        bw = mw * sc;
        bh = Math.max(106, lines.length * 84 + 34) * sc;
        ctx.shadowColor = 'rgba(0,0,0,0.65)';
        ctx.shadowBlur = 24;
        ctx.shadowOffsetY = 6;
        ctx.fillStyle = n.color || '#F8FAFC';
        const sy = -((lines.length - 1) * 84) / 2;
        lines.forEach((ln, i) => ctx.fillText(ln, 0, sy + i * 84));
        ctx.restore();
      }
      boxes[id] = { x: cx, y: cy, w: bw, h: bh, rot };
    });

    if (state.dragMode === 'camera') {
      ctx.save();
      ctx.strokeStyle = 'rgba(34,242,138,0.65)';
      ctx.lineWidth = 2.5;
      ctx.setLineDash([14, 10]);
      ctx.strokeRect(26, 26, W - 52, H - 52);
      ctx.setLineDash([]);
      ctx.beginPath();
      ctx.moveTo(W * 0.5 - 22, H * 0.5); ctx.lineTo(W * 0.5 + 22, H * 0.5);
      ctx.moveTo(W * 0.5, H * 0.5 - 22); ctx.lineTo(W * 0.5, H * 0.5 + 22);
      ctx.stroke();
      ctx.restore();
    } else if (state.selectedNodeId && boxes[state.selectedNodeId]) {
      const b = boxes[state.selectedNodeId];
      ctx.save();
      ctx.translate(b.x, b.y);
      ctx.rotate((b.rot * Math.PI) / 180);
      const hw = b.w / 2, hh = b.h / 2, k = 22;
      ctx.strokeStyle = 'rgba(255,122,69,0.9)';
      ctx.lineWidth = 2.5;
      ctx.setLineDash([10, 8]);
      ctx.strokeRect(-hw, -hh, b.w, b.h);
      ctx.setLineDash([]);
      ctx.strokeStyle = '#22F28A';
      ctx.lineWidth = 4;
      [[-1, -1], [1, -1], [-1, 1], [1, 1]].forEach(([sx, sy]) => {
        ctx.beginPath();
        ctx.moveTo(sx * hw, sy * (hh - k));
        ctx.lineTo(sx * hw, sy * hh);
        ctx.lineTo(sx * (hw - k), sy * hh);
        ctx.stroke();
      });
      ctx.strokeStyle = '#FF7A45';
      ctx.lineWidth = 2;
      ctx.beginPath(); ctx.moveTo(-18, 0); ctx.lineTo(18, 0); ctx.moveTo(0, -18); ctx.lineTo(0, 18); ctx.stroke();
      ctx.restore();
    }
  }

  // ==========================================================================
  // UI Sync Helpers
  // ==========================================================================
  function syncCameraUI() {
    const c = state.overrides.camera;
    el.camPanXRange.value = String(clamp(c.panX, -540, 540));
    el.camPanXNum.value = String(round2(c.panX));
    el.camPanXVal.textContent = `${round2(c.panX)} px`;

    el.camPanYRange.value = String(clamp(c.panY, -960, 960));
    el.camPanYNum.value = String(round2(c.panY));
    el.camPanYVal.textContent = `${round2(c.panY)} px`;

    el.camZoomRange.value = String(clamp(c.zoomOffset, -0.5, 1.5));
    el.camZoomNum.value = String(round2(c.zoomOffset));
    el.camZoomVal.textContent = `${c.zoomOffset >= 0 ? '+' : ''}${round2(c.zoomOffset).toFixed(2)}`;

    el.camRollRange.value = String(clamp(c.rollDeg, -30, 30));
    el.camRollNum.value = String(round2(c.rollDeg));
    el.camRollVal.textContent = `${round2(c.rollDeg).toFixed(1)}°`;
  }

  function renderNodeList() {
    const entries = Object.entries(state.overrides.nodes || {});
    el.nodeCountBadge.textContent = String(entries.length);
    el.nodeList.innerHTML = '';

    if (!entries.length) {
      const empty = document.createElement('div');
      empty.className = 'node-empty';
      empty.textContent = 'لا توجد عناصر بعد — اضغط "+ إضافة عنصر" لإنشاء طبقة قابلة للسحب.';
      el.nodeList.appendChild(empty);
      syncNodeEditorUI();
      return;
    }

    entries.forEach(([id, n]) => {
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = `node-item${id === state.selectedNodeId ? ' active' : ''}${n.visible === false ? ' is-hidden' : ''}`;
      btn.innerHTML = `
        <span class="node-dot" aria-hidden="true"></span>
        <span class="node-info">
          <span class="node-name"></span>
          <span class="node-coords" dir="ltr">dx:${Math.round(n.dx || 0)} · dy:${Math.round(n.dy || 0)} · ${round2(n.scale || 1)}×</span>
        </span>
      `;
      btn.querySelector('.node-name').textContent = n.label || id;
      btn.addEventListener('click', () => {
        state.selectedNodeId = id;
        setDragMode('node');
        renderNodeList();
        syncNodeEditorUI();
        pushOverridesLive();
      });
      el.nodeList.appendChild(btn);
    });
    syncNodeEditorUI();
  }

  function syncNodeEditorUI() {
    const node = state.selectedNodeId ? state.overrides.nodes[state.selectedNodeId] : null;
    const disabled = !node;
    el.nodeEditorFields.classList.toggle('disabled', disabled);
    el.toggleNodeVisBtn.disabled = disabled;
    el.resetNodeBtn.disabled = disabled;
    el.deleteNodeBtn.disabled = disabled;

    if (!node) {
      el.activeNodeTitle.textContent = 'اختر عنصراً أو أضف جديداً';
      return;
    }

    el.activeNodeTitle.textContent = node.label || state.selectedNodeId;
    el.toggleNodeVisBtn.textContent = node.visible === false ? 'إظهار' : 'إخفاء';
    el.nodeLabelInput.value = node.label || '';

    el.nodeDxRange.value = String(clamp(node.dx || 0, -540, 540));
    el.nodeDxNum.value = String(round2(node.dx || 0));
    el.nodeDxVal.textContent = String(round2(node.dx || 0));

    el.nodeDyRange.value = String(clamp(node.dy || 0, -960, 960));
    el.nodeDyNum.value = String(round2(node.dy || 0));
    el.nodeDyVal.textContent = String(round2(node.dy || 0));

    el.nodeScaleRange.value = String(clamp(node.scale || 1, 0.1, 3.5));
    el.nodeScaleNum.value = String(round2(node.scale || 1));
    el.nodeScaleVal.textContent = `${round2(node.scale || 1).toFixed(2)}×`;

    el.nodeRotRange.value = String(clamp(node.rotDeg || 0, -180, 180));
    el.nodeRotNum.value = String(round2(node.rotDeg || 0));
    el.nodeRotVal.textContent = `${round2(node.rotDeg || 0).toFixed(1)}°`;

    el.nodeTextInput.value = node.text ?? '';
    el.nodeColorHex.value = node.color || '';
    if (node.color && /^#[0-9a-f]{6}$/i.test(node.color)) {
      el.nodeColorPicker.value = node.color;
    }
    el.nodeVisibleCheck.checked = node.visible !== false;
  }

  function setDragMode(mode) {
    state.dragMode = mode === 'camera' ? 'camera' : 'node';
    el.dragModeNodeBtn.classList.toggle('active', state.dragMode === 'node');
    el.dragModeCamBtn.classList.toggle('active', state.dragMode === 'camera');
    postToIframe({ type: 'selectNode', nodeId: activeSelectionToken() });
    if (!state.currentScene) renderFallbackFrame(state.time);
  }

  function syncSceneMetaUI() {
    const s = state.currentScene;
    el.metaProjectName.textContent = s ? (s.project_name || s.title) : 'معاينة استوديو تفاعلية 3D';
    el.metaProjectId.textContent = s?.project_id || '—';
    el.metaWorkId.textContent = s?.work_id || '—';
    el.metaRelPath.textContent = s?.rel_path || 'built-in://fallback-3d';
    el.metaUpdatedAt.textContent = state.overrides.updated_at || 'غير محفوظ بعد';
    el.stageMetaPill.textContent = `${state.width}×${state.height} · ${Math.round(state.fps)}fps`;
    el.timeScrubber.max = String(Math.max(0.1, state.duration));
    el.timeScrubber.step = String(Number((1 / Math.max(1, state.fps)).toFixed(4)));
  }

  // ==========================================================================
  // Scene & Overrides API Integration
  // ==========================================================================
  async function loadScenesList() {
    try {
      const res = await fetch('/api/scene-inspector/scenes');
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data = await res.json();
      state.scenes = Array.isArray(data) ? data : (data.scenes || data.items || []);
    } catch (_) {
      state.scenes = [];
    }

    el.sceneSelect.innerHTML = '<option value="">معاينة استوديو تفاعلية 3D (بدون مشهد)</option>';
    state.scenes.forEach((sc, idx) => {
      const opt = document.createElement('option');
      opt.value = String(idx);
      const badge = sc.has_overrides ? '★ ' : '';
      const dur = Number(sc.duration || 10).toFixed(1);
      const fps = Math.round(Number(sc.fps || 60));
      opt.textContent = `${badge}${sc.project_name || sc.title} — ${sc.title} (${dur}s · ${fps}fps)`;
      el.sceneSelect.appendChild(opt);
    });

    // Honor URL query ?project=<pid>&work=<wid>&path=<rel_path>
    const params = new URLSearchParams(window.location.search);
    const qPid = params.get('project') || '';
    const qWid = params.get('work') || '';
    const qPath = params.get('path') || '';

    let matchIdx = -1;
    if (qPath) {
      matchIdx = state.scenes.findIndex((s) => s.rel_path === qPath);
    }
    if (matchIdx < 0 && qPid) {
      matchIdx = state.scenes.findIndex((s) => s.project_id === qPid && (!qWid || s.work_id === qWid));
    }
    if (matchIdx < 0 && state.scenes.length > 0 && !state.currentScene) {
      matchIdx = 0;
    }
    if (matchIdx >= 0) {
      el.sceneSelect.value = String(matchIdx);
      await selectSceneByIndex(matchIdx);
    } else {
      await selectSceneByIndex(-1);
    }
  }

  async function selectSceneByIndex(idx) {
    const sc = idx >= 0 ? state.scenes[idx] : null;
    state.currentScene = sc || null;
    state.time = 0;
    el.draftPreviewCard.hidden = true;

    if (!sc) {
      state.duration = 10;
      state.fps = 60;
      state.width = STAGE_W;
      state.height = STAGE_H;
      state.overrides = defaultOverrides();
      state.overrides.nodes = defaultFallbackNodes();
      state.selectedNodeId = 'hero_title';
      el.sceneIframe.hidden = true;
      el.sceneIframe.src = 'about:blank';
      el.fallbackCanvas.hidden = false;
      setDirty(false);
      syncSceneMetaUI();
      syncCameraUI();
      renderNodeList();
      pushTimeLive();
      return;
    }

    state.duration = Math.max(0.5, Number(sc.duration) || 10);
    state.fps = Math.max(1, Number(sc.fps) || 60);
    state.width = Number(sc.width) || STAGE_W;
    state.height = Number(sc.height) || STAGE_H;
    state.overrides = defaultOverrides(sc.project_id || '', sc.work_id || '');

    if (sc.project_id && sc.work_id) {
      try {
        const q = new URLSearchParams({ project: sc.project_id, work: sc.work_id });
        const res = await fetch(`/api/scene-overrides?${q.toString()}`);
        if (res.ok) {
          const data = await res.json();
          const loaded = data.overrides || data;
          if (loaded && typeof loaded === 'object') {
            state.overrides = {
              schema: loaded.schema || 'sadeq.scene_overrides.v1',
              project_id: sc.project_id,
              work_id: sc.work_id,
              updated_at: loaded.updated_at || '',
              camera: Object.assign({ zoomOffset: 0, panX: 0, panY: 0, rollDeg: 0 }, loaded.camera || {}),
              nodes: Object.assign({}, loaded.nodes || {}),
            };
          }
        }
      } catch (_) {}
    }

    const nodeKeys = Object.keys(state.overrides.nodes);
    state.selectedNodeId = nodeKeys[0] || null;
    if (!state.selectedNodeId) setDragMode('camera');

    const url = new URL('/api/scene-inspector/render-html', window.location.origin);
    url.searchParams.set('path', sc.rel_path);
    if (sc.project_id) url.searchParams.set('project', sc.project_id);
    if (sc.work_id) url.searchParams.set('work', sc.work_id);

    el.fallbackCanvas.hidden = true;
    el.sceneIframe.hidden = false;
    el.sceneIframe.src = url.pathname + url.search;

    setDirty(false);
    syncSceneMetaUI();
    syncCameraUI();
    renderNodeList();
    pushTimeLive();
  }

  async function saveOverridesNow(silent = false) {
    const pid = state.currentScene?.project_id || state.overrides.project_id;
    const wid = state.currentScene?.work_id || state.overrides.work_id;
    if (!pid || !wid) {
      if (!silent) showToast('اختر مشهداً مرتبطاً بمشروع وعمل حتى يتم الحفظ على القرص.', 'err');
      return false;
    }

    el.saveOverridesBtn.disabled = true;
    try {
      const payload = {
        schema: 'sadeq.scene_overrides.v1',
        project_id: pid,
        work_id: wid,
        camera: state.overrides.camera,
        nodes: state.overrides.nodes,
        overrides: {
          schema: 'sadeq.scene_overrides.v1',
          project_id: pid,
          work_id: wid,
          camera: state.overrides.camera,
          nodes: state.overrides.nodes,
        },
      };
      const res = await fetch('/api/scene-overrides', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.error || `HTTP ${res.status}`);
      const saved = data.overrides || data;
      if (saved && saved.updated_at) state.overrides.updated_at = saved.updated_at;
      setDirty(false);
      syncSceneMetaUI();
      if (!silent) showToast('تم حفظ تعديلات المشهد والكاميرا فوراً بنجاح ✓', 'ok');
      return true;
    } catch (err) {
      showToast(`تعذّر حفظ التعديلات: ${err.message}`, 'err');
      return false;
    } finally {
      el.saveOverridesBtn.disabled = false;
    }
  }

  async function triggerQuickDraftRender() {
    if (!state.currentScene) {
      showToast('اختر مشهداً من القائمة أولاً لتشغيل الرندر السريع.', 'err');
      return;
    }
    if (state.dirty && state.currentScene.project_id && state.currentScene.work_id) {
      await saveOverridesNow(true);
    }

    const t0 = performance.now();
    el.draftRenderBtn.disabled = true;
    el.draftRenderLabel.textContent = 'جاري الرندر السريع…';
    try {
      const res = await fetch('/api/scene-preview-render', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          project_id: state.currentScene.project_id,
          work_id: state.currentScene.work_id,
          path: state.currentScene.rel_path,
          rel_path: state.currentScene.rel_path,
          time: state.time,
          duration: state.duration,
          overrides: state.overrides,
        }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.error || `HTTP ${res.status}`);

      const elapsed = ((performance.now() - t0) / 1000).toFixed(2);
      const mediaUrl = data.video_url || data.mp4_url || data.preview_url || data.sheet_url || data.image_url || data.url || '';
      el.draftTimingPill.textContent = `${data.elapsed_sec ? Number(data.elapsed_sec).toFixed(2) : elapsed}s`;
      el.draftPreviewCard.hidden = false;
      el.draftVideo.hidden = true;
      el.draftImage.hidden = true;
      el.draftDownloadLink.hidden = !mediaUrl;

      if (mediaUrl) {
        const bust = mediaUrl + (mediaUrl.includes('?') ? '&' : '?') + 't=' + Date.now();
        el.draftDownloadLink.href = bust;
        if (/\.(png|jpg|jpeg|webp)(\?|$)/i.test(mediaUrl) || data.image_url || data.sheet_url) {
          el.draftImage.src = bust;
          el.draftImage.hidden = false;
        } else {
          el.draftVideo.src = bust;
          el.draftVideo.hidden = false;
        }
      }
      showToast(`اكتمل رندر المسودة السريع خلال ${elapsed} ثانية ⚡`, 'ok');
    } catch (err) {
      showToast(`فشل رندر المسودة السريع: ${err.message}`, 'err');
    } finally {
      el.draftRenderBtn.disabled = false;
      el.draftRenderLabel.textContent = 'رندر مسودة سريع (<4 ثواني)';
    }
  }

  // ==========================================================================
  // Playback 60fps RAF Loop
  // ==========================================================================
  function setPlaying(play) {
    state.playing = Boolean(play);
    el.playPauseBtn.classList.toggle('is-playing', state.playing);
    el.playIcon.textContent = state.playing ? '⏸' : '▶';
    el.playText.textContent = state.playing ? 'إيقاف' : 'تشغيل';
    if (state.playing) {
      state.lastRafTs = performance.now();
      requestAnimationFrame(rafTick);
    }
  }

  function rafTick(now) {
    if (!state.playing) return;
    const dt = Math.min(0.1, Math.max(0, (now - state.lastRafTs) / 1000));
    state.lastRafTs = now;
    state.time += dt * state.speed;
    if (state.time >= state.duration) state.time = 0;
    pushTimeLive();
    requestAnimationFrame(rafTick);
  }

  // ==========================================================================
  // Direct Stage Pointer Drag + Mouse-Wheel Scale (0ms Latency)
  // ==========================================================================
  function onStagePointerDown(ev) {
    if (ev.button !== 0) return;
    const useCam = state.dragMode === 'camera' || ev.altKey || !state.selectedNodeId || !state.overrides.nodes[state.selectedNodeId];
    const targetNode = useCam ? null : state.overrides.nodes[state.selectedNodeId];
    state.dragging = {
      pointerId: ev.pointerId,
      mode: useCam ? 'camera' : 'node',
      rotate: ev.shiftKey,
      startX: ev.clientX,
      startY: ev.clientY,
      basePanX: state.overrides.camera.panX,
      basePanY: state.overrides.camera.panY,
      baseRoll: state.overrides.camera.rollDeg,
      baseDx: targetNode ? targetNode.dx : 0,
      baseDy: targetNode ? targetNode.dy : 0,
      baseRot: targetNode ? targetNode.rotDeg : 0,
    };
    el.stagePointerLayer.setPointerCapture(ev.pointerId);
    el.stagePointerLayer.classList.add('is-dragging');
    el.dragBadge.hidden = false;
  }

  function onStagePointerMove(ev) {
    if (!state.dragging) return;
    const d = state.dragging;
    const dxPx = (ev.clientX - d.startX) / state.stageScale;
    const dyPx = (ev.clientY - d.startY) / state.stageScale;

    if (d.mode === 'camera') {
      if (d.rotate) {
        state.overrides.camera.rollDeg = round2(clamp(d.baseRoll + dxPx * 0.08, -180, 180));
        el.dragBadge.textContent = `roll: ${state.overrides.camera.rollDeg}°`;
      } else {
        state.overrides.camera.panX = round2(clamp(d.basePanX + dxPx, -5000, 5000));
        state.overrides.camera.panY = round2(clamp(d.basePanY + dyPx, -5000, 5000));
        el.dragBadge.textContent = `panX: ${Math.round(state.overrides.camera.panX)} · panY: ${Math.round(state.overrides.camera.panY)}`;
      }
      syncCameraUI();
    } else if (state.selectedNodeId && state.overrides.nodes[state.selectedNodeId]) {
      const node = state.overrides.nodes[state.selectedNodeId];
      if (d.rotate) {
        node.rotDeg = round2(clamp(d.baseRot + dxPx * 0.25, -360, 360));
        el.dragBadge.textContent = `rot: ${node.rotDeg}°`;
      } else {
        node.dx = round2(clamp(d.baseDx + dxPx, -5000, 5000));
        node.dy = round2(clamp(d.baseDy + dyPx, -5000, 5000));
        el.dragBadge.textContent = `dx: ${Math.round(node.dx)} · dy: ${Math.round(node.dy)}`;
      }
      syncNodeEditorUI();
      renderNodeList();
    }

    setDirty(true);
    pushOverridesLive();
  }

  function onStagePointerUp(ev) {
    if (!state.dragging) return;
    try { el.stagePointerLayer.releasePointerCapture(ev.pointerId); } catch (_) {}
    state.dragging = null;
    el.stagePointerLayer.classList.remove('is-dragging');
    el.dragBadge.hidden = true;
  }

  function onStageWheel(ev) {
    ev.preventDefault();
    const step = ev.deltaY < 0 ? 1 : -1;
    const useCam = state.dragMode === 'camera' || ev.altKey || !state.selectedNodeId || !state.overrides.nodes[state.selectedNodeId];
    if (useCam) {
      state.overrides.camera.zoomOffset = round2(clamp(state.overrides.camera.zoomOffset + step * 0.04, -0.8, 3.5));
      syncCameraUI();
    } else {
      const node = state.overrides.nodes[state.selectedNodeId];
      node.scale = round2(clamp((node.scale || 1) + step * 0.05, 0.1, 8.0));
      syncNodeEditorUI();
      renderNodeList();
    }
    setDirty(true);
    pushOverridesLive();
  }

  // ==========================================================================
  // Event Wiring
  // ==========================================================================
  function bindPair(rangeEl, numEl, onVal) {
    const handle = (raw) => {
      const n = Number(raw);
      if (!Number.isFinite(n)) return;
      onVal(n);
      setDirty(true);
      pushOverridesLive();
    };
    rangeEl.addEventListener('input', () => handle(rangeEl.value));
    numEl.addEventListener('input', () => handle(numEl.value));
  }

  function wireEvents() {
    el.sceneSelect.addEventListener('change', () => {
      const v = el.sceneSelect.value;
      selectSceneByIndex(v === '' ? -1 : Number(v));
    });
    el.reloadScenesBtn.addEventListener('click', loadScenesList);
    el.saveOverridesBtn.addEventListener('click', () => saveOverridesNow(false));
    el.draftRenderBtn.addEventListener('click', triggerQuickDraftRender);

    el.dragModeNodeBtn.addEventListener('click', () => setDragMode('node'));
    el.dragModeCamBtn.addEventListener('click', () => setDragMode('camera'));

    el.addNodeBtn.addEventListener('click', () => {
      let idx = Object.keys(state.overrides.nodes).length + 1;
      while (state.overrides.nodes[`node_${idx}`]) idx += 1;
      const nid = `node_${idx}`;
      state.overrides.nodes[nid] = {
        label: `عنصر ${idx}`,
        dx: 0,
        dy: 0,
        scale: 1.0,
        rotDeg: 0,
        text: `نص تفاعلي ${idx}`,
        color: '#F8FAFC',
        visible: true,
      };
      state.selectedNodeId = nid;
      setDragMode('node');
      setDirty(true);
      renderNodeList();
      pushOverridesLive();
    });

    el.toggleNodeVisBtn.addEventListener('click', () => {
      const n = state.overrides.nodes[state.selectedNodeId];
      if (!n) return;
      n.visible = n.visible === false;
      setDirty(true);
      renderNodeList();
      pushOverridesLive();
    });

    el.resetNodeBtn.addEventListener('click', () => {
      const n = state.overrides.nodes[state.selectedNodeId];
      if (!n) return;
      n.dx = 0; n.dy = 0; n.scale = 1.0; n.rotDeg = 0; n.visible = true;
      setDirty(true);
      renderNodeList();
      pushOverridesLive();
    });

    el.deleteNodeBtn.addEventListener('click', () => {
      if (!state.selectedNodeId || !state.overrides.nodes[state.selectedNodeId]) return;
      delete state.overrides.nodes[state.selectedNodeId];
      state.selectedNodeId = Object.keys(state.overrides.nodes)[0] || null;
      setDirty(true);
      renderNodeList();
      pushOverridesLive();
    });

    el.nodeLabelInput.addEventListener('input', () => {
      const n = state.overrides.nodes[state.selectedNodeId];
      if (!n) return;
      n.label = el.nodeLabelInput.value;
      setDirty(true);
      renderNodeList();
      pushOverridesLive();
    });

    bindPair(el.nodeDxRange, el.nodeDxNum, (v) => {
      const n = state.overrides.nodes[state.selectedNodeId]; if (!n) return;
      n.dx = round2(clamp(v, -5000, 5000)); syncNodeEditorUI(); renderNodeList();
    });
    bindPair(el.nodeDyRange, el.nodeDyNum, (v) => {
      const n = state.overrides.nodes[state.selectedNodeId]; if (!n) return;
      n.dy = round2(clamp(v, -5000, 5000)); syncNodeEditorUI(); renderNodeList();
    });
    bindPair(el.nodeScaleRange, el.nodeScaleNum, (v) => {
      const n = state.overrides.nodes[state.selectedNodeId]; if (!n) return;
      n.scale = round2(clamp(v, 0.05, 10)); syncNodeEditorUI(); renderNodeList();
    });
    bindPair(el.nodeRotRange, el.nodeRotNum, (v) => {
      const n = state.overrides.nodes[state.selectedNodeId]; if (!n) return;
      n.rotDeg = round2(clamp(v, -360, 360)); syncNodeEditorUI(); renderNodeList();
    });

    el.nodeTextInput.addEventListener('input', () => {
      const n = state.overrides.nodes[state.selectedNodeId]; if (!n) return;
      n.text = el.nodeTextInput.value;
      setDirty(true);
      pushOverridesLive();
    });
    el.clearNodeTextBtn.addEventListener('click', () => {
      const n = state.overrides.nodes[state.selectedNodeId]; if (!n) return;
      n.text = null;
      el.nodeTextInput.value = '';
      setDirty(true);
      pushOverridesLive();
    });

    el.nodeColorPicker.addEventListener('input', () => {
      const n = state.overrides.nodes[state.selectedNodeId]; if (!n) return;
      n.color = el.nodeColorPicker.value;
      el.nodeColorHex.value = n.color;
      setDirty(true);
      pushOverridesLive();
    });
    el.nodeColorHex.addEventListener('input', () => {
      const n = state.overrides.nodes[state.selectedNodeId]; if (!n) return;
      const val = el.nodeColorHex.value.trim();
      n.color = val || null;
      if (/^#[0-9a-f]{6}$/i.test(val)) el.nodeColorPicker.value = val;
      setDirty(true);
      pushOverridesLive();
    });
    el.clearNodeColorBtn.addEventListener('click', () => {
      const n = state.overrides.nodes[state.selectedNodeId]; if (!n) return;
      n.color = null;
      el.nodeColorHex.value = '';
      setDirty(true);
      pushOverridesLive();
    });
    document.querySelectorAll('.swatch').forEach((btn) => {
      btn.addEventListener('click', () => {
        const n = state.overrides.nodes[state.selectedNodeId]; if (!n) return;
        const col = btn.dataset.color || '#F8FAFC';
        n.color = col;
        el.nodeColorPicker.value = col;
        el.nodeColorHex.value = col;
        setDirty(true);
        pushOverridesLive();
      });
    });

    el.nodeVisibleCheck.addEventListener('change', () => {
      const n = state.overrides.nodes[state.selectedNodeId]; if (!n) return;
      n.visible = el.nodeVisibleCheck.checked;
      setDirty(true);
      renderNodeList();
      pushOverridesLive();
    });

    // Camera controls
    bindPair(el.camPanXRange, el.camPanXNum, (v) => { state.overrides.camera.panX = round2(clamp(v, -5000, 5000)); syncCameraUI(); });
    bindPair(el.camPanYRange, el.camPanYNum, (v) => { state.overrides.camera.panY = round2(clamp(v, -5000, 5000)); syncCameraUI(); });
    bindPair(el.camZoomRange, el.camZoomNum, (v) => { state.overrides.camera.zoomOffset = round2(clamp(v, -0.9, 4)); syncCameraUI(); });
    bindPair(el.camRollRange, el.camRollNum, (v) => { state.overrides.camera.rollDeg = round2(clamp(v, -180, 180)); syncCameraUI(); });

    el.resetCameraBtn.addEventListener('click', () => {
      state.overrides.camera = { zoomOffset: 0, panX: 0, panY: 0, rollDeg: 0 };
      syncCameraUI();
      setDirty(true);
      pushOverridesLive();
    });

    // Transport controls
    el.playPauseBtn.addEventListener('click', () => setPlaying(!state.playing));
    el.jumpStartBtn.addEventListener('click', () => { state.time = 0; pushTimeLive(); });
    el.prevFrameBtn.addEventListener('click', () => { state.time = clamp(state.time - 1 / state.fps, 0, state.duration); pushTimeLive(); });
    el.nextFrameBtn.addEventListener('click', () => { state.time = clamp(state.time + 1 / state.fps, 0, state.duration); pushTimeLive(); });
    el.speedBtn.addEventListener('click', () => {
      state.speed = state.speed === 1.0 ? 0.5 : 1.0;
      el.speedBtn.textContent = `${state.speed.toFixed(1)}x`;
    });
    el.timeScrubber.addEventListener('input', () => {
      state.time = clamp(Number(el.timeScrubber.value) || 0, 0, state.duration);
      pushTimeLive();
    });

    // Stage pointer & wheel
    el.stagePointerLayer.addEventListener('pointerdown', onStagePointerDown);
    el.stagePointerLayer.addEventListener('pointermove', onStagePointerMove);
    el.stagePointerLayer.addEventListener('pointerup', onStagePointerUp);
    el.stagePointerLayer.addEventListener('pointercancel', onStagePointerUp);
    el.stagePointerLayer.addEventListener('wheel', onStageWheel, { passive: false });

    // Iframe load + postMessage metadata sync
    el.sceneIframe.addEventListener('load', () => {
      if (!state.currentScene) return;
      postToIframe({ type: 'getMeta' });
      pushOverridesLive();
      pushTimeLive();
    });

    window.addEventListener('message', (ev) => {
      const d = ev && ev.data;
      if (!d || typeof d !== 'object' || d.type !== 'meta') return;
      if (Number(d.duration) > 0) state.duration = Number(d.duration);
      if (Number(d.width) > 0) state.width = Number(d.width);
      if (Number(d.height) > 0) state.height = Number(d.height);
      if (Array.isArray(d.nodes)) {
        let added = false;
        d.nodes.forEach((item) => {
          if (!item || !item.id || state.overrides.nodes[item.id]) return;
          state.overrides.nodes[item.id] = {
            label: item.label || item.id,
            dx: 0, dy: 0, scale: 1.0, rotDeg: 0,
            text: item.text ?? null, color: null, visible: true,
          };
          added = true;
        });
        if (added) {
          if (!state.selectedNodeId) state.selectedNodeId = Object.keys(state.overrides.nodes)[0] || null;
          renderNodeList();
        }
      }
      syncSceneMetaUI();
    });

    // Keyboard shortcuts (ignore when typing in inputs)
    window.addEventListener('keydown', (ev) => {
      if ((ev.metaKey || ev.ctrlKey) && ev.key.toLowerCase() === 's') {
        ev.preventDefault();
        saveOverridesNow(false);
        return;
      }
      const tag = (ev.target && ev.target.tagName) || '';
      if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT') return;
      if (ev.code === 'Space') {
        ev.preventDefault();
        setPlaying(!state.playing);
      } else if (ev.key === 'ArrowRight' || ev.key === 'ArrowLeft') {
        ev.preventDefault();
        const dir = ev.key === 'ArrowRight' ? 1 : -1;
        const delta = ev.shiftKey ? 0.5 : (1 / state.fps);
        state.time = clamp(state.time + dir * delta, 0, state.duration);
        pushTimeLive();
      }
    });

    if (typeof ResizeObserver !== 'undefined') {
      new ResizeObserver(updateStageSizing).observe(el.stageViewport);
    }
    window.addEventListener('resize', updateStageSizing);
  }

  // Boot
  wireEvents();
  updateStageSizing();
  syncSceneMetaUI();
  syncCameraUI();
  renderNodeList();
  pushTimeLive();
  loadScenesList();
})();
