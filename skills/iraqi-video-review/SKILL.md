---
name: iraqi-video-review
description: "Review a Sadeq Studio video for its actual Iraqi audience and goal using visible evidence and observed results, without claiming calibrated virality probabilities."
---

# Iraqi review

Read [the execution contract](../sadeq-studio/references/execution.md) first to resolve the existing runtime/project and preserve independent works. Read the relevant source context before proposing edits. Read [the review protocol](../sadeq-studio/references/iraqi-review.md) and [research notes](../sadeq-studio/references/research-notes.md). Use the existing Iraqi-market panel with platform, paid/organic, objective, segment/location and reviewed transcript/draft text. The local review job samples the matching export or labels source-plus-planned-overlay evidence; it measures technical audio, not intelligibility/listening.

Grade only evidenced criteria and keep unknowns/coverage explicit. Current editorial weights are not Iraqi-trained coefficients; score is not viral probability, expected views or guaranteed sales. Never invent a trend, posting hour, price, warranty, COD or audience assumption. Keep proposals separate from applied edits and retain the original work. Apply an explicitly requested fix via fresh timeline-edit context.

When real results are supplied, record exact export/post/account, platform/distribution/objective/audience/location, Baghdad publication time, observation age and actually known metrics. Blank is unknown, zero an observed zero. Compare like cohorts only; attention is not conversion. Record approved learnings in this project's memory. No automatic publication, scrape or trained predictor is connected.

## Interactive Timestamped Review & Revision Loop (`/review/<pid>/<wid>`)

Every exported work also has a local Arabic RTL Timestamped Review Page at `http://127.0.0.1:8794/review/<pid>/<wid>` where Sadeq can scrub frame-by-frame, compare export versions side-by-side, pin `(x%, y%)` notes by category (`كابشن`, `كارت وموشن`, `صوت وSFX`, `قص وتوقيت`, `ألوان وعزل`, `عام`), approve a version locally, or download the MP4. When Sadeq asks to act on his review notes:
1. Call `get_review_notes` (`GET /api/review/<pid>/<wid>`) to read open notes with auto-resolved clip/`source_t`/caption/beat/layer context and `agent_brief`. Also run `audit_transcript` if any note flags ASR errors or Whisper hallucinations, and `qa_check_export` to inspect technical BT.709/black/freeze/loudness/color checks.
2. Apply only the requested fixes via `patch_beat` or `compile_edit_spec` (with fresh conflict tokens, preserving `locked: true` layers and source media read-only).
3. Run `render_preflight_sheet` → `export_work` → `qa_check_export` → `resolve_review_notes` with a concise resolution summary, and return the same `review_url` for side-by-side verification.
