# -*- mode: python ; coding: utf-8 -*-

import os

if not os.path.isfile('third_party/aria2/aria2c.exe') or not os.path.isfile('third_party/megacmd/MEGAcmdServer.exe') or not os.path.isfile('third_party/megacmd/MEGAcmdShell.exe') or not os.path.isfile('third_party/monotorrent/OnionProtocol.MonoTorrentHost.exe') or not os.path.isfile('third_party/plugin_metadata/OnionProtocol.PluginMetadataHost.exe'):
    raise RuntimeError(
        'Mod transfer runtimes are missing. Stage pinned aria2c, MEGAcmd and MonoTorrent binaries before packaging.'
    )

datas = [
    ('icon.ico', '.'),
    ('icons', 'icons'),
    ('locales', 'locales'),
    ('third_party/7zip', 'tools/7-Zip'),
    ('resources/licenses', 'resources/licenses'),
]
if os.path.isfile('resources/plugin_cloud_public_key.pem'):
    datas.append(('resources/plugin_cloud_public_key.pem', 'resources'))
elif os.environ.get('ONION_REQUIRE_PLUGIN_CLOUD_KEY') == '1':
    raise RuntimeError('resources/plugin_cloud_public_key.pem is required for a production plugin-cloud build')
if os.path.isdir('third_party/winrar'):
    datas.append(('third_party/winrar', 'tools/WinRAR'))
datas.append(('third_party/aria2', 'tools/aria2'))
datas.append(('third_party/megacmd', 'tools/megacmd'))
datas.append(('third_party/monotorrent', 'tools/monotorrent'))
datas.append(('third_party/plugin_metadata', 'tools/plugin_metadata'))

a = Analysis(
    ['main.py'],
    pathex=[],
    binaries=[],
    datas=datas,
    hiddenimports=['msgpack', 'UnityPy', 'cryptography', 'requests', 'urllib3', 'bs4', 'lxml'],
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
