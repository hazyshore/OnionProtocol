# -*- mode: python ; coding: utf-8 -*-


a = Analysis(
    ['..\\tools\\cloudflare_r2_mod_mirror_worker\\upload_gui.py'],
    pathex=['..'],
    binaries=[],
    datas=[
        ('..\\tools\\cloudflare_r2_mod_mirror_worker\\upload_gui_uploaded_records.json', '.'),
    ],
    hiddenimports=['core.studio_csv_validator'],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    # The GUI optionally uses the ChaList preview helper when the full project
    # package is available.  Do not pull the entire core.koi_loader package
    # (and its heavy desktop dependencies) into the standalone uploader.
    excludes=['core.koi_loader'],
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
    name='OnionProtocol_ModUploader',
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
    icon=['..\\icon.ico'],
)
