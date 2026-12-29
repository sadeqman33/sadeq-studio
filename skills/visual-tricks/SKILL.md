---
name: visual-tricks
description: "Reverse-engineer, self-train via 4-sensor visual diff (`v1 -> v2 -> v3 >= 88%`), and reuse crystallized 60fps 180-degree-shutter visual editing tricks (`studio_tricks_kit.js`) in Sadeq Studio."
---

# Sadeq Studio Visual-Trick Gym & Reusable Tricks Library

Use this skill whenever the user wants Sadeq Studio to **learn a new visual editing trick** from a reference video (closed-loop self-training) OR **reuse any already-mastered trick** in a new Arabic or English project at `60fps` with `180°` optical shutter motion blur.

## 1. Reusable Permanent Tricks Library (`/studio/studio_tricks_kit.js`)

Served automatically by `render_shutter_3d.mjs` at `/studio/studio_tricks_kit.js` alongside `/studio/ae_motion_kit.js` (v2.2.0) and `/studio/studio_textures.js`. Load in any scene HTML:

```html
<script src="/studio/ae_motion_kit.js"></script>
<script src="/studio/studio_textures.js"></script>
<script src="/studio/studio_tricks_kit.js"></script>
```

### Mastered Modules (`window.StudioTricks` v1.0.0)
1. **Viewfinder & Clap Radial Burst:** `StudioTricks.drawRawViewfinderAndClapBurst(ctx, W, H, rawImg, t, opts)`
2. **True Dual-Z 3D 10-Card Cylindrical Carousel:** `StudioTricks.drawCylinder3DCardCarousel(ctx, W, H, bgImg, speakerCutout, cardImgs, t, opts)` — splits cards across `Z < 0` behind the live cutout and `Z >= 0` in front of the torso, with Face-Tracking HUD and behind-head 3D extruded typography.
3. **Head Pop-Out Split-Stage Card:** `StudioTricks.drawHeadPopoutSplitStage(ctx, W, H, speakerCutout, t, opts)` — Pass 1 clips torso/arms cleanly inside a warm rounded textured lower card (`cardTopY ≈ 1230`); Pass 2 draws the speaker's head/hair crown unclipped `~135px` above the card border onto the upper graphic stage.
4. **Live 4-Track Mini-NLE Timeline:** `StudioTricks.drawLiveMiniNLETimeline(ctx, W, H, thumbImgs, t, spec)` — sweeping vertical playhead populating clip thumbnails, caption pills, icon badges, and animated waveform.
5. **Dot-Ring Burst Typography & Live Prompt Restyle Chat:** `StudioTricks.drawDotRingBurstTypography(...)` and `StudioTricks.drawLivePromptRestyleChat(...)`.
6. **Torn-Paper Scrapbook & Ransom Collage:** `StudioTricks.drawTornPaperRansomCollage(ctx, W, H, speakerCutout, polaroids, t, spec)` — procedural deckled paper tear edges, halftone dots, tilted Polaroids, `8px` white die-cut sticker outline around the live speaker cutout, and foreground waist torn-paper strip (`Z = 3`).
7. **Real Three.js PBR Dual-Z 3D Helical Ribbon Wrap:** `StudioTricks.createHelical3DRibbonRig(THREE, W, H)` + `StudioTricks.drawHelical3DRibbonWrap(...)` — uses hardware WebGL clipping planes (`z <= 0` back pass behind speaker, `z >= 0` front coils in front of waist/knees).
8. **3-Layer 3D Pocket Folder Clip Drop, 2x2 Brand Skill Bento & 3D Floating Raw-vs-Edited Tablets:** `draw3DPocketFolderClipDrop`, `drawClaudeSkillChatCard`, `drawBrandSkillBento2x2`, `create3DTabletsRig` + `draw3DRawVsEditedTablets`, and `drawNumberedPromptGrid5x2`.

## 2. Training a New Visual Trick (`workflow.py train-trick`)

1. Slice the reference trick window (`start_sec .. end_sec`) and inspect the actual reference video first.
2. Extract clean talking speaker cutouts per continuous camera shot via `workflow.py cutout-pro` (`pro_matting_engine.py v3.0`) — **never** run a single Frame-0 `SAM 2.1` track across a camera framing jump-cut.
3. Render Attempt `v1`, evaluate via:
   ```bash
   python3 workflow.py train-trick --ref ref_trick.mp4 --attempt v1.mp4 \
     --trick-id <slug> --iteration 1 --head-popout --z-occlusion --out-dir <dir>
   ```
4. Inspect BOTH `diagnosed_mistakes` AND the 4-row `diff_<slug>_v1.png` (`REF | ATTEMPT | SOBEL EDGE OVERLAY | L1 HEATMAP`), apply every geometric/Z-depth/timing prescription, and re-run `v2` / `v3` until `overall_score >= 88.0% PASS`.
5. Save mastered trick into `<SADEQ_DATA_DIR>/studio-memory/learned_tricks_catalog.json` (`--save-catalog`) and view anytime via `python3 workflow.py tricks-catalog --render-html catalog.html`.
