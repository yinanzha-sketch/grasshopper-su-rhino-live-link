"""Generic Grasshopper -> SketchUp live bridge.

Instead of being hand-wired to one definition (circle / depth / panel GUIDs),
this version exports *whatever the active GH document currently previews*:

    every component with Preview on and not hidden
      -> collect its output geometry
      -> mesh breps / surfaces / extrusions / meshes
      -> polylines for curves, crosses for points
      -> dedupe by geometry signature
      -> atomic write of ~/gh_sync_payload.json

The SketchUp plugin (gh_sync_su) polls that file and rebuilds the target
group in place.  The group name travels in the payload as "root", so several
GH definitions can coexist inside one SketchUp model without wiping each
other.

Register once per GH document (SOLUTION_END + debounced IDLE), then every
solve pushes a fresh payload.
"""

import io
import json
import os
import re
import time

import Rhino
import System
import Grasshopper as gh

PAYLOAD = os.path.join(os.path.expanduser('~'), 'gh_sync_payload.json')
SLOT_KEY = 'gh_su_live'

MIN_INTERVAL = 0.25      # seconds between writes (solve) -> keeps slider drags smooth
IDLE_GRACE = 0.18        # seconds of quiet before a deferred write fires
MESH_TOLERANCE = 0.02    # relative edge tolerance for meshing breps
CURVE_TOLERANCE = 0.4    # mm, polyline conversion for curves
INCLUDE_CURVES = True
ROOT_OVERRIDE = None     # set to a string to force the SketchUp group name

# --- SketchUp native materials ------------------------------------------- #
# A GH Material only carries an RGB colour, which lands in SketchUp as
# GHSyncMat_<rgb>. Name a material that already exists in the .skp instead
# and the group gets that real material - texture, alpha and all.
#
#   SU_MATERIAL          default for every object
#   SU_MATERIAL_BY_NAME  per preview component, e.g. {'Preview': '铝板2'}
#   SU_MATERIAL_SCALE    texture tile size in mm (None = material's own size)
#
# A GH Panel whose text starts with "su:" overrides these at solve time:
#   su:铝板2          <- default
#   su:Preview=玻璃   <- per component
#   su:scale=1200     <- texture tile size in mm
SU_MATERIAL = None
SU_MATERIAL_BY_NAME = {}
SU_MATERIAL_SCALE = None

PANEL_PREFIX = 'su:'

_state = {
    'last': 0.0,
    'pending': False,
    'writes': 0,
    'write_ms': 0.0,
    'root': None,
    'objects': 0,
    'verts': 0,
    'faces': 0,
    'skipped': 0,
    'error': None,
}


# --------------------------------------------------------------------------- #
# helpers
# --------------------------------------------------------------------------- #

def _slug(text):
    text = (text or '').strip()
    text = re.sub(r'[\\/:*?"<>|]+', '_', text)
    text = re.sub(r'\s+', '_', text)
    return text.lower()


def root_name(gdoc):
    """SketchUp group name this definition writes into."""
    if ROOT_OVERRIDE:
        return ROOT_OVERRIDE
    if _state['root']:
        return _state['root']
    fp = getattr(gdoc, 'FilePath', None)
    if fp:
        return 'GH_' + _slug(os.path.splitext(os.path.basename(fp))[0])
    rdoc = Rhino.RhinoDoc.ActiveDoc
    name = os.path.splitext(rdoc.Name)[0] if rdoc is not None else ''
    return 'GH_' + (_slug(name) or 'live')


def _geo_key(geo):
    """Signature used to drop the same geometry previewed by several components."""
    try:
        bb = geo.GetBoundingBox(True)
    except Exception:
        return None
    kind = type(geo).__name__
    extra = ''
    try:
        if hasattr(geo, 'Faces'):
            extra = '%d/%d' % (geo.Faces.Count, geo.Vertices.Count)
        elif hasattr(geo, 'Degree'):
            extra = '%d' % geo.Degree
    except Exception:
        pass
    return (kind, round(bb.Min.X, 1), round(bb.Min.Y, 1), round(bb.Min.Z, 1),
            round(bb.Max.X, 1), round(bb.Max.Y, 1), round(bb.Max.Z, 1), extra)


