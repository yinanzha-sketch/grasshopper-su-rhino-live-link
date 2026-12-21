"""Push selected Rhino document objects straight into SketchUp.

The SketchUp plugin already watches ~/gh_sync_payload.json and rebuilds the
root group named in the payload.  This worker exports plain Rhino objects
(Brep / Surface / Extrusion / Mesh / Curve / Point / block instances) in the
same format, writing into its own root group RH_Selection so a Grasshopper
push never wipes the Rhino geometry and vice versa.

Run from Rhino's command line:

    SuLinkRhino
    or  _-RunPythonScript "<folder containing this file>\\rhino_to_su.py"

SuLinkRhinoLive (plugin) toggles auto-push whenever the Rhino selection
changes.  This file is also embedded in GhSuLink.rhp as a resource.
"""

import io
import json
import os
import time

import Rhino
import System

PAYLOAD = os.path.join(os.path.expanduser('~'), 'gh_sync_payload.json')
ROOT_NAME = 'RH_Selection'
SLOT_KEY = 'rhino_to_su'
LIVE_SLOT_KEY = 'rhino_to_su_live'

MESH_TOLERANCE = 0.02    # relative edge tolerance for meshing breps
CURVE_TOLERANCE = 0.4    # mm, polyline conversion for curves
PLANAR_TOL = 0.2         # mm, an over-twisted quad is split before SU drops it
LIVE_TICK_MS = 500

_state = {
    'root': ROOT_NAME,
    'objects': 0,
    'verts': 0,
    'faces': 0,
    'lines': 0,
    'points': 0,
    'materials': 0,
    'blocks': 0,
    'groups': 0,
    'definitions': 0,
    'skipped': 0,
    'write_ms': 0.0,
    'last': 0.0,
    'error': None,
}

_live = {
    'enabled': False,
    'timer': None,
    'handler': None,
    'last_sig': None,
    'pushes': 0,
}


# --------------------------------------------------------------------------- #
# geometry conversion
# --------------------------------------------------------------------------- #

def _unit_scale(doc):
    """Millimetres per document unit."""
    try:
        return float(Rhino.RhinoMath.UnitScale(
            doc.ModelUnitSystem, Rhino.UnitSystem.Millimeters))
    except Exception:
        return 1.0


def _object_name(ob, doc, fallback='RhinoObject'):
    try:
        nm = (ob.Attributes.Name or '').strip()
        if nm:
            return nm
    except Exception:
        pass
    try:
        layer = doc.Layers[ob.Attributes.LayerIndex]
        if layer is not None and layer.Name:
            return layer.Name.strip() or fallback
    except Exception:
        pass
    return fallback


def _material_colour(ob, doc):
    """RGBA from the object's material, else object colour, else layer colour."""
    mat = None
    try:
        mat = ob.GetMaterial(True)
    except Exception:
        mat = None
    if mat is None:
        try:
            mi = ob.Attributes.MaterialIndex
            if mi is not None and mi >= 0:
                mat = doc.Materials[mi]
        except Exception:
            mat = None
    if mat is not None:
        try:
            c = mat.DiffuseColor
            alpha = 255
            try:
                alpha = int(round(255.0 * (1.0 - float(mat.Transparency))))
                alpha = max(0, min(255, alpha))
            except Exception:
                pass
            return [int(c.R), int(c.G), int(c.B), alpha]
        except Exception:
            pass
    try:
        at = ob.Attributes
        if 'ColorFromObject' in str(at.ColorSource):
            c = at.ObjectColor
            return [int(c.R), int(c.G), int(c.B), 255]
        layer = doc.Layers[at.LayerIndex]
        if layer is not None:
            c = layer.Color
            return [int(c.R), int(c.G), int(c.B), 255]
    except Exception:
        pass
    return None


