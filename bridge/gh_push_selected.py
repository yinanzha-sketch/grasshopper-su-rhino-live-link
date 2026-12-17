"""Push only the geometry of the selected Grasshopper components.

Run from Rhino's command line:

    _-RunPythonScript "<folder containing this file>\\gh_push_selected.py"

Selection is whatever is highlighted on the GH canvas. This is the practical
way to inspect one step of a big definition: a 400-battery file can hold a
million faces, and pushing it whole locks SketchUp.

No listener is registered - it is a one-shot push, so the next solve does not
overwrite what you are looking at.
"""

import os

BASE = os.path.dirname(os.path.abspath(__file__)) if '__file__' in globals() else os.getcwd()
LIB = os.path.join(BASE, 'gh_su_live.py')

ns = {'__name__': 'gh_su_live_selected', 'GH_SU_AUTORUN': False}
exec(open(LIB, 'rb').read(), ns)

selected = ns['selected_objects']()
if not selected:
    print('GH_PUSH_SELECTED: nothing selected on the Grasshopper canvas')
else:
    names = [getattr(o, 'NickName', '?') for o in selected]
    print('GH_PUSH_SELECTED: %d object(s) -> %s' % (len(selected), ', '.join(names)))
    stats = ns['push_selected']()
    print('GH_PUSH_SELECTED: objects=%d meshes=%d faces=%d lines=%d points=%d -> %s'
          % (stats['objects'], stats['meshes'], stats['faces'],
             stats['lines'], stats['points'], os.path.join(os.path.expanduser('~'), 'gh_sync_payload.json')))
