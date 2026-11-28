# -*- mode: python ; coding: utf-8 -*-

from pathlib import Path

source = Path(SPECPATH).resolve()
shared = source.parent


def asset(path):
    return str(shared / path)

if not all((shared / path).is_file() for path in (
    'third_party/aria2/aria2c.exe',
    'third_party/megacmd/MEGAcmdServer.exe',
    'third_party/megacmd/MEGAcmdShell.exe',
    'third_party/monotorrent/OnionProtocol.MonoTorrentHost.exe',
    'third_party/plugin_metadata/OnionProtocol.PluginMetadataHost.exe',
)):
    raise RuntimeError(
        'Runtime tools are missing. Follow the PyInstaller section in v2/README.md to prepare '
        'aria2, MEGAcmd, MonoTorrent and the plugin metadata host.'
    )

datas = [
    (asset('icon.ico'), '.'),
    (asset('icons'), 'icons'),
    (asset('locales'), 'locales'),
    (asset('themes'), 'themes'),
    (asset('third_party/7zip'), 'tools/7-Zip'),
    (asset('resources/licenses'), 'resources/licenses'),
]
if not (shared / 'resources/plugin_cloud_public_key.pem').is_file():
    raise RuntimeError('resources/plugin_cloud_public_key.pem is required for a plugin-cloud build')
datas.append((asset('resources/plugin_cloud_public_key.pem'), 'resources'))
datas.append((asset('third_party/aria2'), 'tools/aria2'))
datas.append((asset('third_party/megacmd'), 'tools/megacmd'))
datas.append((asset('third_party/monotorrent'), 'tools/monotorrent'))
datas.append((asset('third_party/plugin_metadata'), 'tools/plugin_metadata'))

a = Analysis(
    [str(source / 'main.py')],
    pathex=[str(source)],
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
    icon=[asset('icon.ico')],
)