def _export_geometry(ob, geo, doc, scale, name=None):
    """One plain Rhino object -> payload geometry (mesh / polyline / point)."""
    nm = name if name is not None else _object_name(ob, doc)
    if isinstance(geo, Rhino.Geometry.Mesh):
        return _mesh_object(nm, geo, scale)
    if isinstance(geo, (Rhino.Geometry.Brep, Rhino.Geometry.Extrusion,
                        Rhino.Geometry.Surface)):
        return _mesh_object(nm, _to_mesh(geo), scale)
    if isinstance(geo, Rhino.Geometry.Curve):
        return _line_object(nm, geo, scale)
    if isinstance(geo, Rhino.Geometry.Point):
        return _point_object(nm, geo, scale)
    return None


def _first_group_index(ob, doc):
    """First live Rhino group the object belongs to, or None."""
    try:
        groups = ob.Attributes.GetGroupList()
    except Exception:
        return None
    for gidx in groups or []:
        try:
            gi = int(gidx)
        except Exception:
            continue
        try:
            if doc.Groups.IsDeleted(gi):
                continue
        except Exception:
            pass
        return gi
    return None


def _group_name(doc, index):
    try:
        nm = doc.Groups.GroupName(index)
        if nm:
            return str(nm)
    except Exception:
        pass
    return 'Rhino_Group_%d' % index


def _matrix16(xform, scale):
    """Rhino Transform -> SketchUp column-major 16-list in payload mm.

    Rhino stores a point transform with the translation in the right column
    (M03/M13/M23).  SketchUp's Geom::Transformation#to_a is column-major too:
    [xAxis(4), yAxis(4), zAxis(4), origin(4)], so only the origin needs the
    document-unit -> mm factor.
    """
    def lin(v):
        return round(float(v), 9)

    def org(v):
        return round(float(v) * scale, 4)

    return [
        lin(xform.M00), lin(xform.M10), lin(xform.M20), 0.0,
        lin(xform.M01), lin(xform.M11), lin(xform.M21), 0.0,
        lin(xform.M02), lin(xform.M12), lin(xform.M22), 0.0,
        org(xform.M03), org(xform.M13), org(xform.M23), 1.0,
    ]


def _nested_block_ref(sub, doc):
    """(definition, xform) for a block reference stored inside a definition.

    RhinoCommon hands back nested references either as InstanceObject or as a
    plain RhinoObject whose Geometry is an InstanceReferenceGeometry; support
    both so nested blocks survive the trip to SketchUp components.
    """
    if isinstance(sub, Rhino.DocObjects.InstanceObject):
        try:
            return sub.InstanceDefinition, sub.InstanceXform
        except Exception:
            return None, None
    try:
        geo = sub.Geometry
    except Exception:
        geo = None
    if not isinstance(geo, Rhino.Geometry.InstanceReferenceGeometry):
        return None, None
    child = None
    try:
        child = doc.InstanceDefinitions.Find(geo.ParentIdefId, True)
    except Exception:
        child = None
    try:
        xform = geo.Xform
    except Exception:
        xform = None
    return child, xform


def _definition_objects(idef, doc, scale, definitions):
    """Export one Rhino block definition's content in its local frame (mm).

    The definition is registered under key str(idef.Id); nested blocks become
    nested payload blocks pointing at their own definition, so SketchUp can
    rebuild the whole definition tree as component definitions.
    """
    key = str(idef.Id)
    if key in definitions:
        return key
    definitions[key] = {'name': (idef.Name or 'Block'), 'objects': []}

    objs = []
    try:
        subs = idef.GetObjects()
    except Exception:
        subs = []
    for sub in subs or []:
        child, child_xform = _nested_block_ref(sub, doc)
        if child is not None and child_xform is not None:
            child_key = _definition_objects(child, doc, scale, definitions)
            objs.append({
                'type': 'block',
                'name': _object_name(sub, doc, child.Name or 'Block'),
                'definition': child_key,
                'transform': _matrix16(child_xform, scale),
            })
            continue
        try:
            geo = sub.Geometry
        except Exception:
            continue
        if isinstance(geo, Rhino.Geometry.InstanceReferenceGeometry):
            # Dangling reference (definition missing) - nothing to rebuild.
            continue
        entry = _export_geometry(sub, geo, doc, scale, _object_name(sub, doc))
        if entry is None:
            continue
        colour = _material_colour(sub, doc)
        if colour:
            entry['material'] = {'color': colour}
        objs.append(entry)

    definitions[key]['objects'] = objs
    return key