def _rgba(colour, alpha=255):
    if colour is None:
        return None
    try:
        return [int(colour.R), int(colour.G), int(colour.B), int(alpha)]
    except Exception:
        return None


def _display_material_colour(mat):
    """Colour (RGBA) of a Rhino DisplayMaterial, which is what GH materials hold."""
    if mat is None:
        return None
    try:
        c = mat.Diffuse
    except Exception:
        return None
    alpha = 255
    try:
        alpha = int(round(255.0 * (1.0 - float(mat.Transparency))))
    except Exception:
        pass
    return _rgba(c, alpha)


def _gh_material_colour(goo):
    """Colour carried by a GH_Material goo."""
    mat = goo
    for attr in ('Value', 'Material'):
        if hasattr(mat, attr):
            try:
                mat = getattr(mat, attr)
                break
            except Exception:
                pass
    return _display_material_colour(mat)


def _rhino_object_colour(goo):
    """Material / layer colour of the Rhino object a GH geometry came from."""
    rid = getattr(goo, 'ReferenceID', None)
    if rid is None:
        return None
    try:
        if str(rid) == '00000000-0000-0000-0000-000000000000':
            return None
        rdoc = Rhino.RhinoDoc.ActiveDoc
        if rdoc is None:
            return None
        ob = rdoc.Objects.Find(rid)
        if ob is None:
            return None
        at = ob.Attributes

        mi = at.MaterialIndex
        if mi is not None and mi >= 0:
            try:
                mat = rdoc.Materials[mi]
                if mat is not None:
                    return _rgba(mat.DiffuseColor)
            except Exception:
                pass

        src = str(at.ColorSource)
        if 'ColorFromObject' in src:
            return _rgba(at.ObjectColor)

        layer = rdoc.Layers[at.LayerIndex]
        if layer is not None:
            return _rgba(layer.Color)
    except Exception:
        return None
    return None


def _custom_previews(gdoc):
    """Geometry + colour pushed through Custom Preview components."""
    items = []
    for o in gdoc.Objects:
        if 'CustomPreview' not in o.GetType().Name:
            continue
        try:
            ins = o.Params.Input
        except Exception:
            continue
        if len(ins) < 2:
            continue

        geo_data = []
        mat_data = []
        for k, bucket in ((0, geo_data), (1, mat_data)):
            try:
                vd = ins[k].VolatileData
                paths = vd.Paths
            except Exception:
                continue
            for path in paths:
                try:
                    for goo in vd.get_Branch(path):
                        bucket.append(goo.Value if hasattr(goo, 'Value') else goo)
                except Exception:
                    pass

        colour = None
        for m in mat_data:
            colour = _gh_material_colour(m)
            if colour:
                break

        nick = getattr(o, 'NickName', '') or 'Preview'
        for g in geo_data:
            if g is not None:
                items.append((nick, g, colour))
    return items


def _swatch_colour(gdoc):
    """If the definition carries one Colour Swatch, use it as the default material."""
    for o in gdoc.Objects:
        if o.GetType().Name == 'GH_ColourSwatch':
            try:
                c = o.SwatchColour
                return [int(c.R), int(c.G), int(c.B), int(c.A)]
            except Exception:
                return None
    return None


