"""SketchUp -> Grasshopper: receive the selection pushed from SketchUp.

The SketchUp plugin (gh_sync_su/selection_push.rb) exports the current
selection to ~/gh_sync_selection.json.  This module watches that file and
rebuilds the geometry on the layer "SU_Selection" in the active Rhino
document.

A Grasshopper Geometry Pipeline pointed at that layer then treats SketchUp
geometry as live input: move something in SketchUp, the pipeline re-solves.

Pushes accumulate: every SketchUp entity carries a stable id (uid) that is
stored on the Rhino objects it produced (UserString "su_uid").  A push only
replaces the objects whose uid is part of that push - everything pushed in
earlier selections stays on the layer.  Re-selecting the same entity in
SketchUp (after editing it) therefore refreshes just that entity.  A payload
without uids (older SketchUp plug-in) falls back to a full replace, and
clear_pushed() empties the layer on demand.
"""

import json
import math
import os
import time

import Rhino
import System

PATH = os.path.join(os.path.expanduser('~'), 'gh_sync_selection.json')
ALIGN_PATH = os.path.join(os.path.expanduser('~'), 'gh_sync_align.json')
GRID_PATH = os.path.join(os.path.expanduser('~'), 'gh_sync_grid.json')
GRID_RESULT_PATH = os.path.join(os.path.expanduser('~'), 'gh_sync_grid_result.json')
SLOT_KEY = 'su_to_gh'
LAYER_NAME = 'SU_Selection'
GRID_LAYER = 'SU_Grid'   # SketchUp axis grid drawn for visual comparison
GRID_KEYWORDS = ('轴网', '轴網', '轴线', '軸線', 'axis', 'axes', 'grid', 'gridline')
GRID_RMS_TOL = 5.0       # mm, a grid pairing must fit at least this well to be saved
GRID_WARN_TOL = 2.0      # mm, above this the residual is reported as a warning
TICK_MS = 200            # WinForms timer interval
AUTO_FRAME = True        # frame the layer when it is off screen
AUTORUN = True

# Similarity transform applied to every pushed vertex: scale, then rotate
# about world Z, then translate. SketchUp and Rhino often sit on different
# model origins even when they describe the same building, so the offset is
# calibrated once and persisted instead of being typed in every session.
_ALIGN_DEFAULT = {'dx': 0.0, 'dy': 0.0, 'dz': 0.0, 'rot': 0.0, 'scale': 1.0}
_align = dict(_ALIGN_DEFAULT)
_align_mtime = [None]

_state = {
    'last_mtime': None,
    'imports': 0,
    'objects': 0,
    'replaced': 0,
    'kept': 0,
    'faces': 0,
    'curves': 0,
    'groups': 0,
    'blocks': 0,
    'framed': 0,
    'error': None,
    'source': None,
    'bbox': None,
    'grid_mtime': None,
    'grid_rms': None,
    'grid_report': None,
}


# --------------------------------------------------------------------------- #
# alignment
# --------------------------------------------------------------------------- #

def load_align(force=False):
    """Read the calibration file, re-reading only when it changed on disk."""
    global _align
    try:
        mtime = os.path.getmtime(ALIGN_PATH)
    except OSError:
        if _align != _ALIGN_DEFAULT:
            _align = dict(_ALIGN_DEFAULT)
        _align_mtime[0] = None
        return _align

    if not force and _align_mtime[0] == mtime:
        return _align

    try:
        handle = open(ALIGN_PATH, 'rb')
        try:
            data = json.loads(handle.read())
        finally:
            handle.close()
        merged = dict(data) if isinstance(data, dict) else {}
        merged.update({
            'dx': float(data.get('dx', 0.0)),
            'dy': float(data.get('dy', 0.0)),
            'dz': float(data.get('dz', 0.0)),
            'rot': float(data.get('rot', 0.0)),
            'scale': float(data.get('scale', 1.0)) or 1.0,
            'source': data.get('source') or '',
        })
        _align = merged
        _align_mtime[0] = mtime
    except Exception:
        # A half-written file must not break the import path.
        pass
    return _align


def save_align(values):
    global _align
    _align = dict(values)
    # Remember which .skp this offset was calibrated against. A different
    # model almost certainly needs a different offset, and silently reusing
    # the old one lands the geometry hundreds of metres away.
    if not _align.get('source'):
        _align['source'] = _state.get('source') or ''
    # Text mode on purpose: this file has to work under both IronPython 2
    # (SketchUp era runtime) and Rhino 8's CPython 3.
    handle = open(ALIGN_PATH, 'w')
    try:
        handle.write(json.dumps(_align, indent=2))
    finally:
        handle.close()
    _align_mtime[0] = os.path.getmtime(ALIGN_PATH)
    return dict(_align)


def _is_identity(a):
    return (abs(a['dx']) < 1e-9 and abs(a['dy']) < 1e-9 and abs(a['dz']) < 1e-9
            and abs(a['rot']) < 1e-12 and abs(a['scale'] - 1.0) < 1e-12)


def _transform_point(p, a):
    x, y, z = float(p[0]), float(p[1]), float(p[2])
    k = a['scale']
    if a['rot']:
        c = math.cos(a['rot'])
        s = math.sin(a['rot'])
        x, y = (x * c - y * s), (x * s + y * c)
    return (x * k + a['dx'], y * k + a['dy'], z * k + a['dz'])


def _apply_align(mesh):
    if _is_identity(_align):
        return mesh
    for i in range(mesh.Vertices.Count):
        v = mesh.Vertices[i]
        x, y, z = _transform_point((v.X, v.Y, v.Z), _align)
        mesh.Vertices.SetVertex(i, x, y, z)
    mesh.Normals.ComputeNormals()
    return mesh


def _box_centre(box):
    return ((box[0][0] + box[1][0]) * 0.5,
            (box[0][1] + box[1][1]) * 0.5,
            (box[0][2] + box[1][2]) * 0.5)


def _norm_path(p):
    return (p or '').replace('\\', '/').strip().lower()


def align_source_warning():
    """Non-empty when the stored offset came from a different .skp."""
    a = load_align()
    saved = _norm_path(a.get('source'))
    current = _norm_path(_state.get('source'))
    if not saved or not current or saved == current:
        return ''
    return ('align was calibrated for another model:\n'
            '  saved  : %s\n'
            '  current: %s\n'
            '  -> re-run align_su.py, otherwise the geometry lands in the wrong place'
            % (a.get('source'), _state.get('source')))


def align_status():
    a = load_align()
    text = ('align  dx=%.3f dy=%.3f dz=%.3f rot=%.4f rad scale=%.6f  (%s)'
            % (a['dx'], a['dy'], a['dz'], a['rot'], a['scale'],
               'identity' if _is_identity(a) else ALIGN_PATH))
    warning = align_source_warning()
    return text + ('\n  ! ' + warning.replace('\n', '\n  ') if warning else '')


def set_align(dx=0.0, dy=0.0, dz=0.0, rot=0.0, scale=1.0):
    return save_align({'dx': float(dx), 'dy': float(dy), 'dz': float(dz),
                       'rot': float(rot), 'scale': float(scale)})


def reset_align():
    try:
        os.remove(ALIGN_PATH)
    except OSError:
        pass
    return save_align(dict(_ALIGN_DEFAULT))


# --------------------------------------------------------------------------- #
# grid alignment (front step): SketchUp axis grid vs local Rhino axis grid
# --------------------------------------------------------------------------- #

def _grid_keyword(name):
    text = (_text(name) or '').lower()
    return any(k in text for k in GRID_KEYWORDS)


def _grid_cluster(points, merge_tol=2.0):
    """Merge (pos, length, z) samples that lie within merge_tol of each other.

    Returns dicts sorted by position with length-weighted mean position, total
    length and mean z, so one axis line built from several segments reads as
    a single axis.
    """
    out = []
    if not points:
        return out
    items = sorted(points, key=lambda p: p[0])
    cluster = [items[0]]
    for p in items[1:]:
        if abs(p[0] - cluster[-1][0]) <= merge_tol:
            cluster.append(p)
        else:
            out.append(cluster)
            cluster = [p]
    out.append(cluster)
    axes = []
    for grp in out:
        total = sum(float(p[1]) for p in grp) or 1.0
        pos = sum(float(p[0]) * float(p[1]) for p in grp) / total
        z = sum(float(p[2]) * float(p[1]) for p in grp) / total
        axes.append({'pos': pos, 'length': total, 'z': z, 'lines': len(grp)})
    return axes


def _grid_dir_clusters(items, ang_tol):
    """Cluster undirected direction angles (radians in [0, pi), length-weighted).

    Directions are doubled before clustering so 0 and pi (the same line
    direction) meet, then the weighted mean angle of each cluster is taken.
    Returns [(angle_in_[0,pi), total_length), ...].
    """
    two_pi = 2.0 * math.pi
    if not items:
        return []
    pts = sorted((((2.0 * a) % two_pi, w) for a, w in items), key=lambda t: t[0])
    clusters = []
    cur = [pts[0]]
    for p in pts[1:]:
        if p[0] - cur[-1][0] <= 2.0 * ang_tol:
            cur.append(p)
        else:
            clusters.append(cur)
            cur = [p]
    clusters.append(cur)
    if len(clusters) > 1 and (clusters[0][0][0] + two_pi - clusters[-1][-1][0]) <= 2.0 * ang_tol:
        clusters[0] = clusters[-1] + clusters[0]
        clusters.pop()
    out = []
    for cl in clusters:
        wsum = sum(w for _a, w in cl) or 1.0
        ref = cl[0][0]
        acc = 0.0
        for a2, w in cl:
            d = a2 - ref
            if d > math.pi:
                d -= two_pi
            if d < -math.pi:
                d += two_pi
            acc += (ref + d) * w
        mean2 = (acc / wsum) % two_pi
        out.append(((mean2 * 0.5) % math.pi, wsum))
    return out


def _grid_frame(raw, ang_tol=0.01):
    """Orientation of the grid's own axis frame, or None when undetermined.

    Axis grids are often drawn rotated in the model (a site plan at an angle),
    so neither file can be assumed to sit on world X/Y.  The heaviest
    direction cluster gives the frame's u axis; every later projection uses
    that frame, and the solved rotation is converted back to world angles.
    """
    items = []
    for s in raw:
        dx = s[3] - s[0]
        dy = s[4] - s[1]
        length = math.sqrt(dx * dx + dy * dy)
        if length < 1.0:
            continue
        items.append((math.atan2(dy, dx) % math.pi, length))
    clusters = _grid_dir_clusters(items, ang_tol)
    if not clusters:
        return None
    phi = max(clusters, key=lambda t: t[1])[0]
    return phi


def _grid_raw(segments):
    raw = []
    for seg in segments or []:
        try:
            p0, p1 = seg[0], seg[1]
            raw.append((float(p0[0]), float(p0[1]),
                        float(p0[2]) if len(p0) > 2 else 0.0,
                        float(p1[0]), float(p1[1]),
                        float(p1[2]) if len(p1) > 2 else 0.0))
        except Exception:
            continue
    return raw


def _grid_project(raw, phi):
    """Project raw segments into the grid frame (u, v) -> 2D endpoint pairs."""
    c = math.cos(phi)
    s = math.sin(phi)
    out = []
    for x0, y0, _z0, x1, y1, _z1 in raw:
        out.append(((x0 * c + y0 * s, -x0 * s + y0 * c),
                    (x1 * c + y1 * s, -x1 * s + y1 * c)))
    return out


