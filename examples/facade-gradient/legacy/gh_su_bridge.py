# -*- coding: utf-8 -*-
"""
GH -> SketchUp live bridge (Rhino side).

Reads the "facade" Grasshopper canvas, rebuilds a lightweight mesh payload
(analytic cylinders, no brep tessellation) and writes it to
~/gh_sync_payload.json whenever the GH solution finishes.

The SketchUp side (gh_sync_su plugin) polls that file and rebuilds the
GH_Sync_Root group in place.

Register by executing this file inside Rhino (exec of this path).
"""

import json
import math
import os
import time

import System
import Rhino
import Grasshopper as gh

try:
    _text = unicode  # Rhino 7 / IronPython
except NameError:
    _text = str

PAYLOAD = os.path.join(os.path.expanduser('~'), 'gh_sync_payload.json')

# ---- component guids on the "facade" canvas -------------------------------
G_W = '6cd51763-3bf4-4f01-8fca-ab9e3c1d4a70'
G_H = '5e6eb9af-b1a6-4530-9681-38fe82ad0a20'
G_NX = '0e63063e-2dc4-4b5e-a3da-95b2e63a7963'
G_NZ = '652623f6-be8a-4ef4-a1d6-4f117b331309'
G_RMIN = 'c16b5005-7e85-400a-a1f2-07d77854a16d'
G_RMAX = '249e0f60-c6ef-470f-8f03-6ef33cc1270b'
G_DEP = '629eb537-8df8-4942-9970-acd883cfb592'
G_PIVX = 'f34a7899-3564-491b-a2f9-4dba302c15da'
G_PIVZ = '00123fe8-987d-4a85-b087-c7e5ee48763a'
G_CIR = 'bfab90f3-6a17-481f-9185-1470315dfa50'
G_PAN = '056b8c0f-fd83-43e1-84b0-970a7ed5d6ff'
G_SWATCH = '5ede0b1b-8fb6-4f4f-94dd-b85008d0fb27'   # Colour Swatch -> SU material

SEG = 12          # segments per cylinder
THROTTLE = 0.18   # min seconds between writes while dragging
IDLE_LAG = 0.10   # flush a pending write after the drag settles
CLAMP_INSIDE = True   # pull circle centres in so no circle hangs off the panel


def _gdoc():
    return gh.Instances.ActiveCanvas.Document


def _by_guid(doc):
    out = {}
    for obj in doc.Objects:
        try:
            out[str(obj.InstanceGuid)] = obj
        except Exception:
            pass
    return out


def _slider(comps, guid, default):
    obj = comps.get(guid)
    if obj is None:
        return default
    try:
        return float(obj.Slider.Value)
    except Exception:
        return default


def _first_geo(comps, guid):
    obj = comps.get(guid)
    if obj is None:
        return None
    try:
        vd = obj.Params.Output[0].VolatileData
        for path in vd.Paths:
            for goo in vd.get_Branch(path):
                return goo.Value if hasattr(goo, 'Value') else goo
    except Exception:
        pass
    return None


def _circles(comps):
    obj = comps.get(G_CIR)
    res = []
    if obj is None:
        return res
    vd = obj.Params.Output[0].VolatileData
    for path in vd.Paths:
        for goo in vd.get_Branch(path):
            try:
                circ = goo.Value
                res.append((circ.Center.X, circ.Center.Z, circ.Radius))
            except Exception:
                pass
    return res


def _swatch(comps):
    """Read the GH Colour Swatch and return [r, g, b, a], or None."""
    obj = comps.get(G_SWATCH)
    if obj is None:
        return None
    try:
        c = obj.SwatchColour
        return [int(c.R), int(c.G), int(c.B), int(c.A)]
    except Exception:
        return None


def _panel_bbox(comps, circles):
    geo = _first_geo(comps, G_PAN)
    if geo is not None:
        try:
            bb = geo.GetBoundingBox(True)
            return bb.Min.X, bb.Max.X, bb.Min.Z, bb.Max.Z
        except Exception:
            pass
    if circles:
        return (min(c[0] - c[2] for c in circles),
                max(c[0] + c[2] for c in circles),
                min(c[1] - c[2] for c in circles),
                max(c[1] + c[2] for c in circles))
    return -4000.0, 4000.0, -2250.0, 2250.0