def _su_directives(gdoc):
    """Read 'su:' lines out of GH panels.

    Returns (default_material, {component_name: material}, texture_scale_mm).
    """
    default = SU_MATERIAL
    mapping = dict(SU_MATERIAL_BY_NAME)
    scale = SU_MATERIAL_SCALE

    for o in gdoc.Objects:
        text = None
        for attr in ('UserText', 'Text'):
            try:
                value = getattr(o, attr)
            except Exception:
                continue
            if value:
                text = str(value)
                break
        if not text or PANEL_PREFIX not in text.lower():
            continue

        for line in text.splitlines():
            line = line.strip()
            if not line.lower().startswith(PANEL_PREFIX):
                continue
            body = line[len(PANEL_PREFIX):].strip()
            if not body:
                continue
            if '=' in body:
                key, value = body.split('=', 1)
                key = key.strip()
                value = value.strip()
                if key.lower() in ('scale', 'size'):
                    try:
                        scale = float(value)
                    except Exception:
                        pass
                elif key:
                    mapping[key] = value
            else:
                default = body

    return default, mapping, scale


def _material_payload(colour, name, scale):
    """Material block for one object; SU prefers 'name' over 'color'."""
    data = {}
    if name:
        data['name'] = name
    if scale:
        data['scale'] = scale
    if colour:
        data['color'] = colour
    return data or None


def _output_key(param):
    """(component guid, output index) for a GH output parameter."""
    try:
        comp = param.Attributes.GetTopLevel.DocObject
        idx = comp.Params.Output.IndexOf(param)
        if idx < 0:
            return None
        return (str(comp.InstanceGuid), idx)
    except Exception:
        return None


def _consumed_outputs(objects):
    """Outputs that feed another component.

    Those are construction geometry (reference curves, merge results...).
    Pushing them into SketchUp only leaves a pile of stray lines, so the
    bridge ships the terminal results instead - the thing you actually see
    as the answer of the definition.
    """
    consumed = set()
    for other in objects:
        try:
            inputs = other.Params.Input
        except Exception:
            continue
        for i in inputs:
            try:
                sources = i.Sources
            except Exception:
                continue
            for s in sources:
                key = _output_key(s)
                if key is not None:
                    consumed.add(key)
    return consumed


GEO_TYPES = (Rhino.Geometry.Brep, Rhino.Geometry.Extrusion,
             Rhino.Geometry.Surface, Rhino.Geometry.Mesh)


def _collect(gdoc, selection=None):
    """Everything currently previewed, as (name, geometry, colour) items.

    Pass +selection+ (a list of GH document objects) to harvest only what
    those objects output - that is the "push just this battery" mode, used
    when the definition is far too big to ship whole.

    Colour resolution order: Custom Preview material -> the Rhino object a
    geometry was referenced from (its material, else object colour, else
    layer colour) -> the definition's Colour Swatch -> none.
    """
    seen = {}
    preview_colours = {}
    items = []
    swatch = _swatch_colour(gdoc)
    _state['coloured'] = 0

    # When only part of the definition is pushed, the Custom Preview that
    # consumes it still knows the intended colour, so borrow it.
    if selection is not None:
        for _n, _g, _c in _custom_previews(gdoc):
            if _c is None:
                continue
            _k = _geo_key(_g)
            if _k is not None:
                preview_colours.setdefault(_k, _c)

    def push(name, geo, colour):
        key = _geo_key(geo)
        if key is None:
            return
        if key in seen:
            _state['skipped'] += 1
            return
        seen[key] = True

        if colour is None:
            colour = preview_colours.get(key)
        if colour is None:
            colour = _rhino_object_colour(geo)
        if colour is None:
            colour = swatch
        if colour is not None:
            _state['coloured'] += 1
        items.append((name, geo, colour))

    # Custom Preview wins: it is where GH users actually put materials.
    if selection is None:
        for name, geo, colour in _custom_previews(gdoc):
            push(name, geo, colour)

    objects = list(gdoc.Objects)
    # A selected battery is pushed on purpose, even when it feeds another
    # component; the "drop consumed outputs" rule only makes sense for a
    # whole-definition dump.
    consumed = _consumed_outputs(objects) if selection is None else set()
    targets = objects if selection is None else list(selection)

    for o in targets:
        # Hidden / preview-off only matters when dumping the whole definition.
        # A component the user explicitly selected is pushed regardless - GH
        # reports Hidden=True for plenty of objects that still hold the result
        # you are looking at.
        if selection is None:
            try:
                if getattr(o, 'Hidden', False):
                    continue
                if getattr(o, 'Preview', True) is False:
                    continue
            except Exception:
                pass

        try:
            outs = o.Params.Output
        except Exception:
            continue

        guid = str(getattr(o, 'InstanceGuid', ''))
        nick = getattr(o, 'NickName', '') or o.GetType().Name
        for oi, p in enumerate(outs):
            if (guid, oi) in consumed:
                continue
            try:
                vd = p.VolatileData
                paths = vd.Paths
            except Exception:
                continue
            for path in paths:
                try:
                    branch = vd.get_Branch(path)
                except Exception:
                    continue
                for goo in branch:
                    geo = goo.Value if hasattr(goo, 'Value') else goo
                    if geo is None:
                        continue
                    if not isinstance(geo, GEO_TYPES + (Rhino.Geometry.Curve,
                                                        Rhino.Geometry.Point)):
                        continue
                    if isinstance(geo, Rhino.Geometry.Curve) and not INCLUDE_CURVES:
                        continue
                    push(nick, geo, None)
    return items


