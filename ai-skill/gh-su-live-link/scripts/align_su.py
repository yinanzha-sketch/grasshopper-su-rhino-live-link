"""One-click align for the SketchUp push.

Run from Rhino's command line:

    _-RunPythonScript "<folder containing align_su.py>\\align_su.py"

Behaviour:
  * something selected in Rhino -> the SU push is moved onto it (exact anchor)
  * nothing selected             -> size fingerprint search, applied only when
                                    exactly one Rhino object matches

The calibration is written to %USERPROFILE%\\gh_sync_align.json and reused by
every later push, so this is a one-off operation per project.
"""

import os

# Works both from the project folder and from a copied skill package.
BASE = os.environ.get('GH_SU_DIR')
if not BASE:
    try:
        BASE = os.path.dirname(os.path.abspath(__file__))
    except NameError:
        BASE = os.getcwd()

BRIDGE = os.path.join(BASE, 'su_to_gh.py')

if not os.path.exists(BRIDGE):
    raise RuntimeError('bridge not found: %s' % BRIDGE)

# Re-exec the bridge so this script always uses the current build.
ns = {'__name__': '__main__'}
exec(open(BRIDGE, 'rb').read(), ns)
ns['check']()

import Rhino

doc = Rhino.RhinoDoc.ActiveDoc
selected = list(doc.Objects.GetSelectedObjects(False, False)) if doc else []

try:
    if selected:
        result = ns['align_to_selected']()
    else:
        result = ns['auto_align']()
except Exception as ex:
    result = 'ERROR %s: %s' % (type(ex).__name__, ex)

print(result)
Rhino.RhinoApp.WriteLine(str(result))