def build_payload():
    doc = _gdoc()
    comps = _by_guid(doc)
    dep = abs(_slider(comps, G_DEP, 150.0))
    circles = _circles(comps)
    x0, x1, z0, z1 = _panel_bbox(comps, circles)

    verts = []
    faces = []

    def add(x, y, z):
        verts.append([round(x, 1), round(y, 1), round(z, 1)])
        return len(verts) - 1

    faces.append([add(x0, 0, z0), add(x1, 0, z0), add(x1, 0, z1), add(x0, 0, z1)])

    step = 2.0 * math.pi / SEG
    cos = math.cos
    sin = math.sin
    kept = 0

    for cx, cz, r in circles:
        if r <= 0.05:
            continue
        if CLAMP_INSIDE:
            if 2.0 * r < (x1 - x0):
                cx = min(max(cx, x0 + r), x1 - r)
            if 2.0 * r < (z1 - z0):
                cz = min(max(cz, z0 + r), z1 - r)

        base = len(verts)
        for k in range(SEG):
            a = k * step
            ax = cx + r * cos(a)
            az = cz + r * sin(a)
            verts.append([round(ax, 1), 0.0, round(az, 1)])
            verts.append([round(ax, 1), round(-dep, 1), round(az, 1)])
        for k in range(SEG):
            k2 = (k + 1) % SEG
            f0 = base + 2 * k
            f1 = base + 2 * k2
            b0 = f0 + 1
            b1 = f1 + 1
            faces.append([f0, f1, b1, b0])
        kept += 1

    colour = _swatch(comps)
    obj = {
        'type': 'mesh',
        'name': 'GH_Facade',
        'id': 'facade',
        'vertices': verts,
        'faces': faces,
    }
    if colour is not None:
        obj['material'] = {'color': colour}

    return {
        'units': 'mm',
        'revision': int(time.time() * 1000),
        'stats': {'circles': kept, 'dep': round(dep, 1),
                  'colour': colour,
                  'panel': [round(x0, 1), round(x1, 1), round(z0, 1), round(z1, 1)]},
        'objects': [obj],
    }


_state = {'last': 0.0, 'pending': False, 'writes': 0,
          'write_ms': 0.0, 'total_ms': 0.0}


_replace = getattr(os, 'replace', None)
if _replace is None:                      # IronPython 2.7 has no os.replace
    def _replace(src, dst):
        if os.path.exists(dst):
            os.remove(dst)
        os.rename(src, dst)


def _publish(tmp, dst, text):
    """Move the finished payload into place, tolerating a reader holding it open.

    SketchUp polls this file every ~0.1s; on Windows the delete/move fails while
    the reader has it open, so retry briefly and fall back to an in-place write
    (the SketchUp side re-reads when JSON does not parse).
    """
    for _ in range(12):
        try:
            _replace(tmp, dst)
            return True
        except (OSError, IOError):
            time.sleep(0.012)
    try:
        handle = open(dst, 'w')
        try:
            handle.write(text)
        finally:
            handle.close()
        try:
            os.remove(tmp)
        except OSError:
            pass
        return True
    except (OSError, IOError):
        return False


def _write():
    t0 = time.time()
    payload = build_payload()
    text = json.dumps(payload, separators=(',', ':'))
    tmp = PAYLOAD + '.tmp'
    handle = open(tmp, 'w')
    try:
        handle.write(text)
    finally:
        handle.close()
    if not _publish(tmp, PAYLOAD, text):
        raise IOError('payload busy: %s' % PAYLOAD)
    now = time.time()
    _state['last'] = now
    _state['write_ms'] = (now - t0) * 1000.0
    _state['total_ms'] = (now - t0) * 1000.0
    _state['writes'] += 1
    _state['pending'] = False


def _on_solve(sender, args):
    try:
        if time.time() - _state['last'] >= THROTTLE:
            _write()
        else:
            _state['pending'] = True
    except Exception as exc:
        print('gh_su_bridge solve error: %s' % exc)


def _on_idle(sender, args):
    if _state['pending'] and (time.time() - _state['last']) >= IDLE_LAG:
        try:
            _write()
        except Exception as exc:
            _state['pending'] = False
            print('gh_su_bridge idle error: %s' % exc)


def register():
    doc = _gdoc()
    domain = System.AppDomain.CurrentDomain
    prev = domain.GetData('gh_su_bridge')
    if prev is not None:
        try:
            prev['doc'].SolutionEnd -= prev['solve']
        except Exception:
            pass
        try:
            Rhino.RhinoApp.Idle -= prev['idle']
        except Exception:
            pass
    doc.SolutionEnd += _on_solve
    Rhino.RhinoApp.Idle += _on_idle
    domain.SetData('gh_su_bridge', {'doc': doc, 'solve': _on_solve, 'idle': _on_idle})
    _write()
    return _state


def stats():
    return dict(_state)


def write_once():
    """Build the payload and write it. Used by the in-canvas GhPython trigger."""
    _write()
    return dict(_state)


def summary():
    info = build_payload()['stats']
    return 'circles=%d dep=%s size=%.0fKB' % (
        info['circles'], info['dep'], os.path.getsize(PAYLOAD) / 1024.0)


# Module-level auto-registration. Two entry paths use this file:
#   1) manual exec inside Rhino  -> registers a SolutionEnd listener (GH_SU_AUTORUN default)
#   2) GhPython component in the canvas -> only calls write_once() per solve
#      (that component seeds globals with GH_SU_AUTORUN=False)
if globals().get('GH_SU_AUTORUN', True):
    register()
    if not globals().get('GH_SU_QUIET', False):
        print('gh_su_bridge registered  write_ms=%.1f  size=%.1fKB  payload=%s'
              % (_state['write_ms'], os.path.getsize(PAYLOAD) / 1024.0, PAYLOAD))
        print(summary())