def _to_mesh(geo):
    mp = Rhino.Geometry.MeshingParameters()
    mp.RelativeTolerance = MESH_TOLERANCE
    out = Rhino.Geometry.Mesh()
    if isinstance(geo, Rhino.Geometry.Mesh):
        return geo
    brep = None
    if isinstance(geo, Rhino.Geometry.Brep):
        brep = geo
    elif isinstance(geo, Rhino.Geometry.Extrusion):
        brep = geo.ToBrep(False)
    elif isinstance(geo, Rhino.Geometry.Surface):
        brep = geo.ToBrep()
    if brep is None:
        return None
    try:
        pieces = Rhino.Geometry.Mesh.CreateFromBrep(brep, mp)
    except Exception:
        return None
    if not pieces:
        return None
    for pc in pieces:
        out.Append(pc)
    return out


def _planarity_error(pts):
    """Distance (mm) of the 4th corner from the plane of the first three."""
    a, b, c, d = pts
    u = (b[0] - a[0], b[1] - a[1], b[2] - a[2])
    v = (c[0] - a[0], c[1] - a[1], c[2] - a[2])
    n = (u[1] * v[2] - u[2] * v[1],
         u[2] * v[0] - u[0] * v[2],
         u[0] * v[1] - u[1] * v[0])
    ln = (n[0] ** 2 + n[1] ** 2 + n[2] ** 2) ** 0.5
    if ln < 1e-9:
        return 1e9
    w = (d[0] - a[0], d[1] - a[1], d[2] - a[2])
    return abs(w[0] * n[0] + w[1] * n[1] + w[2] * n[2]) / ln


PLANAR_TOL = 0.2   # mm; SketchUp drops any polygon that is not this flat


def _mesh_object(name, geo):
    mesh = _to_mesh(geo)
    if mesh is None or mesh.Vertices.Count == 0 or mesh.Faces.Count == 0:
        return None
    verts = []
    for i in range(mesh.Vertices.Count):
        v = mesh.Vertices[i]
        verts.append([round(v.X, 1), round(v.Y, 1), round(v.Z, 1)])
    faces = []
    split = 0
    for i in range(mesh.Faces.Count):
        f = mesh.Faces[i]
        if f.IsQuad:
            quad = (f.A, f.B, f.C, f.D)
            pts = [tuple(verts[k]) for k in quad]
            # SketchUp silently drops non-planar polygons, so a twisted quad
            # has to go over as two triangles or it disappears on import.
            if _planarity_error(pts) > PLANAR_TOL:
                faces.append([f.A, f.B, f.C])
                faces.append([f.A, f.C, f.D])
                split += 1
            else:
                faces.append([f.A, f.B, f.C, f.D])
        else:
            faces.append([f.A, f.B, f.C])
    _state['split'] = _state.get('split', 0) + split
    return {'type': 'mesh', 'name': name, 'vertices': verts, 'faces': faces}


