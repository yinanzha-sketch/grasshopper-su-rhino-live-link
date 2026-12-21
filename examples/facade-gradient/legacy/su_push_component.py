# Installs the GH -> SketchUp live bridge once when this definition loads.
# The heavy lifting lives next to this .gh file:
#   gh_su_live.py  - generic: pushes whatever the document previews
#   gh_su_bridge.py - the old hand-wired facade version (fallback)
import os

_g = globals()
_base = None
try:
    _fp = ghenv.Component.OnPingDocument().FilePath
    if _fp:
        _base = os.path.dirname(_fp)
except Exception:
    pass

_cands = []
if _base:
    _cands.append(os.path.join(_base, 'gh_su_live.py'))
    _cands.append(os.path.join(_base, 'gh_su_bridge.py'))
_cands.append(r'C:\Users\zhangyinan1\WorkBuddy\2026-11-19-16-11-41\gh_su_live.py')
_cands.append(r'C:\Users\zhangyinan1\WorkBuddy\2026-11-19-16-11-41\gh_su_bridge.py')

BRIDGE = None
for _p in _cands:
    if _p and os.path.exists(_p):
        BRIDGE = _p
        break

if BRIDGE is None:
    a = 'BRIDGE NOT FOUND'
else:
    _g['GH_SU_AUTORUN'] = True
    _g['GH_SU_QUIET'] = True
    exec(compile(open(BRIDGE).read(), BRIDGE, 'exec'), _g)
    a = 'LIVE  ' + _g['summary']()
