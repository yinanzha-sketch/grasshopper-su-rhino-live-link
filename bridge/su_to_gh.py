"""SketchUp -> Grasshopper: receive the selection pushed from SketchUp.

The SketchUp plugin (gh_sync_su/selection_push.rb) exports the current
selection to ~/gh_sync_selection.json.  This module watches that file and
rebuilds the geometry on the layer "SU_Selection" in the active Rhino
document.

A Grasshopper Geometry Pipeline pointed at that layer then treats SketchUp
geometry as live input: move something in SketchUp, the pipeline re-solves.

Objects are rebuilt from scratch on every push, so the layer always mirrors
the current selection - delete your selection and the layer empties.
"""

import json
import math
import os
import time

import Rhino
import System

PATH = os.path.join(os.path.expanduser('~'), 'gh_sync_selection.json')
ALIGN_PATH = os.path.join(os.path.expanduser('~'), 'gh_sync_align.json')
SLOT_KEY = 'su_to_gh'
LAYER_NAME = 'SU_Selection'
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
    'faces': 0,
    'curves': 0,
    'framed': 0,
    'error': None,
    'source': None,
    'bbox': None,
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
        _align = {
            'dx': float(data.get('dx', 0.0)),
            'dy': float(data.get('dy', 0.0)),
            'dz': float(data.get('dz', 0.0)),
            'rot': float(data.get('rot', 0.0)),
            'scale': float(data.get('scale', 1.0)) or 1.0,
            'source': data.get('source') or '',
        }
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
    native = Rhino.Geometry.BoundingBox.Empty
    n = 0
    for ob in doc.Objects:
        if ob.Attributes.LayerIndex == layer:
            continue
        bb = ob.Geometry.GetBoundingBox(True)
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


def _rhino_bbox(objects):
    box = Rhino.Geometry.BoundingBox.Empty
    for ob in objects:
        box.Union(ob.Geometry.GetBoundingBox(True))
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

    out = []
    for ob in doc.Objects:
        if ob.Attributes.LayerIndex == skip:
            continue
        try:
            box = ob.Geometry.GetBoundingBox(True)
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


def _build_mesh(data):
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
    _apply_align(mesh)

    if mesh.Faces.Count == 0 or not mesh.IsValid:
        return None
    return mesh


def _build_curves(data):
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
            x, y, z = _transform_point((float(p[0]), float(p[1]), float(p[2])), _align)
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
        box.Union(ob.Geometry.GetBoundingBox(False))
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


def _attributes(data, layer_index):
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

    # Keep what the object was in SketchUp: a group, a component instance or a
    # loose face. Shows up in Rhino's object properties and survives baking.
    attrs.SetUserString('su_sync', '1')
    kind = _text(data.get('kind'))
    if kind:
        attrs.SetUserString('su_kind', kind)
    return attrs


def import_payload(payload):
    doc = Rhino.RhinoDoc.ActiveDoc
    if doc is None:
        raise RuntimeError('no active Rhino document')

    layer_index = _ensure_layer(doc)
    _clear_layer(doc)

    added = 0
    faces = 0
    curves_added = 0
    doc.Views.RedrawEnabled = False
    try:
        for obj in payload.get('objects', []):
            mesh = _build_mesh(obj)
            if mesh is not None:
                # Add the geometry first and apply attributes afterwards: passing
                # the attributes straight to AddMesh drops non-ASCII names.
                object_id = doc.Objects.AddMesh(mesh)
                if object_id != System.Guid.Empty:
                    new_object = doc.Objects.FindId(object_id)
                    if new_object is not None:
                        doc.Objects.ModifyAttributes(
                            new_object, _attributes(obj, layer_index), True)
                    added += 1
                    faces += mesh.Faces.Count

            curves = _build_curves(obj)
            for i, curve in enumerate(curves):
                data = obj
                if len(curves) > 1:
                    # Several separate runs inside one SketchUp object: keep
                    # them distinguishable in Rhino's outliner.
                    data = dict(obj)
                    data['name'] = '%s_c%d' % (_text(obj.get('name'), 'SU_Selection'), i + 1)
                object_id = doc.Objects.AddCurve(curve)
                if object_id == System.Guid.Empty:
                    continue
                new_object = doc.Objects.FindId(object_id)
                if new_object is not None:
                    doc.Objects.ModifyAttributes(
                        new_object, _attributes(data, layer_index), True)
                added += 1
                curves_added += 1
    finally:
        doc.Views.RedrawEnabled = True
        doc.Views.Redraw()

    # A Geometry Pipeline only re-collects when its document solves, and
    # rebuilding a layer does not always count as a change worth solving for.
    # Nudging the solution here keeps the GH side in step with the push.
    if added:
        _refresh_grasshopper()
        if AUTO_FRAME:
            try:
                if frame_layer(doc):
                    _state['framed'] += 1
            except Exception as ex:
                _state['error'] = 'frame: %s' % ex

    _state['imports'] += 1
    _state['objects'] = added
    _state['faces'] = faces
    _state['curves'] = curves_added
    _state['source'] = payload.get('source')
    _state['bbox'] = payload.get('bbox')
    _state['error'] = None
    return {'objects': added, 'faces': faces, 'curves': curves_added}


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
    return ('SU->Rhino  layer=%s  objects=%d faces=%d curves=%d imports=%d framed=%d  %s  error=%s'
            % (LAYER_NAME, _state['objects'], _state['faces'], _state['curves'],
               _state['imports'], _state['framed'], align_status(), _state['error']))


if AUTORUN:
    print('su_to_gh registered -> ' + register())
    print('payload=' + PATH)