def _line_object(name, crv):
    pts = []
    try:
        pl = crv.ToPolyline(CURVE_TOLERANCE, 0.1, 0.0, 0.0)
        if pl is not None:
            pts = [[round(p.X, 1), round(p.Y, 1), round(p.Z, 1)] for p in pl.ToArray()]
    except Exception:
        pts = []
    if len(pts) < 2:
        return None
    return {'type': 'polyline', 'name': name, 'points': pts}


def _point_object(name, pt):
    return {'type': 'point', 'name': name,
            'point': [round(pt.Location.X, 1), round(pt.Location.Y, 1),
                      round(pt.Location.Z, 1)]}


def build_payload(only_selected=False):
    gdoc = gh.Instances.ActiveCanvas.Document
    if gdoc is None:
        raise RuntimeError('no active Grasshopper document')

    selection = None
    if only_selected:
        selection = selected_objects()
        if not selection:
            raise RuntimeError('nothing selected in Grasshopper - '
                               'click the component you want to push first')

    objects = []
    counter = {}
    n_v = 0
    n_f = 0
    n_mat = 0

    su_default, su_map, su_scale = _su_directives(gdoc)

    def unique(nick):
        n = counter.get(nick, 0) + 1
        counter[nick] = n
        return nick if n == 1 else '%s_%d' % (nick, n)

    for nick, geo, colour in _collect(gdoc, selection):
        nm = unique(nick)
        obj = None
        if isinstance(geo, GEO_TYPES):
            obj = _mesh_object(nm, geo)
        elif isinstance(geo, Rhino.Geometry.Curve):
            obj = _line_object(nm, geo)
        elif isinstance(geo, Rhino.Geometry.Point):
            obj = _point_object(nm, geo)

        if obj is None:
            _state['skipped'] += 1
            continue

        su_name = su_map.get(nm) or su_map.get(nick) or su_default
        material = _material_payload(colour, su_name, su_scale)
        if material:
            obj['material'] = material
            n_mat += 1
        if obj['type'] == 'mesh':
            n_v += len(obj['vertices'])
            n_f += len(obj['faces'])
        objects.append(obj)

    root = root_name(gdoc)
    if selection is not None:
        # Name the SketchUp group after what was actually picked, so a
        # partial push does not overwrite the name of a whole-definition one.
        nicks = []
        for o in selection:
            nick = getattr(o, 'NickName', '') or o.GetType().Name
            if nick not in nicks:
                nicks.append(nick)
        if nicks:
            base = nicks[0] if len(nicks) == 1 else '%s_%d' % (nicks[0], len(nicks))
            root = 'GH_' + (_slug(base) or base)
    if ROOT_OVERRIDE:
        root = ROOT_OVERRIDE
    _state['root'] = root
    _state['objects'] = len(objects)
    _state['verts'] = n_v
    _state['faces'] = n_f
    _state['materials'] = n_mat

    return {
        'units': 'mm',
        'root': root,
        'revision': int(time.time() * 1000),
        'stats': {'objects': len(objects), 'verts': n_v, 'faces': n_f,
                  'meshes': len([o for o in objects if o['type'] == 'mesh']),
                  'lines': len([o for o in objects if o['type'] == 'polyline']),
                  'points': len([o for o in objects if o['type'] == 'point']),
                  'materials': n_mat,
                  'skipped': _state['skipped'], 'root': root},
        'objects': objects,
    }


