# Changelog

All notable changes to this project are documented in this file.

## Unreleased

- **Fresh Rhino no longer re-imports the previous SketchUp push**: on launch the
  SU->Rhino listener treated the `~/gh_sync_selection.json` left by the last
  session as a new push (`last_mtime` started as `None`) and rebuilt it into the
  empty document. `register()` now stamps the existing file's mtime as already
  seen (same as the grid file), so only a push made after Rhino starts imports.
  `SuLinkOn` passes `SU_TO_GH_REPLAY_PENDING=True` so starting the listener by
  hand still picks up a push that landed while it was off.

## v1.5.1 — 2026-12-19

- **Grid matching reworked for real project grids**: instead of requiring equal
  axis counts, both axis families are now matched by a translation search on their
  common axes (partial overlap, extra/missing axes and duplicate lines are fine),
  across the four quarter-turn layouts. SketchUp exports are split by z plane
  (a model can carry several grids, e.g. basement -45 m and parking +5 m), stub
  axes shorter than 20% of the longest axis (bubble circles, text, border ticks)
  are dropped, and the grid overlay on `SU_Grid` only draws the matched level.
- **Rhino local grid candidates**: every layer whose name looks like a grid
  (`轴网 / 轴线 / AXIS / GRID`, e.g. `A-ANNO-AXIS`, `old grid`) is solved on its
  own instead of being merged; candidates are ranked by how well the transformed
  SU grid covers the Rhino grid **and** the Rhino model bounding box (`_model_bbox`,
  grid/SU layers excluded), which resolves periodic-bay shifts and picks the right
  plane/layer. `dz` comes from the matched plane's z.
- Verified offline against the real 莆田旅游集散中心 export: `A-ANNO-AXIS` wins with
  8×33 matched axes (264 intersections, RMS 0.002 mm, rot -22.522°, dz 5500);
  stale `old grid` is rejected. Regression tests updated (`test_grid.py`,
  `test_grid_flow.py`).

## v1.5.0 — 2026-12-19

- **Axis-grid alignment as a front step (轴网对位)**: SketchUp now exports its own
  axis grid before any model geometry travels. `grid_push.rb` reads axis lines from
  edges on layers / groups / components named like a grid (`轴网 / 轴线 / AXIS / GRID`,
  or the current selection as a fallback) and writes `~/gh_sync_grid.json`
  (segments in mm, model untouched, any grid orientation supported).
- **Rhino compares it with the local grid**: `su_to_gh.py` extracts the local grid
  (selected curves, or layers named like a grid), finds both grids' own axis
  directions, pairs intersections (0°/90°/180°/270° layouts), fits scale + Z rotation
  + translation by least squares, and reports RMS / max residual. Calibration is
  saved only when RMS ≤ 5 mm; the SketchUp grid is drawn on layer `SU_Grid` in the
  solved position for a visual overlay, and the result is mirrored to
  `~/gh_sync_grid_result.json` for the SketchUp side.
- **New entry points**: SketchUp toolbar button **轴网对位** (+ menu items
  `Export Grid for Alignment` / `Show Grid Alignment Result`), Rhino command
  `SuLinkGrid` (re-run, honours a local-grid selection), and `SuLinkAlign` now also
  prints the grid status. `SuLinkOff`/auto watcher pick up new grid exports
  automatically.
- **New icons/toolbar**: 9th button `grid` in the shared toolbar (IconGen regenerated
  `GhSuLink.rui` + SketchUp icons); `SU_Grid` is excluded from `doctor()` /
  `find_matches()` bounding boxes.
- Docs updated (`docs/ai-skill.md`, `docs/manual.md`, `README.md`).

## v1.4.0 — 2026-12-19

- **SU → Rhino keeps groups and components**: SketchUp groups now rebuild as Rhino
  groups (`GroupTable.Add` + `AddToGroup`, uid-tracked and reused) instead of loose
  meshes on the layer; SketchUp components become real Rhino **block definitions**
  (`InstanceDefinitionTable.Add` / `ModifyGeometry`) + **block instances**
  (`AddInstanceObject`), one shared definition per SketchUp component definition,
  with nested components as `InstanceReferenceGeometry` inside the definition.
  Placements come from the SketchUp transform; calibration is multiplied onto the
  instance placement so definition geometry stays in local mm.
- **Rhino → SU keeps blocks and groups**: `rhino_to_su.py` exports `definitions`
  (block definitions, nested blocks included) plus `block` / `group` payload objects;
  `server.rb` rebuilds shared SketchUp component definitions (marker
  `gh_sync|rh_def`, cleared and refreshed on re-push) and groups with their children.
  Nested block references returned as `InstanceReferenceGeometry` are handled too.
- **Older payloads stay compatible**: component nodes without `transform` and
  flat payloads without `definitions` fall back to the previous behaviour.
- Docs updated (`docs/ai-skill.md`, `docs/manual.md`, `README.md`).

## v1.3.0 — 2026-12-19

- **SketchUp toolbar**: new `GhSuLink` toolbar for SketchUp (`gh_sync_su/toolbar.rb`)
  with the same 8 icons in the same order as the Rhino toolbar — status, align,
  Rhino → SU, GH → SU, push selection, remember materials, listen on, listen off —
  each wired to the SketchUp side of the link:
  - 状态 / 校准: messagebox report (calibration read from `~/gh_sync_align.json`,
    with a stale-source warning when it was calibrated for another `.skp`).
  - Rhino → SU: Import Now; GH → SU: toggle the payload file watcher
    (`GHSyncSUAuto.start_file_watch` / `stop_file_watch`).
  - 推送选区: one-shot `SelectionPush.push`; 材质记忆: `remember_materials`.
  - 监听 开 / 关: start / stop the SU → Rhino selection watcher.
- **Icons**: `rhino_plugin/tools/IconGen` gained `--su-icons <dir>`, exporting the
  same primitives as 24px SVGs (`status.svg` … `listen_off.svg`) into
  `sketchup-plugin/gh_sync_su/icons/` (arcs flattened for SketchUp's SVG renderer).
  Single source for both toolbars.
- **Wiring**: `main.rb` and `zz_gh_sync_autostart.rb` load the toolbar,
  `GHSyncSUAuto` exposes `watching? / start_file_watch / stop_file_watch`,
  `Server.watching?` added, `install.py` / `install.bat` copy `toolbar.rb` + `icons/`.

## v1.2.0 — 2026-12-19

- **Toolbar**: new `GhSuLink` Rhino toolbar with 8 icon buttons (status, align,
  Rhino → SU, GH → SU, Rhino auto, GH auto, listen on, listen off), defined by
  `GhSuLink.rui` (light/dark SVG + 16/24/32 PNG strips). Icons and RUI are generated
  by `rhino-plugin/tools/IconGen`.
- **Install fix**: copying `.rhp` into `Plug-ins\` alone is not enough — Rhino only
  loads a plug-in registered under `HKCU\Software\McNeel\Rhinoceros\8.0\Plug-Ins\<guid>`.
  `install.bat` now writes that key (with `LoadMode=1` and `RuiFile`); `uninstall.bat`
  removes it.
- **Runtime**: plugin retargeted from `net7.0-windows` to `net8.0-windows` and now
  references `System\netcore\RhinoCommon.dll`, matching Rhino 8.20–8.35 (default .NET 8).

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
