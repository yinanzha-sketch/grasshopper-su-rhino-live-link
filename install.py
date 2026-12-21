"""Install the Grasshopper <-> SketchUp live link (repo edition).

Two things get deployed:

1. SketchUp plugin  -> <SketchUp Plugins>/gh_sync_su/ + two loader .rb files
2. Python bridges   -> a folder you pass with --target (default: none)

Usage
-----
    python install.py --target "C:\\path\\to\\project"
    python install.py                 # only the SketchUp plugin
    python install.py --check         # report what is already installed
    python install.py --su-plugins "<override Plugins dir>"

Nothing is overwritten without a backup: if a target file already exists and
its content differs, the old one is renamed to *.bak_<timestamp> first.
"""

from __future__ import print_function

import argparse
import os
import shutil
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
PLUGIN_SRC = os.path.join(HERE, 'sketchup-plugin')
PY_SRC = os.path.join(HERE, 'bridge')
PY_FILES = ['su_to_gh.py', 'align_su.py', 'gh_su_live.py', 'gh_push_selected.py',
            'rhino_to_su.py']


def stamp():
    return time.strftime('%Y%m%d_%H%M%S')


def find_su_plugins():
    """Return the newest SketchUp Plugins folder, or None."""
    candidates = []

    appdata = os.environ.get('APPDATA')
    if appdata:
        root = os.path.join(appdata, 'SketchUp')
        if os.path.isdir(root):
            for name in os.listdir(root):
                if not name.startswith('SketchUp'):
                    continue
                path = os.path.join(root, name, 'SketchUp', 'Plugins')
                if os.path.isdir(path):
                    candidates.append(path)

    home = os.path.expanduser('~')
    mac_root = os.path.join(home, 'Library', 'Application Support')
    if os.path.isdir(mac_root):
        for name in os.listdir(mac_root):
            if not name.startswith('SketchUp'):
                continue
            path = os.path.join(mac_root, name, 'SketchUp', 'Plugins')
            if os.path.isdir(path):
                candidates.append(path)

    if not candidates:
        return None
    candidates.sort(key=lambda p: (os.path.basename(p), p))
    return candidates[-1]


def copy_one(src, dst):
    if os.path.exists(dst):
        same = False
        try:
            with open(src, 'rb') as a, open(dst, 'rb') as b:
                same = a.read() == b.read()
        except Exception:
            same = False
        if same:
            print('  =  %s (unchanged)' % dst)
            return 'same'
        backup = dst + '.bak_' + stamp()
        shutil.move(dst, backup)
        print('  ~  %s (old -> %s)' % (dst, os.path.basename(backup)))
    else:
        print('  +  %s' % dst)
    shutil.copy2(src, dst)
    return 'copied'


def install_plugin(plugins_dir):
    print('SketchUp plugin -> %s' % plugins_dir)
    pkg = os.path.join(plugins_dir, 'gh_sync_su')
    if not os.path.isdir(pkg):
        os.makedirs(pkg)
    results = []
    results.append(copy_one(os.path.join(PLUGIN_SRC, 'gh_sync_su.rb'),
                            os.path.join(plugins_dir, 'gh_sync_su.rb')))
    results.append(copy_one(os.path.join(PLUGIN_SRC, 'zz_gh_sync_autostart.rb'),
                            os.path.join(plugins_dir, 'zz_gh_sync_autostart.rb')))
    for name in ('main.rb', 'server.rb', 'selection_push.rb', 'toolbar.rb'):
        results.append(copy_one(os.path.join(PLUGIN_SRC, 'gh_sync_su', name),
                                os.path.join(pkg, name)))
    icons_src = os.path.join(PLUGIN_SRC, 'gh_sync_su', 'icons')
    if os.path.isdir(icons_src):
        icons_dst = os.path.join(pkg, 'icons')
        if not os.path.isdir(icons_dst):
            os.makedirs(icons_dst)
        for name in sorted(os.listdir(icons_src)):
            if name.lower().endswith(('.svg', '.png')):
                results.append(copy_one(os.path.join(icons_src, name),
                                        os.path.join(icons_dst, name)))
    return results


def install_python(target):
    print('Python bridges -> %s' % target)
    if not os.path.isdir(target):
        os.makedirs(target)
    results = []
    for name in PY_FILES:
        results.append(copy_one(os.path.join(PY_SRC, name),
                                os.path.join(target, name)))
    return results


def check():
    print('repo root    : %s' % HERE)
    plugins = find_su_plugins()
    print('SU plugins dir: %s' % (plugins or 'NOT FOUND'))
    if plugins:
        for rel in ('gh_sync_su.rb', 'zz_gh_sync_autostart.rb',
                    os.path.join('gh_sync_su', 'server.rb'),
                    os.path.join('gh_sync_su', 'selection_push.rb'),
                    os.path.join('gh_sync_su', 'toolbar.rb')):
            path = os.path.join(plugins, rel)
            print('   %s %s' % ('OK ' if os.path.exists(path) else 'MISS', rel))
        icons = os.path.join(plugins, 'gh_sync_su', 'icons')
        n_icons = len([n for n in os.listdir(icons) if n.lower().endswith('.svg')]) \
            if os.path.isdir(icons) else 0
        print('   %s gh_sync_su/icons (%d svg)' % ('OK ' if n_icons >= 8 else 'MISS', n_icons))
    rhino = os.path.join(os.environ.get('APPDATA', ''),
                         'McNeel', 'Rhinoceros', '8.0', 'Plug-ins', 'GhSuLink.rhp')
    print('   %s %s' % ('OK ' if os.path.exists(rhino) else 'MISS', rhino))
    home = os.path.expanduser('~')
    for name in ('gh_sync_selection.json', 'gh_sync_align.json'):
        path = os.path.join(home, name)
        print('   %s %s' % ('OK ' if os.path.exists(path) else '--  ', path))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--target', help='folder for the Python bridge scripts')
    ap.add_argument('--su-plugins', help='override the detected SketchUp Plugins folder')
    ap.add_argument('--check', action='store_true', help='report installation state only')
    args = ap.parse_args()

    if args.check:
        check()
        return 0

    if not os.path.isdir(PLUGIN_SRC):
        print('ERROR: sketchup-plugin folder missing next to install.py')
        return 1

    plugins = args.su_plugins or find_su_plugins()
    if not plugins:
        print('ERROR: SketchUp Plugins folder not found. Pass --su-plugins "<path>".')
        return 1

    install_plugin(plugins)
    if args.target:
        install_python(os.path.abspath(args.target))
    else:
        print('Python bridges : skipped (no --target); SU plugin alone is installed')

    print('')
    print('Next:')
    print('  1. install the Rhino plugin: rhino-plugin\\install.bat')
    print('  2. restart SketchUp and Rhino')
    print('  3. Rhino command: SuLinkStatus')
    print('  4. calibrate coordinates once: SuLinkAlign (or run align_su.py)')
    return 0


if __name__ == '__main__':
    sys.exit(main())