def _export_instance(ob, defn, doc, scale, definitions):
    """One Rhino block instance -> payload block (definition + placement)."""
    if defn is None:
        return None
    key = _definition_objects(defn, doc, scale, definitions)
    if not definitions[key]['objects']:
        return None
    try:
        xform = ob.InstanceXform
    except Exception:
        return None
    return {
        'type': 'block',
        'name': _object_name(ob, doc, defn.Name or 'Block'),
        'definition': key,
        'transform': _matrix16(xform, scale),
    }


def build_payload(only_selected=True, root=None):
    """Build the SketchUp payload for the selection (or the whole document).

    Block instances travel as blocks referencing shared definitions (SketchUp
    rebuilds them as component instances), objects that belong to a Rhino
    group are nested in a payload group (SketchUp group), and everything else
    stays a plain mesh / polyline / point object.
    """
    doc = Rhino.RhinoDoc.ActiveDoc
    if doc is None:
        raise RuntimeError('no active Rhino document')

    selected = None
    if only_selected:
        try:
            selected = list(doc.Objects.GetSelectedObjects(False, False))
        except Exception as ex:
            raise RuntimeError('cannot read Rhino selection: %s' % ex)
        if not selected:
            raise RuntimeError('nothing selected in Rhino - select objects first')
    else:
        selected = list(doc.Objects)

    scale = _unit_scale(doc)
    counter = {}

    def unique(base):
        n = counter.get(base, 0) + 1
        counter[base] = n
        return base if n == 1 else '%s_%d' % (base, n)

    definitions = {}
    objects = []
    groups = {}
    n_objects = n_v = n_f = n_mat = n_skip = 0
    n_meshes = n_lines = n_points = n_blocks = 0

    for ob in selected:
        try:
            is_instance = isinstance(ob, Rhino.DocObjects.InstanceObject)
        except Exception:
            is_instance = False

        if is_instance:
            entry = _export_instance(ob, ob.InstanceDefinition, doc, scale, definitions)
            if entry is None:
                n_skip += 1
                continue
            entry['name'] = unique(entry['name'])
            n_blocks += 1
        else:
            try:
                geo = ob.Geometry
            except Exception:
                geo = None
            if geo is None:
                n_skip += 1
                continue
            nm = unique(_object_name(ob, doc))
            entry = _export_geometry(ob, geo, doc, scale, nm)
            if entry is None:
                n_skip += 1
                continue
            colour = _material_colour(ob, doc)
            if colour:
                entry['material'] = {'color': colour}
                n_mat += 1
            if entry['type'] == 'mesh':
                n_meshes += 1
                n_v += len(entry['vertices'])
                n_f += len(entry['faces'])
            elif entry['type'] == 'polyline':
                n_lines += 1
            elif entry['type'] == 'point':
                n_points += 1

        n_objects += 1
        gidx = _first_group_index(ob, doc)
        if gidx is not None:
            node = groups.get(gidx)
            if node is None:
                node = {'type': 'group', 'name': _group_name(doc, gidx), 'objects': []}
                groups[gidx] = node
            node['objects'].append(entry)
        else:
            objects.append(entry)

    for gidx in sorted(groups.keys()):
        node = groups[gidx]
        if node['objects']:
            objects.append(node)

    # Definition geometry is shared; report its vertices/faces once.
    for d in definitions.values():
        for sub in d.get('objects') or []:
            if sub.get('type') == 'mesh':
                n_v += len(sub.get('vertices') or [])
                n_f += len(sub.get('faces') or [])

    root = (root or ROOT_NAME).strip() or ROOT_NAME
    stats = {
        'objects': n_objects,
        'verts': n_v,
        'faces': n_f,
        'meshes': n_meshes,
        'lines': n_lines,
        'points': n_points,
        'materials': n_mat,
        'blocks': n_blocks,
        'groups': len(groups),
        'definitions': len(definitions),
        'skipped': n_skip,
        'root': root,
    }
    return {
        'units': 'mm',
        'root': root,
        'source': 'rhino',
        'revision': int(time.time() * 1000),
        'stats': stats,
        'definitions': definitions,
        'objects': objects,
    }


