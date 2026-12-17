# Changelog

All notable changes to this project are documented in this file.

## v1.0.0 — 2026-11-29

- Bidirectional live link between Grasshopper / Rhino and SketchUp.
- **GH → SU**: `SuLinkPush` pushes the selected GH components; `SuLinkLive` optionally
  pushes every solution (off by default).
- **SU → Rhino**: selection polling (0.35 s) rebuilds the `SU_Selection` layer in Rhino;
  supports groups / components / meshes and edge-only selections.
- Native SketchUp material mapping and face splitting for polygons beyond the 0.05 mm
  planar tolerance.
- Coordinate alignment (`SuLinkAlign`, `align_su.py`) with persistent calibration.
- Packaged as:
  - Rhino 8 plugin `GhSuLink.rhp` (auto-starts the SU → Rhino listener),
  - SketchUp plugin `gh_sync_su` (auto-starts both watchers),
  - Python bridge scripts and an AI skill package (`ai-skill/gh-su-live-link/`).