def selected_objects():
    """Components / params currently selected on the Grasshopper canvas."""
    try:
        gdoc = gh.Instances.ActiveCanvas.Document
        if gdoc is None:
            return []
        return list(gdoc.SelectedObjects())
    except Exception:
        return []


def push_selected():
    """Push only what the selected GH components output.

    A 400-battery definition can hold a million faces; pushing it whole locks
    SketchUp. Selecting one battery and pushing just its result is the
    practical way to look at a specific step of the definition.
    """
    payload = build_payload(True)
    if not payload['objects']:
        raise RuntimeError('the selected components output nothing SketchUp can take')
    _write_payload(payload)
    return payload['stats']


def _atomic_write(text):
    tmp = PAYLOAD + '.tmp'
    handle = io.open(tmp, 'w', encoding='utf-8')
    try:
        handle.write(text)
    finally:
        handle.close()

    last = None
    for _ in range(12):
        try:
            if os.path.exists(PAYLOAD):
                os.remove(PAYLOAD)
            os.rename(tmp, PAYLOAD)
            return True
        except Exception as ex:
            last = ex
            time.sleep(0.012)

    # SketchUp kept the handle open: fall back to an in-place overwrite.
    try:
        handle = io.open(PAYLOAD, 'w', encoding='utf-8')
        try:
            handle.write(text)
        finally:
            handle.close()
        try:
            os.remove(tmp)
        except Exception:
            pass
        return True
    except Exception as ex:
        _state['error'] = '%s / %s' % (last, ex)
        return False


def _write_payload(payload):
    t0 = time.time()
    text = json.dumps(payload, separators=(',', ':'))
    ok = _atomic_write(text)
    now = time.time()
    _state['last'] = now
    _state['write_ms'] = (now - t0) * 1000.0
    _state['writes'] += 1
    _state['pending'] = False
    if not ok:
        raise IOError('payload write failed: %s' % _state['error'])
    return dict(_state)


def write_once():
    return _write_payload(build_payload())


def summary():
    s = _state
    return ('%s  objects=%d faces=%d verts=%d mats=%d  %.0fms'
            % (s['root'], s['objects'], s['faces'], s['verts'],
               s.get('materials', 0), s['write_ms']))


# --------------------------------------------------------------------------- #
# event wiring
# --------------------------------------------------------------------------- #

def _on_solve(sender, e):
    try:
        if time.time() - _state['last'] >= MIN_INTERVAL:
            write_once()
        else:
            _state['pending'] = True
    except Exception as ex:
        _state['pending'] = False
        print('gh_su_live solve error: %s' % ex)


def _on_idle(sender, e):
    if _state['pending'] and (time.time() - _state['last']) >= IDLE_GRACE:
        try:
            write_once()
        except Exception as ex:
            _state['pending'] = False
            print('gh_su_live idle error: %s' % ex)


def _detach():
    domain = System.AppDomain.CurrentDomain
    prev = domain.GetData(SLOT_KEY)
    if not prev:
        return
    try:
        prev['doc'].SolutionEnd -= prev['solve']
    except Exception:
        pass
    try:
        Rhino.RhinoApp.Idle -= prev['idle']
    except Exception:
        pass
    domain.SetData(SLOT_KEY, None)


def register():
    gdoc = gh.Instances.ActiveCanvas.Document
    if gdoc is None:
        raise RuntimeError('no active Grasshopper document')

    _detach()
    _state['root'] = root_name(gdoc)
    gdoc.SolutionEnd += _on_solve
    Rhino.RhinoApp.Idle += _on_idle
    System.AppDomain.CurrentDomain.SetData(SLOT_KEY, {
        'doc': gdoc, 'solve': _on_solve, 'idle': _on_idle, 'state': _state,
        # The plugin drives this module by name after the script returns.
        'ns': globals()})
    return write_once()


if globals().get('GH_SU_AUTORUN', True):
    _first = register()
    print('gh_su_live registered -> ' + summary())
    print('payload=' + PAYLOAD)