def _to_mesh(geo):
    if isinstance(geo, Rhino.Geometry.Mesh):
        return geo
    mp = Rhino.Geometry.MeshingParameters()
    mp.RelativeTolerance = MESH_TOLERANCE
    out = Rhino.Geometry.Mesh()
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


def _mesh_object(name, mesh, scale):
    if mesh is None or mesh.Vertices.Count == 0 or mesh.Faces.Count == 0:
        return None
    verts = []
    for i in range(mesh.Vertices.Count):
        v = mesh.Vertices[i]
        verts.append([round(v.X * scale, 1),
                      round(v.Y * scale, 1),
                      round(v.Z * scale, 1)])
    faces = []
    for i in range(mesh.Faces.Count):
        f = mesh.Faces[i]
        if f.IsQuad:
            quad = (f.A, f.B, f.C, f.D)
            pts = [tuple(verts[k]) for k in quad]
            if _planarity_error(pts) > PLANAR_TOL:
                faces.append([f.A, f.B, f.C])
                faces.append([f.A, f.C, f.D])
            else:
                faces.append([f.A, f.B, f.C, f.D])
        else:
            faces.append([f.A, f.B, f.C])
    return {'type': 'mesh', 'name': name, 'vertices': verts, 'faces': faces}


def _line_object(name, crv, scale):
    pts = []
    try:
        tol = CURVE_TOLERANCE / scale if scale > 0 else CURVE_TOLERANCE
        pl = crv.ToPolyline(tol, 0.1, 0.0, 0.0)
        if pl is not None:
            pts = [[round(p.X * scale, 1),
                    round(p.Y * scale, 1),
                    round(p.Z * scale, 1)] for p in pl.ToArray()]
    except Exception:
        pts = []
    if len(pts) < 2:
        return None
    return {'type': 'polyline', 'name': name, 'points': pts}


def _point_object(name, pt, scale):
    loc = pt.Location
    return {'type': 'point', 'name': name,
            'point': [round(loc.X * scale, 1),
                      round(loc.Y * scale, 1),
                      round(loc.Z * scale, 1)]}


# --------------------------------------------------------------------------- #
# payload write
# --------------------------------------------------------------------------- #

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


def _publish_slot():
    try:
        System.AppDomain.CurrentDomain.SetData(
            SLOT_KEY, {'ns': globals(), 'state': _state})
    except Exception:
        pass


def push(only_selected=True, root=None):
    """Export selected Rhino objects and write the SketchUp payload once."""
    _state['error'] = None
    _publish_slot()
    t0 = time.time()
    try:
        payload = build_payload(only_selected, root)
    except Exception as ex:
        _state['error'] = str(ex)
        _publish_slot()
        raise

    text = json.dumps(payload, separators=(',', ':'))
    ok = _atomic_write(text)
    now = time.time()
    st = payload['stats']
    _state['root'] = st['root']
    _state['objects'] = st['objects']
    _state['verts'] = st['verts']
    _state['faces'] = st['faces']
    _state['lines'] = st['lines']
    _state['points'] = st['points']
    _state['materials'] = st['materials']
    _state['blocks'] = st.get('blocks', 0)
    _state['groups'] = st.get('groups', 0)
    _state['definitions'] = st.get('definitions', 0)
    _state['skipped'] = st['skipped']
    _state['write_ms'] = (now - t0) * 1000.0
    _state['last'] = now
    if not ok:
        _publish_slot()
        raise IOError(_state.get('error') or 'payload write failed')
    _publish_slot()
    return dict(st)


def summary():
    s = _state
    return ('RH->SU  root=%s  objects=%d faces=%d lines=%d points=%d mats=%d blocks=%d groups=%d defs=%d  %.0fms  error=%s'
            % (s.get('root') or ROOT_NAME, s.get('objects', 0),
               s.get('faces', 0), s.get('lines', 0), s.get('points', 0),
               s.get('materials', 0), s.get('blocks', 0), s.get('groups', 0),
               s.get('definitions', 0), s.get('write_ms', 0.0),
               s.get('error')))


