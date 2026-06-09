# -*- mode: python ; coding: utf-8 -*-

import os
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files


datas = [
    ('dictionary.py', '.'),
    ('crypto_utils.py', '.'),
    ('db_utils.py', '.'),
]
datas += collect_data_files('flet', includes=['controls/**/*.json'])

flet_client_archive = os.environ.get('FLET_CLIENT_ARCHIVE')
if flet_client_archive and Path(flet_client_archive).is_file():
    datas.append((flet_client_archive, 'flet_desktop/app'))

a = Analysis(
    ['gui.py'],
    pathex=[],
    binaries=[],
    datas=datas,
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=['matplotlib', 'numpy', 'IPython', 'PIL', 'pandas', 'scipy', 'jedi', 'parso', 'pygments', 'rich', 'setuptools', 'pkg_resources', 'chardet'],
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
    name='Typeless Migrator',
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
)
app = BUNDLE(
    exe,
    name='Typeless Migrator.app',
    icon=None,
    bundle_identifier='com.mercy719.typeless-migrator',
)
