# -*- mode: python ; coding: utf-8 -*-

import os

datas = [
    ('icon.ico', '.'),
    ('icons', 'icons'),
    ('third_party/7zip', 'tools/7-Zip'),
    ('tools/unity_mod_bridge', 'tools/unity_mod_bridge'),
    ('tools/blender_bridge', 'tools/blender_bridge'),
]
if os.path.isdir('third_party/winrar'):
    datas.append(('third_party/winrar', 'tools/WinRAR'))

a = Analysis(
    ['main.py'],
    pathex=[],
    binaries=[],
    datas=datas,
    hiddenimports=['msgpack', 'UnityPy', 'cryptography', 'requests', 'bs4', 'lxml'],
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