# --------------------------------------------------------------------------- #
# live mode: push when the Rhino selection (or its bounds) changes
# --------------------------------------------------------------------------- #

def _signature(doc):
    rows = []
    if doc is None:
        return ''
    try:
        selected = list(doc.Objects.GetSelectedObjects(False, False))
    except Exception:
        return ''
    for ob in selected:
        try:
            bb = ob.Geometry.GetBoundingBox(True)
            rows.append('%s:%.3f:%.3f:%.3f:%.3f:%.3f:%.3f' % (
                ob.Id, bb.Min.X, bb.Min.Y, bb.Min.Z,
                bb.Max.X, bb.Max.Y, bb.Max.Z))
        except Exception:
            try:
                rows.append(str(ob.Id))
            except Exception:
                pass
    rows.sort()
    return '|'.join(rows)


def _live_tick(sender, e):
    if not _live.get('enabled'):
        return
    try:
        doc = Rhino.RhinoDoc.ActiveDoc
        if doc is None:
            return
        sig = _signature(doc)
        if not sig:
            _live['last_sig'] = None
            return
        if sig == _live.get('last_sig'):
            return
        _live['last_sig'] = sig
        push(True)
        _live['pushes'] = _live.get('pushes', 0) + 1
    except Exception as ex:
        _state['error'] = '%s: %s' % (type(ex).__name__, ex)


def _detach_live():
    domain = System.AppDomain.CurrentDomain
    try:
        previous = domain.GetData(LIVE_SLOT_KEY)
    except Exception:
        previous = None
    if not previous:
        return
    try:
        timer = previous.get('timer')
        if timer is not None:
            timer.Stop()
            timer.Dispose()
    except Exception:
        pass
    try:
        domain.SetData(LIVE_SLOT_KEY, None)
    except Exception:
        pass


def register_live():
    _detach_live()
    timer = System.Windows.Forms.Timer()
    timer.Interval = LIVE_TICK_MS
    handler = System.EventHandler(_live_tick)
    timer.add_Tick(handler)
    timer.Start()

    _live['enabled'] = True
    _live['timer'] = timer
    _live['handler'] = handler
    _live['last_sig'] = None
    _live['pushes'] = 0

    System.AppDomain.CurrentDomain.SetData(LIVE_SLOT_KEY, {
        'timer': timer,
        'handler': handler,
        'ns': globals(),
    })
    _publish_slot()

    try:
        doc = Rhino.RhinoDoc.ActiveDoc
        sig = _signature(doc) if doc is not None else ''
        if sig:
            _live['last_sig'] = sig
            push(True)
            _live['pushes'] = 1
    except Exception as ex:
        _state['error'] = '%s: %s' % (type(ex).__name__, ex)

    return live_summary()


def unregister_live():
    _live['enabled'] = False
    try:
        timer = _live.get('timer')
        if timer is not None:
            timer.Stop()
            timer.Dispose()
    except Exception:
        pass
    _live['timer'] = None
    _live['handler'] = None
    try:
        System.AppDomain.CurrentDomain.SetData(LIVE_SLOT_KEY, None)
    except Exception:
        pass
    return 'live off'


def live_summary():
    if _live.get('enabled'):
        return 'live ON  pushes=%d  tick=%dms' % (
            _live.get('pushes', 0), LIVE_TICK_MS)
    return 'live off (SuLinkRhinoLive toggles)'


if globals().get('RHINO_TO_SU_AUTORUN', True):
    try:
        _st = push(True)
        print('RHINO_TO_SU: root=%s objects=%d faces=%d lines=%d points=%d mats=%d skipped=%d -> %s'
              % (_st['root'], _st['objects'], _st['faces'], _st['lines'],
                 _st['points'], _st['materials'], _st['skipped'], PAYLOAD))
    except Exception as _ex:
        print('RHINO_TO_SU: ' + str(_ex))
