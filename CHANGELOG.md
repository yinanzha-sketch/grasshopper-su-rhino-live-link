# Changelog

All notable changes to this project are documented in this file.

## v1.1.0 — 2026-12-17

- **Rhino → SU**: `SuLinkRhino` pushes the selected Rhino document objects
  (Brep / Surface / Extrusion / Mesh / Curve / Point / block instances) straight into
  SketchUp. Geometry lands in its own `RH_Selection` root group, so it never wipes
  `GH_*` groups and vice versa.
- `SuLinkRhinoLive` toggles auto-push when the Rhino selection changes.
- Rhino materials / object colours / layer colours are carried over as RGBA payloads.
- `rhino_to_su.py` added to `bridge/` and embedded into `GhSuLink.rhp`.
- `SuLinkStatus` now reports the RH → SU state as well.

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