def _grid_extract_axes(segments, ortho_tol=0.01, merge_tol=2.0):
    """Raw segments -> axis lines in the grid's own frame.

    'x' holds axes constant in u (parallel to v); 'y' holds axes constant in
    v (parallel to u).  'frame' is the frame's rotation from world X (0 for
    an axis-aligned model); positions are along u / v, not world X / Y.
    Segments that run along neither grid direction are counted in 'skipped'.
    """
    raw = _grid_raw(segments)
    info = {'x': [], 'y': [], 'skipped': 0, 'total': len(raw), 'frame': 0.0}
    if not raw:
        return info
    phi = _grid_frame(raw)
    if phi is None:
        return info
    info['frame'] = phi

    c = math.cos(phi)
    s = math.sin(phi)
    vertical = []    # constant u position (lines running along v)
    horizontal = []  # constant v position (lines running along u)
    skipped = 0
    for x0, y0, z0, x1, y1, z1 in raw:
        u0 = x0 * c + y0 * s
        v0 = -x0 * s + y0 * c
        u1 = x1 * c + y1 * s
        v1 = -x1 * s + y1 * c
        du = u1 - u0
        dv = v1 - v0
        length = math.sqrt(du * du + dv * dv)
        if length < 1.0:
            continue
        if abs(dv) <= ortho_tol * length:
            horizontal.append(((v0 + v1) * 0.5, length, (z0 + z1) * 0.5))
        elif abs(du) <= ortho_tol * length:
            vertical.append(((u0 + u1) * 0.5, length, (z0 + z1) * 0.5))
        else:
            skipped += 1
    info['x'] = _grid_cluster(vertical, merge_tol)
    info['y'] = _grid_cluster(horizontal, merge_tol)
    info['skipped'] = skipped
    return info


def _grid_fit(pairs, fixed_scale=None):
    """Least-squares 2D similarity q ~= s * R(rot) * p + t (no SVD needed).

    Maximising sum(q' . R p') over the centred point sets gives the rotation
    directly from the summed dot/cross products.  Returns None when the
    points carry no spread (all identical).
    """
    n = len(pairs)
    if n < 2:
        return None
    pbar_x = sum(float(p[0]) for p, _q in pairs) / float(n)
    pbar_y = sum(float(p[1]) for p, _q in pairs) / float(n)
    qbar_x = sum(float(q[0]) for _p, q in pairs) / float(n)
    qbar_y = sum(float(q[1]) for _p, q in pairs) / float(n)
    a = 0.0
    b = 0.0
    norm_p = 0.0
    for p, q in pairs:
        px = float(p[0]) - pbar_x
        py = float(p[1]) - pbar_y
        qx = float(q[0]) - qbar_x
        qy = float(q[1]) - qbar_y
        a += px * qx + py * qy
        b += px * qy - py * qx
        norm_p += px * px + py * py
    if norm_p < 1e-9:
        return None
    rot = math.atan2(b, a)
    if fixed_scale is None:
        scale = math.sqrt(a * a + b * b) / norm_p
    else:
        scale = float(fixed_scale)
    c = math.cos(rot)
    s = math.sin(rot)
    dx = qbar_x - scale * (c * pbar_x - s * pbar_y)
    dy = qbar_y - scale * (s * pbar_x + c * pbar_y)
    res = []
    for p, q in pairs:
        x = scale * (c * float(p[0]) - s * float(p[1])) + dx
        y = scale * (s * float(p[0]) + c * float(p[1])) + dy
        res.append(math.sqrt((x - float(q[0])) ** 2 + (y - float(q[1])) ** 2))
    rms = math.sqrt(sum(r * r for r in res) / float(n))
    return {'scale': scale, 'rot': rot, 'dx': dx, 'dy': dy,
            'rms': rms, 'max': max(res), 'residuals': res, 'count': n}


GRID_MATCH_TOL = 40.0    # mm: axis positions on both sides must agree this closely
GRID_MIN_MATCH = 2       # at least this many matched axes per direction
GRID_MIN_RATIO = 0.35    # ... and this share of the smaller side's axes
GRID_AXIS_KEEP = 0.2     # shorter than 20% of the longest axis = bubble/border debris


def _grid_bbox(points):
    if not points:
        return None
    xs = [p[0] for p in points]
    ys = [p[1] for p in points]
    return (min(xs), min(ys), max(xs), max(ys))


def _grid_overlap(a, b):
    """How much of the smaller grid's bounding box the other one covers (0..1)."""
    if not a or not b:
        return 0.0
    ix = min(a[2], b[2]) - max(a[0], b[0])
    iy = min(a[3], b[3]) - max(a[1], b[1])
    if ix <= 0.0 or iy <= 0.0:
        return 0.0
    amin = (a[2] - a[0]) * (a[3] - a[1])
    bmin = (b[2] - b[0]) * (b[3] - b[1])
    denom = min(amin, bmin)
    return (ix * iy) / denom if denom > 0.0 else 0.0


def _grid_clean_axes(axes):
    """Drop the stub axes that bubbles, labels and drawing borders produce.

    Real axes are drawn long; a grid bubble circle or the outline of a grid
    component contributes many short "axes" that would otherwise inflate the
    count and break the matching.  Relative to the longest axis of the same
    family, anything below GRID_AXIS_KEEP is debris.
    """
    out = dict(axes or {})
    for key in ('x', 'y'):
        arr = list((axes or {}).get(key) or [])
        if arr:
            longest = max(float(a['length']) for a in arr)
            if longest > 0.0:
                arr = [a for a in arr if float(a['length']) >= GRID_AXIS_KEEP * longest]
        out[key] = arr
    return out


