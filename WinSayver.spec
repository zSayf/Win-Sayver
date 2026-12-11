# -*- mode: python ; coding: utf-8 -*-
from pathlib import Path
import PyQt6

a = Analysis(
    ['win_sayver_poc\\main_gui.py'],
    pathex=[],
    binaries=[],
    datas=[('assets/icon.png', 'assets'), ('assets/icon.ico', 'assets')],
    hiddenimports=['ai_workflow', 'ai_config_panel', 'model_catalog', 'public_http', 'system_context', 'win32crypt'],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=['scripts/frozen_smoke_logging.py'],
    excludes=['pytest', 'IPython', 'notebook', 'jupyter', 'matplotlib', 'PyQt6.QtWebEngineWidgets', 'PyQt6.QtQml', 'tkinter'],
    noarchive=False,
    optimize=0,
)
# Qt uses Windows' unversioned ICU interface. Dependency scanning can instead
# collect an incompatible ICU from developer tools on PATH (versioned exports).
# Windows 10/11 provide this interface; leave its implementation to the OS.
a.binaries = [
    entry for entry in a.binaries
    if Path(entry[0]).name.lower() not in {'icuuc.dll', 'icuin.dll'}
    and not Path(entry[0]).name.lower().startswith('icudt')
]
# Qt 6.11 uses a newer MSVC runtime than the Python 3.11 installation.
# The bootloader loads root DLLs first; keep those and Qt's copies identical.
qt_bin = Path(PyQt6.__file__).resolve().parent / 'Qt6' / 'bin'
crt_names = {'vcruntime140.dll', 'vcruntime140_1.dll', 'msvcp140.dll', 'msvcp140_1.dll', 'msvcp140_2.dll'}
a.binaries = [
    (name, str(qt_bin / Path(name).name), kind)
    if Path(name).name.lower() in crt_names and (qt_bin / Path(name).name).is_file()
    else (name, source, kind)
    for name, source, kind in a.binaries
]
# Keep every Qt runtime DLL at the extraction root too. Windows searches its
# system directory before PATH for dependencies of extension modules.
root_names = {name.lower() for name, _, _ in a.binaries}
for name in sorted(crt_names):
    runtime_dll = next((p for p in qt_bin.glob('*.dll') if p.name.lower() == name), None)
    if runtime_dll is not None and name not in root_names:
        a.binaries.append((runtime_dll.name, str(runtime_dll), 'BINARY'))
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='WinSayver',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon='assets/icon.ico',
)
