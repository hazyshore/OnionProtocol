# -*- mode: python ; coding: utf-8 -*-

import os
from PyInstaller.utils.hooks import collect_dynamic_libs, collect_submodules

datas = [
    ('icon.ico', '.'),
    ('icons', 'icons'),
    ('locales', 'locales'),
    ('third_party/7zip', 'tools/7-Zip'),
    ('tools/unity_mod_bridge', 'tools/unity_mod_bridge'),
    ('tools/blender_bridge', 'tools/blender_bridge'),
    ('resources/mod_templates', 'resources/mod_templates'),
    ('resources/licenses', 'resources/licenses'),
    ('resources/native_fbx', 'resources/native_fbx'),
]
if os.path.isdir('third_party/winrar'):
    datas.append(('third_party/winrar', 'tools/WinRAR'))

a = Analysis(
    ['main.py'],
    pathex=[],
    binaries=collect_dynamic_libs('ufbx'),
    datas=datas,
    hiddenimports=['msgpack', 'UnityPy', 'cryptography', 'requests', 'bs4', 'lxml'] + collect_submodules('ufbx'),
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='OnionProtocol',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=['icon.ico'],
)