def _grid_spacing(axes):
    ps = sorted(float(a['pos']) for a in axes or [])
    gaps = [ps[i + 1] - ps[i] for i in range(len(ps) - 1)]
    gaps = [g for g in gaps if g > 1.0]
    if not gaps:
        return None
    gaps.sort()
    return gaps[len(gaps) // 2]


def _grid_scale_candidates(su_axes, rh_axes, fixed_scale=None):
    if fixed_scale is not None:
        return [float(fixed_scale)]
    out = [1.0]
    for sa in (su_axes.get('x') or [], su_axes.get('y') or []):
        gs = _grid_spacing(sa)
        if not gs:
            continue
        for ra in (rh_axes.get('x') or [], rh_axes.get('y') or []):
            gr = _grid_spacing(ra)
            if not gr:
                continue
            ratio = gr / gs
            if ratio < 0.05 or ratio > 20.0:
                continue
            if abs(ratio - 1.0) <= 0.02:
                continue
            if all(abs(ratio - c) > 0.01 * c for c in out):
                out.append(ratio)
    return out


def _grid_match_1d(su_axes, rh_axes, sign, scale):
    """Match two families of parallel axes allowing partial overlap.

    p_rh ~= sign * scale * p_su + t.  The translation that puts the largest
    number of axes from both sides within GRID_MATCH_TOL wins; extra axes on
    either side (a bigger SU grid, a Rhino grid carrying only part of the
    axes, duplicate/old lines) are simply left unmatched.
    """
    if not su_axes or not rh_axes:
        return 0.0, []
    su_items = sorted((sign * scale * float(a['pos']), a) for a in su_axes)
    rh_items = sorted((float(a['pos']), a) for a in rh_axes)

    diffs = []
    for sv, _a in su_items:
        for rv, _b in rh_items:
            diffs.append(rv - sv)
    if not diffs:
        return 0.0, []
    diffs.sort()
    best_n = 0
    best_t = diffs[0]
    j = 0
    for i in range(len(diffs)):
        while diffs[i] - diffs[j] > 2.0 * GRID_MATCH_TOL:
            j += 1
        n = i - j + 1
        if n > best_n:
            best_n = n
            best_t = diffs[j + (i - j) // 2]

    used = [False] * len(rh_items)
    pairs = []
    for sv, sa in su_items:
        target = sv + best_t
        best = None
        for idx, (rv, rb) in enumerate(rh_items):
            if used[idx]:
                continue
            d = abs(rv - target)
            if d <= GRID_MATCH_TOL and (best is None or d < best[0]):
                best = (d, idx)
        if best is not None:
            used[best[1]] = True
            pairs.append((sa, rh_items[best[1]][1]))
    return best_t, pairs


# proper quarter-turn layouts between the two local grid frames:
# label -> (which SU family supplies rhino u', its sign, which supplies v', its sign)
_GRID_VARIANTS = [
    ('0°', 'u', 1.0, 'v', 1.0),
    ('+90°', 'v', -1.0, 'u', 1.0),
    ('-90°', 'v', 1.0, 'u', -1.0),
    ('180°', 'u', -1.0, 'v', -1.0),
]


def _grid_split_levels(segments, tol=1500.0):
    """Split exported segments into separate grid planes by their z level.

    One SketchUp model often carries several grids at once (a basement grid
    at -45 m, a parking grid at +5 m, tagged structure lines ...).  Mixing
    them would pair axes from different planes and shift the result by whole
    bays, so each plane is matched on its own.
    """
    groups = []
    for seg in segments or []:
        try:
            z0 = float(seg[0][2]) if len(seg[0]) > 2 else 0.0
            z1 = float(seg[1][2]) if len(seg[1]) > 2 else 0.0
        except Exception:
            z0 = z1 = 0.0
        # Vertical z lines (columns / axis markers) are not part of any grid
        # plane and must not pull the plane's z off.
        if abs(z1 - z0) > 500.0:
            continue
        z = (z0 + z1) * 0.5
        placed = False
        for g in groups:
            if abs(z - g[0]) <= tol:
                g[1].append(seg)
                g[2] += 1
                g[0] += (z - g[0]) / float(g[2])
                placed = True
                break
        if not placed:
            groups.append([z, [seg], 1])
    return [(g[1], g[0]) for g in groups]


def _grid_solve(su_segments, local_segments, fixed_scale=None, model_bbox=None):
    """Compare two axis grids that only partly overlap, in any orientation.

    SU segments are first split by z plane (one model can export several
    grids).  Each side is reduced to its own axis lines (grid frame, merged
    duplicates, debris dropped).  For every quarter-turn layout the two
    families of parallel axes are matched independently by translation, so
    grids with different extents or extra old/duplicate lines still line up
    on their common axes.  The matched intersections give a least-squares
    2D similarity; candidates are ranked by how well the transformed SU grid
    lands on the local Rhino grid and on the Rhino model itself (a periodic
    grid also fits when shifted by whole bays, and only one of those lands
    on the building).

    Returns a fit dict (dx/dy/dz/rot/scale/rms/max/variant/count/frame_su/
    frame_rh/su_axes/rh_axes/su_z/overlap/model_overlap) or a dict whose
    'error' says why no acceptable match exists.
    """
    rh_raw_axes = _grid_extract_axes(local_segments)
    rh_axes = _grid_clean_axes(rh_raw_axes)
    rx, ry = len(rh_axes['x']), len(rh_axes['y'])
    phi_r = rh_axes.get('frame', 0.0)
    rh_raw = _grid_raw(local_segments)
    rh_pts = []
    for s in rh_raw:
        rh_pts.append((s[0], s[1]))
        rh_pts.append((s[3], s[4]))
    rh_bbox = _grid_bbox(rh_pts)

    levels = _grid_split_levels(su_segments)
    candidates = []
    errors = []
    last_su_axes = {'x': [], 'y': []}
    for level_segs, level_z in levels:
        su_raw_axes = _grid_extract_axes(level_segs)
        su_axes = _grid_clean_axes(su_raw_axes)
        last_su_axes = su_axes
        nx, ny = len(su_axes['x']), len(su_axes['y'])
        if nx < 2 or ny < 2 or rx < 2 or ry < 2:
            errors.append((nx + ny, level_z,
                           '轴网线段不足：SketchUp 竖向轴 %d 根 / 横向轴 %d 根，'
                           'Rhino 竖向轴 %d 根 / 横向轴 %d 根（两个方向各需至少 2 根；'
                           '有 %d / %d 条线段不在轴网方向被跳过）'
                           % (nx, ny, rx, ry, su_raw_axes.get('skipped', 0),
                              rh_raw_axes.get('skipped', 0))))
            continue

        phi_s = su_axes.get('frame', 0.0)
        su_raw = _grid_raw(level_segs)
        step = max(1, len(su_raw) // 800)
        su_pts = [(s[0], s[1]) for s in su_raw[::step]] + [(s[3], s[4]) for s in su_raw[::step]]

        best_partial = [0, 0, None]   # matched u, matched v, counts
        for scale in _grid_scale_candidates(su_axes, rh_axes, fixed_scale):
            for label, ux, us, vy, vs in _GRID_VARIANTS:
                src_u = su_axes['x'] if ux == 'u' else su_axes['y']
                src_v = su_axes['x'] if vy == 'u' else su_axes['y']
                _tu, u_pairs = _grid_match_1d(src_u, rh_axes['x'], us, scale)
                _tv, v_pairs = _grid_match_1d(src_v, rh_axes['y'], vs, scale)
                nu, nv = len(u_pairs), len(v_pairs)
                if best_partial[2] is None or (nu + nv) > (best_partial[0] + best_partial[1]):
                    best_partial = [nu, nv, (nx, ny, rx, ry)]
                if nu < GRID_MIN_MATCH or nv < GRID_MIN_MATCH:
                    continue
                min_u = min(len(src_u), rx)
                min_v = min(len(src_v), ry)
                if nu < GRID_MIN_RATIO * min_u or nv < GRID_MIN_RATIO * min_v:
                    continue

                # Keep the local coordinates unrotated here: the pairing
                # already encodes the quarter turn, so the fit returns the
                # local rotation delta directly (q_l ~= k R(delta) p_l + t_l)
                # and the world rotation is phi_r + delta - phi_s.
                points = []
                for sa, ru in u_pairs:
                    for sb, rv in v_pairs:
                        if ux == 'u':
                            pu, pv = float(sa['pos']), float(sb['pos'])
                        else:
                            pu, pv = float(sb['pos']), float(sa['pos'])
                        points.append(((pu, pv), (float(ru['pos']), float(rv['pos']))))
                if len(points) < GRID_MIN_MATCH * GRID_MIN_MATCH:
                    continue
                fit = _grid_fit(points, None)
                if fit is None:
                    continue
                if fixed_scale is None and abs(fit['scale'] - 1.0) <= 0.02:
                    rigid = _grid_fit(points, 1.0)
                    if rigid is not None:
                        fit = rigid
                if fit['rms'] > GRID_RMS_TOL:
                    continue

                # local -> world: q = R(phi_r) * (k R(rot_local) R(-phi_s) p + t_local)
                rot_world = phi_r + fit['rot'] - phi_s
                while rot_world > math.pi:
                    rot_world -= 2.0 * math.pi
                while rot_world <= -math.pi:
                    rot_world += 2.0 * math.pi
                cr, sr = math.cos(phi_r), math.sin(phi_r)
                dx_world = cr * fit['dx'] - sr * fit['dy']
                dy_world = sr * fit['dx'] + cr * fit['dy']

                zs_rh = [float(b['z']) for _a, b in u_pairs] + [float(b['z']) for _a, b in v_pairs]
                su_z = float(level_z)
                rh_z = sum(zs_rh) / float(len(zs_rh)) if zs_rh else 0.0

                fit['rot_local'] = fit['rot']
                fit['rot'] = rot_world
                fit['dx'] = dx_world
                fit['dy'] = dy_world
                fit['dz'] = rh_z - su_z
                fit['su_z'] = su_z
                fit['level_z'] = su_z
                fit['frame_su'] = phi_s
                fit['frame_rh'] = phi_r
                fit['variant'] = label
                fit['count'] = len(points)
                fit['match_u'] = nu
                fit['match_v'] = nv
                fit['su_axes'] = su_axes
                fit['rh_axes'] = rh_axes
                fit['error'] = ''

                k = fit['scale']
                c, s = math.cos(rot_world), math.sin(rot_world)
                mapped = [(k * (c * x - s * y) + dx_world, k * (s * x + c * y) + dy_world)
                          for x, y in su_pts]
                mapped_bbox = _grid_bbox(mapped)
                fit['overlap'] = _grid_overlap(mapped_bbox, rh_bbox)
                fit['model_overlap'] = _grid_overlap(mapped_bbox, model_bbox) \
                    if model_bbox else fit['overlap']
                candidates.append(fit)
        if best_partial[2] is not None:
            errors.append((nx + ny, level_z,
                           '轴网对不上（轴数不一致或间距不同）：需要两个方向各至少 %d 根轴线重合，'
                           'SketchUp 竖向 %d / 横向 %d，Rhino 竖向 %d / 横向 %d；'
                           '最多只配上 竖向 %d / 横向 %d 根。请确认两侧是同一套轴网，'
                           'Rhino 里是否混入了旧轴网/其他图层，或在 Rhino 选中本地轴网后运行 SuLinkGrid'
                           % (GRID_MIN_MATCH, nx, ny, rx, ry,
                              best_partial[0], best_partial[1])))

    if not candidates:
        errors.sort(key=lambda e: -e[0])
        msg = errors[0][2] if errors else '轴网线段不足：没有可用的轴网线段'
        return {'error': msg, 'su_axes': last_su_axes, 'rh_axes': rh_axes}

    best = max(candidates, key=lambda f: (round(f.get('model_overlap', 0.0), 3),
                                          round(f.get('overlap', 0.0), 3),
                                          f.get('count', 0), -f['rms']))
    return best


def _curve_to_segments(curve):
    """Straight segments (mm) of one Rhino curve; curves are not sampled."""
    segs = []
    try:
        ok, poly = curve.TryGetPolyline()
        if ok and poly is not None and poly.Count >= 2:
            pts = list(poly.ToArray())
            for i in range(len(pts) - 1):
                a, b = pts[i], pts[i + 1]
                segs.append(((a.X, a.Y, a.Z), (b.X, b.Y, b.Z)))
            return segs
    except Exception:
        pass
    try:
        linear = False
        try:
            linear = curve.IsLinear(1e-2)
        except Exception:
            linear = curve.IsLinear()
        if linear:
            a = curve.PointAtStart
            b = curve.PointAtEnd
            return [((a.X, a.Y, a.Z), (b.X, b.Y, b.Z))]
    except Exception:
        pass
    return segs


def _grid_segments(objects):
    out = []
    for ob in objects or []:
        try:
            geo = ob.Geometry
        except Exception:
            continue
        try:
            is_curve = isinstance(geo, Rhino.Geometry.Curve)
        except Exception:
            is_curve = False
        if is_curve:
            out.extend(_curve_to_segments(geo))
    return out


def _local_grid_candidates(doc, use_selection=False):
    """Candidate local Rhino grids as [(description, segments), ...].

    An explicit selection wins (SuLinkGrid), otherwise every layer whose
    name looks like a grid (轴网 / AXIS / GRID ...) is returned separately,
    so a stale "old grid" layer or a partly wrong layer cannot poison the
    comparison: each candidate is solved on its own and the best fit wins.
    The two SU output layers are always skipped.
    """
    if use_selection:
        try:
            sel = list(doc.Objects.GetSelectedObjects(False, False))
        except Exception:
            sel = []
        segs = _grid_segments(sel)
        if segs:
            return [('当前选区 %d 个对象' % len(sel), segs)]

    skip = set([LAYER_NAME.lower(), GRID_LAYER.lower()])
    count = 0
    try:
        count = doc.Layers.Count
    except Exception:
        count = 0
    out = []
    for i in range(count):
        try:
            layer = doc.Layers[i]
            if layer is None or layer.IsDeleted:
                continue
            name = _text(layer.Name) or ''
        except Exception:
            continue
        low = name.lower()
        if low in skip or not _grid_keyword(low):
            continue
        try:
            objs = doc.Objects.FindByLayer(name)
        except Exception:
            objs = None
        segs = _grid_segments(list(objs)) if objs else []
        if segs:
            out.append(("图层 '%s'" % name, segs))
    return out


def _ensure_named_layer(doc, name):
    index = doc.Layers.Find(name, True)
    if index < 0:
        layer = Rhino.DocObjects.Layer()
        layer.Name = name
        try:
            import System.Drawing
            layer.Color = System.Drawing.Color.FromArgb(196, 120, 196)
        except Exception:
            pass
        index = doc.Layers.Add(layer)
    return index


def _clear_named_layer(doc, name):
    n = 0
    try:
        objs = doc.Objects.FindByLayer(name)
    except Exception:
        objs = None
    for ob in objs or []:
        try:
            doc.Objects.Delete(ob, True)
            n += 1
        except Exception:
            pass
    return n


def _grid_visual_segments(segments, frame=None, z=None):
    """Long grid-aligned segments only (drops bubbles, text and stray ticks)."""
    raw = _grid_raw(segments)
    if not raw:
        return []
    if frame is None:
        frame = _grid_frame(raw)
    frame = frame or 0.0
    c, s = math.cos(frame), math.sin(frame)
    out = []
    for x0, y0, z0, x1, y1, z1 in raw:
        dx = x1 - x0
        dy = y1 - y0
        length = math.sqrt(dx * dx + dy * dy)
        if length < 5000.0:
            continue
        if z is not None and abs((z0 + z1) * 0.5 - z) > 1500.0:
            continue
        du = dx * c + dy * s
        dv = -dx * s + dy * c
        if min(abs(du), abs(dv)) > 0.01 * length:
            continue
        out.append(((x0, y0, z0), (x1, y1, z1)))
    if not out:
        out = [((x0, y0, z0), (x1, y1, z1)) for x0, y0, z0, x1, y1, z1 in raw
               if math.hypot(x1 - x0, y1 - y0) >= 5000.0]
    return out


def _draw_grid(doc, segments, transform=None, frame=None, z=None):
    """Draw the SketchUp grid on layer SU_Grid for a visual overlay check."""
    try:
        index = _ensure_named_layer(doc, GRID_LAYER)
        _clear_named_layer(doc, GRID_LAYER)
    except Exception:
        return 0
    added = 0
    for a, b in _grid_visual_segments(segments, frame=frame, z=z):
        try:
            if transform is not None:
                a = transform(a)
                b = transform(b)
            line = Rhino.Geometry.LineCurve(
                Rhino.Geometry.Point3d(a[0], a[1], a[2]),
                Rhino.Geometry.Point3d(b[0], b[1], b[2]))
            attrs = Rhino.DocObjects.ObjectAttributes()
            attrs.LayerIndex = index
            attrs.Name = 'SU_Grid'
            attrs.SetUserString('su_grid', '1')
            oid = doc.Objects.AddCurve(line, attrs)
            if oid != System.Guid.Empty:
                added += 1
        except Exception:
            pass
    return added


def _write_grid_result(result):
    try:
        data = dict(result or {})
        data['time'] = time.strftime('%Y-%m-%d %H:%M:%S')
        handle = open(GRID_RESULT_PATH, 'w')
        try:
            handle.write(json.dumps(data, indent=2))
        finally:
            handle.close()
    except Exception:
        pass


def _grid_apply_fn(values):
    return lambda p: _transform_point(p, values)


def _model_bbox(doc):
    """XY bounding box of the real Rhino model (grid / SU layers left out).

    Used only to decide which of several equally periodic grid fits really
    sits on the building.  Returns None when the document cannot be walked.
    """
    skip_idx = set()
    try:
        count = doc.Layers.Count
        for i in range(count):
            layer = doc.Layers[i]
            if layer is None or layer.IsDeleted:
                continue
            name = _text(layer.Name) or ''
            low = name.lower()
            if low in (LAYER_NAME.lower(), GRID_LAYER.lower()) or _grid_keyword(low):
                skip_idx.add(layer.Index)
    except Exception:
        pass
    try:
        objects = list(doc.Objects)
    except Exception:
        try:
            objects = list(doc.Objects.items)
        except Exception:
            objects = []
    lo_x = lo_y = hi_x = hi_y = None
    for ob in objects:
        try:
            if ob.Attributes.LayerIndex in skip_idx:
                continue
        except Exception:
            continue
        try:
            bb = ob.Geometry.GetBoundingBox(True)
            vals = (float(bb.Min.X), float(bb.Min.Y), float(bb.Max.X), float(bb.Max.Y))
        except Exception:
            continue
        x0, y0, x1, y1 = vals
        if x0 == 0.0 and y0 == 0.0 and x1 == 0.0 and y1 == 0.0:
            continue
        if lo_x is None:
            lo_x, lo_y, hi_x, hi_y = x0, y0, x1, y1
        else:
            lo_x = min(lo_x, x0); lo_y = min(lo_y, y0)
            hi_x = max(hi_x, x1); hi_y = max(hi_y, y1)
    if lo_x is None:
        return None
    return (lo_x, lo_y, hi_x, hi_y)


def align_from_grid(payload=None, use_selection=False):
    """Compare the SketchUp axis grid with the local Rhino grid, save T.

    Steps: take the grid segments exported by SketchUp, extract the local
    grid, pair the axis intersections, solve the 2D similarity, check the
    residual and - only when it fits - store it as the calibration used by
    every later SketchUp push.  The SketchUp grid lands on layer SU_Grid in
    the solved position so the overlay can be eyeballed.
    """
    doc = Rhino.RhinoDoc.ActiveDoc
    if doc is None:
        return 'no active Rhino document'

    if payload is None:
        try:
            handle = open(GRID_PATH, 'rb')
            try:
                text = handle.read()
            finally:
                handle.close()
            payload = json.loads(text)
        except Exception as ex:
            msg = '[轴网对位] 失败：读不到 SketchUp 轴网文件 %s（%s）' % (GRID_PATH, ex)
            _write_grid_result({'ok': False, 'error': 'no grid payload',
                                'message': '没有找到 SketchUp 导出的轴网文件'})
            _state['grid_report'] = msg
            return msg

    payload = payload or {}
    if payload.get('kind') and payload.get('kind') != 'grid':
        return '[轴网对位] 失败：%s 不是轴网文件' % GRID_PATH

    su_segments = payload.get('segments') or []
    if not su_segments:
        msg = '[轴网对位] 失败：SketchUp 轴网文件里没有线段'
        _write_grid_result({'ok': False, 'error': 'empty grid payload', 'message': msg})
        _state['grid_report'] = msg
        return msg

    candidates = _local_grid_candidates(doc, use_selection)
    if not candidates:
        try:
            _draw_grid(doc, su_segments, None)
            doc.Views.Redraw()
        except Exception:
            pass
        msg = ('[轴网对位] 失败：Rhino 里没找到本地轴网\n'
               '  需要直线，放在名字含 轴网 / AXIS / GRID 的图层里；\n'
               '  或者先选中本地轴网，再运行 SuLinkGrid。\n'
               '  SK 轴网已按原始坐标画在图层 %s 供对照' % GRID_LAYER)
        _write_grid_result({'ok': False, 'error': 'no local grid',
                            'message': 'Rhino 里没找到本地轴网'})
        _state['grid_report'] = msg
        return msg

    solved = []
    why = []
    try:
        model_bbox = _model_bbox(doc)
    except Exception:
        model_bbox = None
    for desc, local_segments in candidates:
        fit = _grid_solve(su_segments, local_segments, model_bbox=model_bbox)
        if fit.get('error'):
            why.append('%s: %s' % (desc, fit['error']))
        else:
            solved.append((desc, fit))
    if not solved:
        try:
            _draw_grid(doc, su_segments, None)
            doc.Views.Redraw()
        except Exception:
            pass
        detail = '\n  '.join(why)
        msg = ('[轴网对位] 失败：Rhino 本地轴网与 SketchUp 轴网对不上\n'
               '  %s\n'
               '  SU_Grid 图层已按原始坐标画出 SketchUp 轴网（若与模型相距很远，'
               '说明尚未定位成功，不要用它推送几何）' % detail)
        _write_grid_result({'ok': False, 'error': 'no matching local grid',
                            'message': detail})
        _state['grid_report'] = msg
        return msg

    local_desc, fit = max(solved, key=lambda item: (round(item[1].get('model_overlap', 0.0), 3),
                                                    round(item[1].get('overlap', 0.0), 3),
                                                    item[1].get('count', 0), -item[1]['rms']))
    sa = fit.get('su_axes') or {'x': [], 'y': [], 'skipped': 0, 'total': 0}
    ra = fit.get('rh_axes') or {'x': [], 'y': []}
    head = ('SU 轴网 竖向 %d / 横向 %d（导出 %d 条线段，%d 条不在轴网方向）  |  '
            'Rhino 本地轴网 竖向 %d / 横向 %d（%s）  匹配 竖向 %d / 横向 %d 根'
            % (len(sa['x']), len(sa['y']), sa.get('total', 0), sa.get('skipped', 0),
               len(ra['x']), len(ra['y']), local_desc,
               fit.get('match_u', 0), fit.get('match_v', 0)))

    accepted = fit['rms'] <= GRID_RMS_TOL
    base_vals = {'dx': fit['dx'], 'dy': fit['dy'], 'dz': fit.get('dz', 0.0),
                 'rot': fit['rot'], 'scale': fit['scale']}

    if accepted:
        values = dict(base_vals)
        values.update({
            'source': _text(payload.get('source')) or _state.get('source') or '',
            'method': 'grid',
            'grid_rms': round(fit['rms'], 3),
            'grid_max': round(fit['max'], 3),
            'grid_points': fit['count'],
            'grid_variant': fit['variant'],
            'grid_axes': {'su': [len(sa['x']), len(sa['y'])],
                          'rhino': [len(ra['x']), len(ra['y'])]},
        })
        save_align(values)
        if payload.get('source'):
            _state['source'] = _text(payload.get('source'))
        try:
            _draw_grid(doc, su_segments, _grid_apply_fn(values),
                       frame=fit.get('frame_su'), z=fit.get('su_z'))
            doc.Views.Redraw()
        except Exception:
            pass
        lines = ['[轴网对位] 通过（残差 RMS %.2f mm ≤ 容差 %.1f mm）' % (fit['rms'], GRID_RMS_TOL),
                 '  ' + head,
                 '  变换：dx=%.3f  dy=%.3f  dz=%.3f  rot=%.4f rad (%.3f°)  scale=%.6f  [配对 %s，%d 个交点]'
                 % (fit['dx'], fit['dy'], fit.get('dz', 0.0), fit['rot'],
                    math.degrees(fit['rot']), fit['scale'], fit['variant'], fit['count']),
                 '  残差：RMS %.2f mm，最大 %.2f mm' % (fit['rms'], fit['max']),
                 '  定位原则已写入 %s；SU_Grid 图层按此变换叠加显示，后续 SU 推送按它定位' % ALIGN_PATH]
        if abs(fit.get('frame_su', 0.0)) > 0.001 or abs(fit.get('frame_rh', 0.0)) > 0.001:
            lines.insert(2, '  轴网方向：SU 主轴 %.3f° / Rhino 主轴 %.3f°（已折算进 rot）'
                         % (math.degrees(fit.get('frame_su', 0.0)), math.degrees(fit.get('frame_rh', 0.0))))
        if abs(fit['scale'] - 1.0) > 0.02:
            lines.append('  ! 两侧比例差 %.2f%%（scale=%.6f），已按此缩放'
                         % ((fit['scale'] - 1.0) * 100.0, fit['scale']))
        if fit['rms'] > GRID_WARN_TOL:
            lines.append('  ! 残差偏大，建议检查哪根轴对错了')
        msg = '\n'.join(lines)
        _write_grid_result({'ok': True, 'rms': round(fit['rms'], 3), 'max': round(fit['max'], 3),
                            'dx': fit['dx'], 'dy': fit['dy'], 'dz': fit.get('dz', 0.0),
                            'rot': fit['rot'], 'scale': fit['scale'], 'variant': fit['variant'],
                            'points': fit['count'],
                            'su_axes': [len(sa['x']), len(sa['y'])],
                            'rhino_axes': [len(ra['x']), len(ra['y'])],
                            'message': '轴网对位通过：RMS %.2f mm，最大 %.2f mm' % (fit['rms'], fit['max'])})
        _state['grid_rms'] = fit['rms']
        _state['grid_report'] = msg
        try:
            reimport()
        except Exception as ex:
            _state['error'] = 'reimport after grid align: %s' % ex
        return msg

    # Residual too large: keep the old calibration and only show the best fit.
    try:
        _draw_grid(doc, su_segments, _grid_apply_fn(base_vals))
        doc.Views.Redraw()
    except Exception:
        pass
    msg = ('[轴网对位] 失败：残差 RMS %.2f mm 超过容差 %.1f mm（最大 %.2f mm），未保存校准\n'
           '  %s\n'
           '  最佳拟合仅作参考：dx=%.3f dy=%.3f dz=%.3f rot=%.3f° scale=%.6f [配对 %s，%d 个交点]\n'
           '  SU_Grid 图层已按最佳拟合叠加显示；请检查是否同一套轴网、轴数是否一致、有没有多余线段\n'
           '  当前校准保持不变；修正后可重新在 SketchUp 导出轴网，或在 Rhino 里运行 SuLinkGrid'
           % (fit['rms'], GRID_RMS_TOL, fit['max'], head, fit['dx'], fit['dy'],
              fit.get('dz', 0.0), math.degrees(fit['rot']), fit['scale'],
              fit['variant'], fit['count']))
    _write_grid_result({'ok': False, 'error': 'residual too large',
                        'rms': round(fit['rms'], 3), 'max': round(fit['max'], 3),
                        'dx': fit['dx'], 'dy': fit['dy'], 'dz': fit.get('dz', 0.0),
                        'rot': fit['rot'], 'scale': fit['scale'], 'variant': fit['variant'],
                        'points': fit['count'],
                        'message': '轴网对位失败：残差 RMS %.2f mm 超过容差 %.1f mm'
                                   % (fit['rms'], GRID_RMS_TOL)})
    _state['grid_rms'] = fit['rms']
    _state['grid_report'] = msg
    return msg


def check_grid():
    """Run the grid comparison when SketchUp has written a new grid payload."""
    if not os.path.exists(GRID_PATH):
        return None
    try:
        mtime = os.path.getmtime(GRID_PATH)
    except OSError:
        return None
    if _state.get('grid_mtime') is not None and mtime <= _state['grid_mtime']:
        return None
    _state['grid_mtime'] = mtime
    try:
        return align_from_grid(None, False)
    except Exception as ex:
        _state['error'] = 'grid: %s: %s' % (type(ex).__name__, ex)
        return None


def grid_align(use_selection=True):
    """Manual grid comparison (SuLinkGrid): re-read the file and compare."""
    _state['grid_mtime'] = None
    try:
        result = align_from_grid(None, use_selection)
    except Exception as ex:
        result = '[轴网对位] 异常：%s: %s' % (type(ex).__name__, ex)
    try:
        print(result)
    except Exception:
        pass
    return result


def grid_status():
    text = _state.get('grid_report')
    if text:
        return text
    try:
        handle = open(GRID_RESULT_PATH, 'rb')
        try:
            data = json.loads(handle.read())
        finally:
            handle.close()
        if isinstance(data, dict) and data.get('message'):
            return ('[轴网对位] 上次结果（%s）：%s' % (data.get('time') or '?', data.get('message')))
    except Exception:
        pass
    return '轴网对位：尚未比对（SketchUp 里点「轴网对位」导出轴网，Rhino 会自动与本地轴网比对）'


def doctor():
    """Compare where the push lands with where the Rhino model actually is.

    A stale calibration from another project is invisible in the viewport
    (the geometry is simply somewhere else), so this prints the numbers that
    make it obvious.
    """
    doc = Rhino.RhinoDoc.ActiveDoc
    if doc is None:
        return 'no active Rhino document'

    su_box = _state.get('bbox')
    lines = []

    if su_box:
        raw_min, raw_max = su_box['min'], su_box['max']
        lines.append('SU push (raw model coords)   X %.0f-%.0f  Y %.0f-%.0f  Z %.0f-%.0f'
                     % (raw_min[0], raw_max[0], raw_min[1], raw_max[1], raw_min[2], raw_max[2]))
        a = load_align()
        p0 = _transform_point(raw_min, a)
        p1 = _transform_point(raw_max, a)
        lines.append('after current calibration    X %.0f-%.0f  Y %.0f-%.0f  Z %.0f-%.0f'
                     % (min(p0[0], p1[0]), max(p0[0], p1[0]),
                        min(p0[1], p1[1]), max(p0[1], p1[1]),
                        min(p0[2], p1[2]), max(p0[2], p1[2])))
    else:
        lines.append('SU push: none yet')

    layer = doc.Layers.Find(LAYER_NAME, True)
    grid_layer = doc.Layers.Find(GRID_LAYER, True)
    native = Rhino.Geometry.BoundingBox.Empty
    n = 0
    for ob in doc.Objects:
        if ob.Attributes.LayerIndex == layer or ob.Attributes.LayerIndex == grid_layer:
            continue
        bb = _object_bbox(ob)
        if bb.IsValid:
            native.Union(bb)
            n += 1
    if n and native.IsValid:
        lines.append('Rhino model (excluding layer) X %.0f-%.0f  Y %.0f-%.0f  Z %.0f-%.0f  [%d objects]'
                     % (native.Min.X, native.Max.X, native.Min.Y, native.Max.Y,
                        native.Min.Z, native.Max.Z, n))

        if su_box:
            a = load_align()
            p0 = _transform_point(su_box['min'], a)
            p1 = _transform_point(su_box['max'], a)
            inside = (min(p0[0], p1[0]) <= native.Max.X and max(p0[0], p1[0]) >= native.Min.X
                      and min(p0[1], p1[1]) <= native.Max.Y and max(p0[1], p1[1]) >= native.Min.Y)
            if inside:
                lines.append('verdict: current calibration overlaps the model -> keep it')
            else:
                rx0, ry0 = su_box['min'][0], su_box['min'][1]
                rx1, ry1 = su_box['max'][0], su_box['max'][1]
                raw_inside = (rx0 <= native.Max.X and rx1 >= native.Min.X
                              and ry0 <= native.Max.Y and ry1 >= native.Min.Y)
                lines.append('verdict: current calibration lands OUTSIDE the model')
                if raw_inside:
                    lines.append('         but the raw coordinates already fit -> the offset is stale,')
                    lines.append('         run reset_align() (or re-run align_su.py)')
                else:
                    lines.append('         raw coordinates do not fit either -> calibrate with align_su.py')
    else:
        lines.append('Rhino model: empty (nothing to compare against)')

    warning = align_source_warning()
    if warning:
        lines.append('! ' + warning.replace('\n', '\n  '))
    return '\n'.join(lines)


def _instance_bbox(idef, xform, depth=0):
    """World bounds of a block definition placed by xform (nested-safe)."""
    box = Rhino.Geometry.BoundingBox.Empty
    if idef is None or depth > 16:
        return box
    try:
        subs = idef.GetObjects()
    except Exception:
        subs = None
    for sub in subs or []:
        try:
            if isinstance(sub, Rhino.DocObjects.InstanceObject):
                b = _instance_bbox(sub.InstanceDefinition, sub.InstanceXform, depth + 1)
            else:
                b = sub.Geometry.GetBoundingBox(True)
            if b.IsValid:
                box.Union(b)
        except Exception:
            pass
    if box.IsValid and xform is not None:
        try:
            box.Transform(xform)
        except Exception:
            pass
    return box


def _object_bbox(ob):
    """Bounding box of a mesh/curve/block instance in world coordinates."""
    try:
        if isinstance(ob, Rhino.DocObjects.InstanceObject):
            return _instance_bbox(ob.InstanceDefinition, ob.InstanceXform)
        return ob.Geometry.GetBoundingBox(True)
    except Exception:
        try:
            return ob.Geometry.GetBoundingBox(False)
        except Exception:
            return Rhino.Geometry.BoundingBox.Empty


def _rhino_bbox(objects):
    box = Rhino.Geometry.BoundingBox.Empty
    for ob in objects:
        bb = _object_bbox(ob)
        if bb.IsValid:
            box.Union(bb)
    return box


def _values_for_target(target):
    """Calibration that puts the pushed selection's centre on `target`."""
    su_box = _state.get('bbox')
    if not su_box:
        raise RuntimeError('no SketchUp push yet - select something in SketchUp first')

    a = load_align()
    source = _box_centre((su_box['min'], su_box['max']))
    cur = _transform_point(source, a)
    values = dict(a)
    values['dx'] = a['dx'] + (target[0] - cur[0])
    values['dy'] = a['dy'] + (target[1] - cur[1])
    values['dz'] = a['dz'] + (target[2] - cur[2])
    return values, source


def align_to_selected(dry_run=False):
    """Move the last SketchUp push onto the object selected in Rhino.

    The calibration is a pure translation: the centre of the pushed selection
    lands on the centre of whatever is selected here. That is the one pairing
    the user can state unambiguously ("this in SketchUp is that in Rhino"),
    and it survives any difference in file origin.
    """
    doc = Rhino.RhinoDoc.ActiveDoc
    if doc is None:
        raise RuntimeError('no active Rhino document')

    selected = list(doc.Objects.GetSelectedObjects(False, False))
    if not selected:
        raise RuntimeError('select the matching object in Rhino first')

    box = _rhino_bbox(selected)
    if not box.IsValid:
        raise RuntimeError('selected object has no bounds')
    target = ((box.Min.X + box.Max.X) * 0.5,
              (box.Min.Y + box.Max.Y) * 0.5,
              (box.Min.Z + box.Max.Z) * 0.5)

    values, source = _values_for_target(target)

    if dry_run:
        return dict(values)

    save_align(values)
    reimport()
    return ('aligned: SU centre %s -> Rhino centre %s  |  %s'
            % (tuple(round(v, 1) for v in source),
               tuple(round(v, 1) for v in target), align_status()))


def _size(box):
    return (box[1][0] - box[0][0], box[1][1] - box[0][1], box[1][2] - box[0][2])


def find_matches(tol=0.02, limit=8):
    """Rhino objects whose bounding-box size matches the last SU push.

    A size fingerprint is a crude but surprisingly effective anchor: a unique
    match means "this is the same thing", which is exactly the guess the user
    would make himself. Anything ambiguous is returned as candidates instead
    of being applied.
    """
    su_box = _state.get('bbox')
    if not su_box:
        raise RuntimeError('no SketchUp push yet - select something in SketchUp first')

    doc = Rhino.RhinoDoc.ActiveDoc
    sw, sd, sh = _size((su_box['min'], su_box['max']))
    skip = doc.Layers.Find(LAYER_NAME, True)
    skip_grid = doc.Layers.Find(GRID_LAYER, True)

    out = []
    for ob in doc.Objects:
        if ob.Attributes.LayerIndex == skip or ob.Attributes.LayerIndex == skip_grid:
            continue
        try:
            box = _object_bbox(ob)
        except Exception:
            continue
        if not box.IsValid:
            continue
        w = box.Max.X - box.Min.X
        d = box.Max.Y - box.Min.Y
        h = box.Max.Z - box.Min.Z
        err = max(abs(w - sw) / max(sw, 1e-6),
                  abs(d - sd) / max(sd, 1e-6),
                  abs(h - sh) / max(sh, 1e-6))
        if err <= tol:
            out.append((round(err, 6), ob.Id,
                        ob.Attributes.Name,
                        doc.Layers[ob.Attributes.LayerIndex].Name,
                        (round(w, 1), round(d, 1), round(h, 1)),
                        (box.Min.X, box.Min.Y, box.Min.Z,
                         box.Max.X, box.Max.Y, box.Max.Z)))
    out.sort()
    return out[:limit]


def auto_align(tol=0.02, dry_run=False):
    """Align onto the single matching object; refuse when ambiguous."""
    su_box = _state.get('bbox')
    if not su_box:
        raise RuntimeError('no SketchUp push yet - select something in SketchUp first')

    matches = find_matches(tol)
    if not matches:
        return ('no match within %.1f%% - select the target in Rhino and call align_to_selected()'
                % (tol * 100))

    best = matches[0]
    if len(matches) > 1 and matches[1][0] - best[0] < 1e-6:
        return 'ambiguous: %d objects share this size, pick one and use align_to_selected()\n%s' % (
            len(matches), _format_matches(matches))

    box = best[5]
    target = ((box[0] + box[3]) * 0.5, (box[1] + box[4]) * 0.5, (box[2] + box[5]) * 0.5)
    values, source = _values_for_target(target)
    if dry_run:
        return dict(values)

    save_align(values)
    reimport()
    return ('auto-aligned to "%s" (err %.3f%%)  |  %s'
            % (best[2] or '(unnamed)', best[0] * 100, align_status()))


def _format_matches(matches):
    lines = []
    for err, oid, name, layer, size, box in matches:
        lines.append('  %.3f%%  %s  [%s]  %s' % (err * 100, name or '(unnamed)', layer, size))
    return '\n'.join(lines)


def reimport(force=False):
    """Re-apply the current payload (used after the calibration changed)."""
    if not os.path.exists(PATH):
        return None
    _state['last_mtime'] = None
    load_align(force=True)
    return check()


# --------------------------------------------------------------------------- #
# helpers
# --------------------------------------------------------------------------- #

def _ensure_layer(doc):
    index = doc.Layers.Find(LAYER_NAME, True)
    if index < 0:
        layer = Rhino.DocObjects.Layer()
        layer.Name = LAYER_NAME
        index = doc.Layers.Add(layer)
    return index


def _clear_layer(doc):
    removed = 0
    objects = doc.Objects.FindByLayer(LAYER_NAME)
    if objects is None:
        return 0
    for ob in objects:
        try:
            doc.Objects.Delete(ob, True)
            removed += 1
        except Exception:
            pass
    return removed


def _build_mesh(data, apply_align=True):
    mesh = Rhino.Geometry.Mesh()
    for v in data.get('vertices', []):
        mesh.Vertices.Add(float(v[0]), float(v[1]), float(v[2]))
    for f in data.get('faces', []):
        if len(f) < 3:
            continue
        try:
            mesh.Faces.AddFace(int(f[0]), int(f[1]), int(f[2]))
        except Exception:
            pass
    if mesh.Vertices.Count == 0 or mesh.Faces.Count == 0:
        return None

    # Points that differ by less than the SketchUp weld tolerance can still
    # collapse into one here; Rhino then rejects the whole mesh as degenerate.
    mesh.Vertices.CombineIdentical(True, True)
    mesh.Faces.CullDegenerateFaces()
    mesh.Normals.ComputeNormals()
    mesh.Compact()
    # Definition geometry stays in SketchUp's local millimetres: the block
    # instance placement carries the calibration instead (see _align_transform).
    if apply_align:
        _apply_align(mesh)

    if mesh.Faces.Count == 0 or not mesh.IsValid:
        return None
    return mesh


def _build_curves(data, apply_align=True):
    """Polylines from a payload object's "curves" list.

    SketchUp edges arrive already chained (per connected run) and converted to
    millimetres; here they only need the calibration applied and turning into
    Rhino curves. Closed rings are explicitly re-closed, because Rhino's
    PolylineCurve keeps whatever point list it is given.
    """
    out = []
    for item in data.get('curves') or []:
        raw = item.get('points') or []
        if len(raw) < 2:
            continue
        pts = []
        for p in raw:
            xyz = (float(p[0]), float(p[1]), float(p[2]))
            if apply_align:
                x, y, z = _transform_point(xyz, _align)
            else:
                x, y, z = xyz
            pts.append(Rhino.Geometry.Point3d(x, y, z))
        if item.get('closed') and pts[0].DistanceTo(pts[-1]) > 1e-6:
            pts.append(pts[0])

        # Collapse consecutive duplicates, otherwise Rhino rejects the curve.
        clean = [pts[0]]
        for p in pts[1:]:
            if p.DistanceTo(clean[-1]) > 1e-6:
                clean.append(p)
        if len(clean) < 2:
            continue
        try:
            curve = Rhino.Geometry.PolylineCurve(Rhino.Geometry.Polyline(clean))
        except Exception:
            continue
        if curve and curve.IsValid:
            out.append(curve)
    return out


def _text(value, default=''):
    """Normalise to unicode.

    json gives back UTF-8 byte strings here, and handing those to Rhino's
    .NET properties silently turns the value into None (every Chinese group
    name vanished until this was fixed). Decode unconditionally and fall back
    to the original value when it is already unicode.
    """
    if value is None:
        return default
    try:
        return value.decode('utf-8')
    except Exception:
        return value


def layer_bounds(doc=None):
    doc = doc or Rhino.RhinoDoc.ActiveDoc
    objects = doc.Objects.FindByLayer(LAYER_NAME)
    box = Rhino.Geometry.BoundingBox.Empty
    if objects is None:
        return box
    for ob in objects:
        bb = _object_bbox(ob)
        if bb.IsValid:
            box.Union(bb)
    return box


def _box_on_screen(doc, box):
    """True when any corner of the box is inside the view frustum.

    The model here is a whole site plan, so freshly pushed SketchUp geometry
    lands kilometres away from whatever the user is currently looking at and
    looks like nothing happened. Only re-frame when it is really off screen -
    re-framing on every tick would fight the user's camera.
    """
    if not box.IsValid:
        return True
    try:
        vp = doc.Views.ActiveView.ActiveViewport
        for i in range(8):
            x = box.Max.X if (i & 1) else box.Min.X
            y = box.Max.Y if (i & 2) else box.Min.Y
            z = box.Max.Z if (i & 4) else box.Min.Z
            if vp.IsVisible(Rhino.Geometry.Point3d(x, y, z)):
                return True
        return False
    except Exception:
        return True


def frame_layer(doc=None, force=False):
    doc = doc or Rhino.RhinoDoc.ActiveDoc
    box = layer_bounds(doc)
    if not box.IsValid:
        return False
    if not force and _box_on_screen(doc, box):
        return False
    doc.Views.ActiveView.ActiveViewport.ZoomBoundingBox(box)
    doc.Views.Redraw()
    return True


def _uid_text(value):
    """Normalise a payload uid to a plain unicode string, or '' when absent."""
    if value is None:
        return ''
    value = _text(value)
    try:
        return str(value).strip()
    except Exception:
        return ''


def _part_index_text(value):
    if value is None or value == 0 or value == '0':
        return ''
    try:
        return str(int(value))
    except Exception:
        return ''


def _attributes(data, layer_index, material_index=-1):
    attrs = Rhino.DocObjects.ObjectAttributes()
    attrs.LayerIndex = layer_index
    attrs.Name = _text(data.get('name'), 'SU_Selection')

    colour = data.get('color') or [200, 200, 200]
    r = int(min(255, max(0, colour[0])))
    g = int(min(255, max(0, colour[1])))
    b = int(min(255, max(0, colour[2])))
    a = int(min(255, max(0, colour[3]))) if len(colour) > 3 else 255
    attrs.ObjectColor = System.Drawing.Color.FromArgb(a, r, g, b)
    attrs.ColorSource = Rhino.DocObjects.ObjectColorSource.ColorFromObject

    # Rendered / Raytraced / Cycles ignore ObjectColor and draw an
    # unassigned mesh white; the render material is what carries colour,
    # transparency and texture over from SketchUp.
    if material_index is not None and material_index >= 0:
        attrs.MaterialIndex = material_index
        attrs.MaterialSource = Rhino.DocObjects.ObjectMaterialSource.MaterialFromObject

    # Keep what the object was in SketchUp: a group, a component instance or a
    # loose face. Shows up in Rhino's object properties and survives baking.
    attrs.SetUserString('su_sync', '1')
    kind = _text(data.get('kind'))
    if kind:
        attrs.SetUserString('su_kind', kind)
    path = _text(data.get('path'))
    if path:
        attrs.SetUserString('su_path', path)
    definition = _text(data.get('definition'))
    if definition:
        attrs.SetUserString('su_definition', definition)
    # Source identity: the next push of the same SketchUp entity finds these
    # objects by uid and swaps them out; objects with another uid are kept.
    uid = _uid_text(data.get('uid'))
    if uid:
        attrs.SetUserString('su_uid', uid)
        part = _part_index_text(data.get('part'))
        if part:
            attrs.SetUserString('su_part', part)
    return attrs


def _material_index(doc, data, cache):
    """Find or create the Rhino render material for one payload part.

    Keyed by the SketchUp material name + RGB + opacity + texture, and reused
    across pushes, so the material table does not grow on every solve.
    """
    colour = data.get('color') or [200, 200, 200]
    r = int(min(255, max(0, colour[0])))
    g = int(min(255, max(0, colour[1])))
    b = int(min(255, max(0, colour[2])))

    alpha = data.get('alpha')
    if alpha is None:
        alpha = colour[3] if len(colour) > 3 else 255
    try:
        alpha = int(max(0, min(255, float(alpha))))
    except (TypeError, ValueError):
        alpha = 255
    transparency = 1.0 - alpha / 255.0

    texture = _text(data.get('texture'))
    if texture and not os.path.exists(texture):
        texture = None

    name = _text(data.get('material'))
    if not name:
        name = 'SU_%02X%02X%02X' % (r, g, b)

    want_tex = _norm_path(texture)
    key = (name, r, g, b, alpha, want_tex)
    if cache is not None and key in cache:
        return cache[key]

    index = -1
    try:
        count = doc.Materials.Count
        for i in range(count):
            mat = doc.Materials[i]
            if mat is None or mat.Name != name:
                continue
            dc = mat.DiffuseColor
            if dc.R != r or dc.G != g or dc.B != b:
                continue
            if abs(mat.Transparency - transparency) > 1e-3:
                continue
            current = ''
            try:
                tex = mat.GetBitmapTexture()
                if tex is not None:
                    current = _norm_path(tex.FileName)
            except Exception:
                current = ''
            if current == want_tex:
                index = i
                break
    except Exception:
        index = -1

    if index < 0:
        try:
            material = Rhino.DocObjects.Material()
            material.Name = name
            material.DiffuseColor = System.Drawing.Color.FromArgb(r, g, b)
            material.Transparency = transparency
            if texture:
                try:
                    material.SetBitmapTexture(texture)
                except Exception:
                    pass
            index = doc.Materials.Add(material)
        except Exception:
            index = -1

    if cache is not None:
        cache[key] = index
    return index


def _node_parts(node):
    """Own geometry of one hierarchy node, one part per SketchUp material.

    Accepts the older flat object shape ({vertices, faces, curves, color})
    too, so a payload written by an older SketchUp plug-in still imports.
    """
    parts = node.get('parts')
    if parts is not None:
        return parts
    if 'vertices' in node or 'faces' in node or 'curves' in node:
        return [{'color': node.get('color'),
                 'vertices': node.get('vertices') or [],
                 'faces': node.get('faces') or [],
                 'curves': node.get('curves') or []}]
    return []


def _add_part(doc, layer_index, data, mat_cache, apply_align=True):
    """Add one part's mesh and curves. Returns (object_ids, faces, curves)."""
    ids = []
    faces = 0
    curves_added = 0
    material_index = _material_index(doc, data, mat_cache)

    mesh = _build_mesh(data, apply_align)
    if mesh is not None:
        # Add the geometry first and apply attributes afterwards: passing
        # the attributes straight to AddMesh drops non-ASCII names.
        object_id = doc.Objects.AddMesh(mesh)
        if object_id != System.Guid.Empty:
            new_object = doc.Objects.FindId(object_id)
            if new_object is not None:
                doc.Objects.ModifyAttributes(
                    new_object, _attributes(data, layer_index, material_index), True)
            ids.append(object_id)
            faces += mesh.Faces.Count

    curves = _build_curves(data, apply_align)
    for i, curve in enumerate(curves):
        cdata = data
        if len(curves) > 1:
            # Several separate runs inside one SketchUp object: keep
            # them distinguishable in Rhino's outliner.
            cdata = dict(data)
            cdata['name'] = '%s_c%d' % (_text(data.get('name'), 'SU_Selection'), i + 1)
        object_id = doc.Objects.AddCurve(curve)
        if object_id == System.Guid.Empty:
            continue
        new_object = doc.Objects.FindId(object_id)
        if new_object is not None:
            doc.Objects.ModifyAttributes(
                new_object, _attributes(cdata, layer_index, material_index), True)
        ids.append(object_id)
        curves_added += 1

    return ids, faces, curves_added


# --------------------------------------------------------------------------- #
# SketchUp hierarchy -> Rhino groups and block definitions
# --------------------------------------------------------------------------- #

SU_DEF_UID_KEY = 'su_def_uid'
SU_DEF_HASH_KEY = 'su_def_hash'
SU_GROUP_UID_KEY = 'su_group_uid'


def _typed_list(item_type, items):
    """Typed .NET list so overload resolution picks the IEnumerable overload."""
    lst = System.Collections.Generic.List[item_type]()
    for item in items:
        lst.Add(item)
    return lst


def _transform(values):
    """SketchUp placement (column-major 16 values, mm) -> Rhino Transform.

    SketchUp's to_a is [xAxis(4), yAxis(4), zAxis(4), origin(4)]; Rhino puts
    the translation in the right column M03/M13/M23.  Returns None when the
    matrix is missing or malformed.
    """
    if values is None:
        return None
    try:
        if len(values) < 16:
            return None
        v = [float(values[i]) for i in range(16)]
    except Exception:
        return None
    try:
        t = Rhino.Geometry.Transform.Identity
        t.M00 = v[0]
        t.M10 = v[1]
        t.M20 = v[2]
        t.M01 = v[4]
        t.M11 = v[5]
        t.M21 = v[6]
        t.M02 = v[8]
        t.M12 = v[9]
        t.M22 = v[10]
        t.M03 = v[12]
        t.M13 = v[13]
        t.M23 = v[14]
        return t
    except Exception:
        return None


def _align_transform():
    """Rhino Transform equivalent of _transform_point: scale -> rotate Z -> move."""
    a = load_align()
    t = Rhino.Geometry.Transform.Identity
    try:
        scale = float(a.get('scale', 1.0))
        rot = float(a.get('rot', 0.0))
        dx = float(a.get('dx', 0.0))
        dy = float(a.get('dy', 0.0))
        dz = float(a.get('dz', 0.0))
        if abs(scale - 1.0) > 1e-12:
            t = t * Rhino.Geometry.Transform.Scale(Rhino.Geometry.Point3d.Origin, scale)
        if abs(rot) > 1e-12:
            t = t * Rhino.Geometry.Transform.Rotation(
                rot, Rhino.Geometry.Vector3d.ZAxis, Rhino.Geometry.Point3d.Origin)
        if abs(dx) > 1e-12 or abs(dy) > 1e-12 or abs(dz) > 1e-12:
            # _transform_point applies scale/rotation first, then the move,
            # so the translation goes on the LEFT of the product.
            t = Rhino.Geometry.Transform.Translation(dx, dy, dz) * t
    except Exception:
        return Rhino.Geometry.Transform.Identity
    return t


def _part_payload(node, part, index, path, kind):
    """Normalise one hierarchy part into the flat shape _add_part expects."""
    return {
        'name': path if index == 0 else '%s_%d' % (path, index + 1),
        'path': path,
        'kind': kind,
        'uid': node.get('uid'),
        'part': index,
        'definition': node.get('definition'),
        'color': part.get('color') or node.get('color'),
        'material': part.get('material'),
        'alpha': part.get('alpha'),
        'texture': part.get('texture'),
        'vertices': part.get('vertices') or [],
        'faces': part.get('faces') or [],
        'curves': part.get('curves') or [],
    }


def _definition_attrs(name, material_index=-1, colour=None):
    """Attributes for geometry that lives inside a block definition."""
    attrs = Rhino.DocObjects.ObjectAttributes()
    attrs.Name = name or 'SU_Part'
    attrs.LayerIndex = 0
    if colour:
        try:
            r = int(min(255, max(0, colour[0])))
            g = int(min(255, max(0, colour[1])))
            b = int(min(255, max(0, colour[2])))
            a = int(min(255, max(0, colour[3]))) if len(colour) > 3 else 255
            attrs.ObjectColor = System.Drawing.Color.FromArgb(a, r, g, b)
            attrs.ColorSource = Rhino.DocObjects.ObjectColorSource.ColorFromObject
        except Exception:
            pass
    if material_index is not None and material_index >= 0:
        attrs.MaterialIndex = material_index
        attrs.MaterialSource = Rhino.DocObjects.ObjectMaterialSource.MaterialFromObject
    return attrs


def _iter_definitions(doc):
    try:
        defs = doc.InstanceDefinitions.GetList(True)
    except Exception:
        defs = None
    out = []
    for idef in defs or []:
        try:
            if idef is not None and not idef.IsDeleted:
                out.append(idef)
        except Exception:
            pass
    return out


def _find_su_definition(doc, su_uid):
    """The Rhino block definition this push created for a SketchUp definition."""
    for idef in _iter_definitions(doc):
        try:
            if idef.GetUserString(SU_DEF_UID_KEY) == su_uid:
                return idef
        except Exception:
            pass
    return None


def _unique_definition_name(doc, wanted):
    """Use the SketchUp definition name unless the document already has it."""
    wanted = (wanted or '').strip() or 'SU_Component'
    taken = set()
    for idef in _iter_definitions(doc):
        try:
            taken.add((idef.Name or '').lower())
        except Exception:
            pass
    if wanted.lower() not in taken:
        return wanted
    i = 2
    while True:
        cand = '%s_%d' % (wanted, i)
        if cand.lower() not in taken:
            return cand
        i += 1


def _definition_name_free(doc, wanted, own_index):
    """True when no other block definition already uses `wanted`."""
    for idef in _iter_definitions(doc):
        try:
            if idef.Index == own_index:
                continue
            if (idef.Name or '').lower() == wanted.lower():
                return False
        except Exception:
            pass
    return True


def _node_definition_uid(node):
    uid = _text(node.get('definition_uid'))
    if uid:
        return uid
    name = _text(node.get('definition'))
    if name:
        return 'name:' + name
    return ''


def _is_block_node(node):
    """New-payload component node: placement matrix + definition identity."""
    if _text(node.get('kind')) != 'component':
        return False
    if node.get('transform') is None:
        return False
    if not _node_definition_uid(node):
        return False
    return bool(_node_parts(node) or (node.get('children') or []))


def _fingerprint_node(node):
    """Digest of what a block definition's geometry is built from.

    Instance names, uids and placements are left out on purpose: moving or
    renaming an instance must not rebuild the block, editing its geometry must.
    """
    try:
        import hashlib
        h = hashlib.md5()
    except Exception:
        h = None

    def _add(text):
        if h is None:
            return
        try:
            h.update(text.encode('utf-8'))
        except Exception:
            try:
                h.update(text)
            except Exception:
                pass

    def walk(nd, is_root=False):
        kind = _text(nd.get('kind'))
        _add(kind + '|')
        if kind == 'component':
            # which nested block it points at matters; so does where the
            # nested component sits inside this definition (but NOT the root
            # instance's own placement - moving an instance keeps the block).
            _add(_node_definition_uid(nd) + '|')
            if not is_root:
                _add(repr(nd.get('transform')) + '|')
        for p in _node_parts(nd):
            _add(repr((p.get('color'), p.get('material'), p.get('alpha'),
                       p.get('texture'), p.get('vertices'), p.get('faces'),
                       p.get('curves'))))
            _add('\n')
        for child in nd.get('children') or []:
            _add('[')
            walk(child)
            _add(']')

    walk(node, True)
    if h is not None:
        return h.hexdigest()
    return 'n%d' % len(node.get('children') or [])


def _collect_definition_geometry(doc, defs, node, parent_path, mat_cache,
                                 geoms, attrs, depth=0):
    """Append one node's own geometry and nested content to a block definition.

    Everything here is raw SketchUp millimetres in the definition's local
    frame - the calibration is applied once, on the top-level instance
    placement.  Nested components become nested block references; nested
    groups are flattened because block geometry carries no group membership.
    """
    name = _text(node.get('name'), 'SU_Object')
    path = (parent_path + '/' + name) if parent_path else name
    kind = _text(node.get('kind'))

    for i, part in enumerate(_node_parts(node)):
        data = _part_payload(node, part, i, path, kind)
        material_index = _material_index(doc, data, mat_cache)
        mesh = _build_mesh(data, False)
        if mesh is not None:
            geoms.append(mesh)
            attrs.append(_definition_attrs(data['name'], material_index, data.get('color')))
        for curve in _build_curves(data, False):
            geoms.append(curve)
            attrs.append(_definition_attrs(data['name'], material_index, data.get('color')))

    for child in node.get('children') or []:
        if depth >= 16:
            break
        if _is_block_node(child):
            child_def = _ensure_definition(doc, defs, child, mat_cache, path)
            xform = _transform(child.get('transform'))
            if child_def is not None and xform is not None:
                try:
                    ref = Rhino.Geometry.InstanceReferenceGeometry(child_def.Id, xform)
                    geoms.append(ref)
                    attrs.append(_definition_attrs(
                        (path + '/' if path else '') + _text(child.get('name'), 'Component')))
                    continue
                except Exception:
                    pass
            # Could not nest it: flatten its geometry into this definition.
        _collect_definition_geometry(doc, defs, child, path, mat_cache,
                                     geoms, attrs, depth + 1)


def _ensure_definition(doc, defs, node, mat_cache, parent_path=''):
    """Create or update the Rhino block definition for one component node.

    `defs` is the per-push cache {'by_uid': {uid: InstanceDefinition}}.  A
    SketchUp definition maps to exactly one Rhino block; its geometry is only
    rewritten when the source geometry actually changed.
    """
    uid = _node_definition_uid(node)
    if not uid:
        return None
    cache = defs['by_uid']
    if uid in cache:
        return cache[uid]
    cache[uid] = None                      # guard against malformed cycles

    geoms = []
    attrs = []
    _collect_definition_geometry(doc, defs, node, parent_path, mat_cache, geoms, attrs)
    if not geoms:
        return None

    digest = _fingerprint_node(node)
    glist = _typed_list(Rhino.Geometry.GeometryBase, geoms)
    alist = _typed_list(Rhino.DocObjects.ObjectAttributes, attrs)

    existing = _find_su_definition(doc, uid)
    if existing is not None:
        # Keep the block name in step with a renamed SketchUp definition
        # (only when no other block in the document owns that name).
        wanted = _text(node.get('definition'), 'SU_Component') or 'SU_Component'
        try:
            if (existing.Name or '') != wanted and _definition_name_free(doc, wanted, existing.Index):
                doc.InstanceDefinitions.Modify(existing.Index, wanted, 'SketchUp component', True)
        except Exception:
            pass
        changed = True
        try:
            changed = (existing.GetUserString(SU_DEF_HASH_KEY) != digest)
        except Exception:
            changed = True
        if changed:
            try:
                doc.InstanceDefinitions.ModifyGeometry(existing.Index, glist, alist)
            except Exception as ex:
                _state['error'] = 'block update: %s' % ex
        try:
            idef = doc.InstanceDefinitions[existing.Index]
        except Exception:
            idef = existing
    else:
        wanted = _text(node.get('definition'), 'SU_Component') or 'SU_Component'
        name = _unique_definition_name(doc, wanted)
        index = -1
        try:
            index = doc.InstanceDefinitions.Add(
                name, 'SketchUp component', '', '',
                Rhino.Geometry.Point3d.Origin, glist, alist)
        except Exception as ex:
            _state['error'] = 'block add: %s' % ex
        if index is None or index < 0:
            return None
        try:
            idef = doc.InstanceDefinitions[index]
        except Exception:
            idef = None

    if idef is not None:
        try:
            idef.SetUserString(SU_DEF_UID_KEY, uid)
            idef.SetUserString(SU_DEF_HASH_KEY, digest)
        except Exception:
            pass
    cache[uid] = idef
    return idef


def _instance_attributes(node, path, layer_index):
    """Attributes for a block instance: identity only, no colour override.

    The instance must not paint over the colours/materials its definition
    geometry carries, so ObjectColor / MaterialIndex stay untouched.
    """
    attrs = Rhino.DocObjects.ObjectAttributes()
    attrs.LayerIndex = layer_index
    attrs.Name = path
    attrs.SetUserString('su_sync', '1')
    attrs.SetUserString('su_kind', _text(node.get('kind')) or 'component')
    attrs.SetUserString('su_path', path)
    definition = _text(node.get('definition'))
    if definition:
        attrs.SetUserString('su_definition', definition)
    uid = _uid_text(node.get('uid'))
    if uid:
        attrs.SetUserString('su_uid', uid)
    return attrs


def _add_component_instance(doc, layer_index, node, path, idef, parent_path=''):
    """Insert one block instance for a SketchUp component node."""
    placement = _transform(node.get('transform'))
    if placement is None:
        return []
    xform = _align_transform() * placement
    try:
        object_id = doc.Objects.AddInstanceObject(idef.Index, xform)
    except Exception as ex:
        _state['error'] = 'block insert: %s' % ex
        return []
    if object_id == System.Guid.Empty:
        return []
    attrs = _instance_attributes(node, path, layer_index)
    ob = doc.Objects.FindId(object_id)
    if ob is not None:
        try:
            doc.Objects.ModifyAttributes(ob, attrs, True)
        except Exception:
            pass
    return [object_id]


def _group_key(node, path):
    uid = _uid_text(node.get('uid'))
    return uid or ('path:' + path)


def _group_index(doc, node, path):
    """Index of the Rhino group for one SketchUp group; created when missing.

    Re-pushing a SketchUp group reuses the group created earlier (matched by
    the su_group_uid user string) so repeated pushes do not pile up names.
    """
    key = _group_key(node, path)
    wanted = _text(node.get('name')).strip() or 'SU_Group'
    try:
        idx = doc.Groups.Find(wanted, True)
    except Exception:
        idx = -1
    if idx is not None and idx >= 0:
        try:
            grp = doc.Groups[idx]
            if grp is not None and grp.GetUserString(SU_GROUP_UID_KEY) == key:
                return idx
        except Exception:
            pass

    taken = set()
    try:
        for nm in doc.Groups.GroupNames(False) or []:
            taken.add(str(nm).lower())
    except Exception:
        pass
    name = wanted
    i = 2
    while name.lower() in taken:
        name = '%s_%d' % (wanted, i)
        i += 1
    try:
        index = doc.Groups.Add(name)
    except Exception as ex:
        _state['error'] = 'group add: %s' % ex
        return -1
    if index is None or index < 0:
        return -1
    try:
        doc.Groups[index].SetUserString(SU_GROUP_UID_KEY, key)
    except Exception:
        pass
    return index


def _add_group_members(doc, group_index, object_ids):
    for oid in object_ids:
        try:
            doc.Groups.AddToGroup(group_index, oid)
        except Exception:
            pass


def _import_node(doc, layer_index, node, parent_path, totals, mat_cache=None, defs=None):
    """Rebuild one SketchUp hierarchy node and everything below it.

    Returns the list of Rhino object ids created for this subtree (used for
    Rhino group membership).

    * group      -> own geometry on the layer + one Rhino group containing
                    every object of the subtree (nested groups become nested
                    membership: Rhino lets an object belong to several groups).
    * component  -> ONE block definition per SketchUp component definition,
                    plus one block instance per component node placed by its
                    exported transform (new payloads; old payloads without a
                    transform keep the old flat-per-node behaviour).
    * leaf       -> mesh / polyline curve objects as before.
    """
    if defs is None:
        defs = {'by_uid': {}}
    name = _text(node.get('name'), 'SU_Object')
    path = (parent_path + '/' + name) if parent_path else name
    kind = _text(node.get('kind'))
    created = []

    # 1. component node -> block instance; its own geometry and children live
    #    inside the block definition, not on the layer
    is_block = kind == 'component' and _is_block_node(node)
    if not is_block:
        for i, part in enumerate(_node_parts(node)):
            data = _part_payload(node, part, i, path, kind)
            ids, faces, curves_added = _add_part(doc, layer_index, data, mat_cache)
            created.extend(ids)
            totals[0] += len(ids)
            totals[1] += faces
            totals[2] += curves_added

    # totals: [objects, faces, curves, groups, block instances]
    if is_block:
        idef = _ensure_definition(doc, defs, node, mat_cache, parent_path)
        if idef is not None:
            ids = _add_component_instance(doc, layer_index, node, path, idef, parent_path)
            created.extend(ids)
            totals[0] += len(ids)
            totals[4] += len(ids)
    else:
        for child in node.get('children') or []:
            created.extend(_import_node(doc, layer_index, child, path, totals,
                                        mat_cache, defs))

    # 3. group membership: the group owns the whole subtree, so an outer
    #    SketchUp group keeps selecting everything below it in Rhino too.
    if kind == 'group' and created:
        gidx = _group_index(doc, node, path)
        if gidx >= 0:
            _add_group_members(doc, gidx, created)
            totals[3] += 1

    return created


def _collect_uids(nodes):
    """Every uid inside a payload tree (containers included, leaves matter)."""
    uids = set()
    stack = list(nodes or [])
    while stack:
        node = stack.pop()
        uid = _uid_text(node.get('uid'))
        if uid:
            uids.add(uid)
        children = node.get('children')
        if children:
            stack.extend(children)
    return uids


def _remove_pushed(doc, uids):
    """Delete layer objects that came from the uids being pushed again.

    Returns (removed, kept).  Objects without a uid were written by an older
    version of this script; on the first uid-aware push they are treated as
    stale and dropped too, otherwise they would sit next to the fresh copy
    forever.  Anything carrying a *different* uid is left alone - that is the
    accumulated geometry from earlier selections.
    """
    removed = 0
    kept = 0
    objects = doc.Objects.FindByLayer(LAYER_NAME)
    if objects is None:
        return 0, 0
    doomed = []
    for ob in objects:
        uid = ''
        legacy = False
        try:
            attrs = ob.Attributes
            uid = _uid_text(attrs.GetUserString('su_uid'))
            legacy = (not uid) and (attrs.GetUserString('su_sync') == '1')
        except Exception:
            uid = ''
            legacy = False
        if (uid and uid in uids) or legacy:
            doomed.append(ob)
    for ob in doomed:
        try:
            if doc.Objects.Delete(ob, True):
                removed += 1
            else:
                kept += 1
        except Exception:
            kept += 1
    kept += max(0, len(objects) - len(doomed))
    return removed, kept


def clear_pushed():
    """Empty the whole SU_Selection layer (all accumulated pushes)."""
    doc = Rhino.RhinoDoc.ActiveDoc
    if doc is None:
        raise RuntimeError('no active Rhino document')
    removed = _clear_layer(doc)
    _state['objects'] = 0
    _state['replaced'] = removed
    _state['kept'] = 0
    _state['groups'] = 0
    _state['blocks'] = 0
    if removed:
        doc.Views.Redraw()
        _refresh_grasshopper()
    return 'cleared %d objects from layer %s' % (removed, LAYER_NAME)


def import_payload(payload):
    doc = Rhino.RhinoDoc.ActiveDoc
    if doc is None:
        raise RuntimeError('no active Rhino document')

    layer_index = _ensure_layer(doc)

    # Upsert: replace only what this push re-sends, keep the rest.  A payload
    # from an older SketchUp plug-in has no uids, so it keeps the old
    # "mirror the selection" behaviour and replaces the whole layer.
    nodes = payload.get('objects', [])
    uids = _collect_uids(nodes)
    if uids:
        removed, kept = _remove_pushed(doc, uids)
    else:
        removed = _clear_layer(doc)
        kept = 0

    _state['error'] = None
    totals = [0, 0, 0, 0, 0]       # objects, faces, curves, groups, block instances
    defs = {'by_uid': {}}
    doc.Views.RedrawEnabled = False
    try:
        mat_cache = {}
        for node in nodes:
            _import_node(doc, layer_index, node, '', totals, mat_cache, defs)
    finally:
        doc.Views.RedrawEnabled = True
        doc.Views.Redraw()

    added, faces, curves_added = totals[0], totals[1], totals[2]
    groups_added, blocks_added = totals[3], totals[4]

    # A Geometry Pipeline only re-collects when its document solves, and
    # rebuilding a layer does not always count as a change worth solving for.
    # Nudging the solution here keeps the GH side in step with the push.
    if added or removed:
        _refresh_grasshopper()
        if AUTO_FRAME:
            try:
                if frame_layer(doc):
                    _state['framed'] += 1
            except Exception as ex:
                _state['error'] = 'frame: %s' % ex

    _state['imports'] += 1
    _state['objects'] = added
    _state['replaced'] = removed
    _state['kept'] = kept
    _state['faces'] = faces
    _state['curves'] = curves_added
    _state['groups'] = groups_added
    _state['blocks'] = blocks_added
    _state['source'] = payload.get('source')
    _state['bbox'] = payload.get('bbox')
    return {'objects': added, 'replaced': removed, 'kept': kept,
            'faces': faces, 'curves': curves_added,
            'groups': groups_added, 'blocks': blocks_added}


def _refresh_grasshopper():
    """Ask the Grasshopper canvas to solve, so a Geometry Pipeline re-reads.

    Must stay asynchronous: the definition in use here has ~800 components,
    and a synchronous NewSolution blocks Rhino (and the MCP bridge) for
    seconds on every push.
    """
    try:
        import Grasshopper as gh
        canvas = gh.Instances.ActiveCanvas
        if canvas is not None and canvas.Document is not None:
            canvas.Document.NewSolution(False)
            return True
    except Exception as ex:
        _state['error'] = 'GH refresh: %s' % ex
    return False


def check():
    """Import the payload if it changed. Safe to call on every idle tick."""
    if not os.path.exists(PATH):
        return None

    try:
        mtime = os.path.getmtime(PATH)
    except OSError:
        return None

    if _state['last_mtime'] is not None and mtime <= _state['last_mtime']:
        return None

    _state['last_mtime'] = mtime

    # The SketchUp side may still be writing; a parse failure just means
    # "try again next tick", so reset the stamp instead of losing the update.
    try:
        handle = open(PATH, 'rb')
        try:
            text = handle.read()
        finally:
            handle.close()
    except (IOError, OSError):
        _state['last_mtime'] = None
        return None

    try:
        payload = json.loads(text)
    except ValueError:
        _state['last_mtime'] = None
        return None

    try:
        return import_payload(payload)
    except Exception as ex:
        _state['error'] = '%s: %s' % (type(ex).__name__, ex)
        return None


def _on_tick(sender, e):
    try:
        check()
    except Exception as ex:
        _state['error'] = '%s: %s' % (type(ex).__name__, ex)
    try:
        check_grid()
    except Exception as ex:
        _state['error'] = 'grid: %s: %s' % (type(ex).__name__, ex)


def register():
    """Poll with a WinForms timer.

    RhinoApp.Idle only fires when Rhino is completely idle - any mouse move
    stops it - which made the import lag tens of seconds behind SketchUp.
    A WinForms timer runs off the main message loop, so it keeps ticking
    while the user is orbiting or clicking.
    """
    _detach()

    timer = System.Windows.Forms.Timer()
    timer.Interval = TICK_MS
    timer.add_Tick(System.EventHandler(_on_tick))
    timer.Start()

    # A grid file left over from a previous session must not re-run on its
    # own at startup (it would override a manual calibration the user made
    # since); only a fresh export from SketchUp triggers the comparison.
    try:
        if os.path.exists(GRID_PATH):
            _state['grid_mtime'] = os.path.getmtime(GRID_PATH)
    except OSError:
        pass

    # A payload left by an earlier session is history, not a new push: a
    # freshly started Rhino must stay empty instead of re-importing the
    # SketchUp selection that was pushed before it was even open.  Stamp
    # whatever is already on disk as seen, like the grid file above; only a
    # write that happens after this point triggers an import.  SuLinkOn sets
    # SU_TO_GH_REPLAY_PENDING to deliberately pick up a push that landed
    # while the listener was off.
    try:
        if not globals().get('SU_TO_GH_REPLAY_PENDING') and os.path.exists(PATH):
            _state['last_mtime'] = os.path.getmtime(PATH)
    except OSError:
        pass

    # Both the timer and the handler must stay referenced, otherwise the GC
    # collects them and the chain silently goes dead.
    System.AppDomain.CurrentDomain.SetData(SLOT_KEY, {
        'timer': timer,
        'handler': _on_tick,
        'state': _state,
        # The plugin drives the module by name (status, doctor, unregister),
        # so the live namespace has to outlive the script that created it.
        'ns': globals(),
    })
    return summary()


def _detach():
    domain = System.AppDomain.CurrentDomain
    previous = domain.GetData(SLOT_KEY)
    if not previous:
        return
    try:
        timer = previous.get('timer')
        if timer is not None:
            timer.Stop()
            timer.Dispose()
    except Exception:
        pass
    # Old builds subscribed to RhinoApp.Idle; make sure that one is gone too.
    try:
        idle = previous.get('idle')
        if idle is not None:
            Rhino.RhinoApp.Idle -= idle
    except Exception:
        pass
    domain.SetData(SLOT_KEY, None)


def unregister():
    _detach()
    return 'unregistered'


def status():
    return dict(_state)


def summary():
    return ('SU->Rhino  layer=%s  added=%d replaced=%d kept=%d faces=%d curves=%d groups=%d blocks=%d imports=%d framed=%d  %s  error=%s'
            % (LAYER_NAME, _state['objects'], _state['replaced'], _state['kept'],
               _state['faces'], _state['curves'], _state.get('groups', 0),
               _state.get('blocks', 0), _state['imports'], _state['framed'],
               align_status(), _state['error']))


if globals().get('SU_TO_GH_AUTORUN', True) and AUTORUN:
    print('su_to_gh registered -> ' + register())
    print('payload=' + PATH)
