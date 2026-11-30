# -*- mode: python ; coding: utf-8 -*-
"""
PyInstaller spec file for Google AI Sidebar
Builds a standalone Windows executable with no console window
"""

import sys
from pathlib import Path

# Get the project directory
project_dir = Path(SPEC_FILE_DIR)

# Main application
a = Analysis(
    ['main.py'],
    pathex=[str(project_dir)],
    binaries=[],
    datas=[
    ],
    hiddenimports=[
        'pywebview',
        'pystrich',
        'PIL',
        'screeninfo',
        'keyboard',
        'ctypes',
        'platform',
        'threading',
        'json',
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        'tkinter',
        'unittest',
        'email',
        'http',
        'urllib',
        'xml',
        'test',
        'numpy',
        'scipy',
    ],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=None,
    noarchive=False,
)

#PYZ archive for Python modules
pyz = PYZ(
    a.pure,
    a.zipped_data,
    cipher=None
)

#Executable configuration
exe = EXE(
    pyz,
    a.scripts,
    a.datas,
    [],
    name='GoogleAI_Sidebar',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,  # No console window
    disable_window_active_trace=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=None,
)

# Additional analysis for WebView2 dependencies
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    name='GoogleAI_Sidebar',
)