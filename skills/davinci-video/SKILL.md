---
name: davinci-video
description: "Handle an explicit DaVinci/Resolve editing request for a Sadeq Studio project via verified OpenTimelineIO (.otio) file handoff, without claiming an unsupported live DaVinci scripting bridge."
---

# DaVinci Resolve handoff (OpenTimelineIO `.otio`)

Read [the execution contract](../sadeq-studio/references/execution.md) first to resolve the existing runtime/project and preserve independent works. Read the relevant source context before proposing edits. Only apply when the user explicitly requests DaVinci Resolve handoff.

## What IS supported (honest file handoff)

Sadeq Studio ships a pure-Python **OpenTimelineIO (`.otio`, `OTIO_SCHEMA: "Timeline.1"`) exporter** (`otio_export.py` and MCP tool `export_otio`):

- Exports the exact work to a validated `.otio` file written **strictly inside `<SADEQ_DATA_DIR>/<project_id>/exports/`** (never next to source media; originals remain 100% read-only).
- Includes:
  - **V1 — A-Roll:** Exact `RationalTime` source ranges, `LinearTimeWarp.1` speed effects, `Transition.1` bridges, and clip metadata (`camera`, `color`, `transitionOut`, `sourceMacroId`).
  - **V2 — B-Roll & PiP:** Positioned `v2_clips` with `cutaway`/`pip` and `pipRect` metadata.
  - **A1 — Source Speech:** Frame-locked to V1 with J/L-cut `audioLeadMs`/`audioLagMs` offsets applied cleanly.
  - **A2 — Voiceover**, **A3 — Music Bed**, and **A4 — SFX** (clips + exact-frame SFX markers).
  - **Timeline Markers:** `caption_track` phrases (with Arabic/BiDi text and emphasis words), `edit_spec` beat macros, and independent visual `layers` so the Resolve editor has exact timecodes and notes.
- Instruct the user to import the exported `.otio` file manually in DaVinci Resolve (**File → Import → Timeline…**).

## What is NOT connected (strict honesty)

- Sadeq Studio does **not** ship a live DaVinci Resolve scripting bridge, Fusion template injector, or live Resolve RPC/MCP connection.
- Never claim that an edit was pushed directly into a running DaVinci Resolve project or timeline unless separate verified Resolve tools actually exist and were authorized in the session.
- Never silently render an MP4 and call it an editable Resolve timeline; export the `.otio` file (and optionally an MP4 reference only if requested).
- Do not modify unrelated Resolve projects, buy licenses, or install third-party Resolve editions. The local Sadeq Studio editor (`editor_url`) remains available for immediate in-Studio manual finishing.
