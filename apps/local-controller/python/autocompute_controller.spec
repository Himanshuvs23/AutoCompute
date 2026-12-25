# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller onedir spec for the AutoCompute Python controller.

Build (from repo root):
    swift build --package-path apps/local-controller/swift -c release
    pyinstaller apps/local-controller/python/autocompute_controller.spec \
        --distpath apps/local-controller/python/dist --workpath /tmp/autocompute-pyinstaller

The frozen controller binary (`autocompute-controller`) is bundled into
the Electron app under `resources/controller/` next to the native helper.
"""

import os

ROOT = os.path.abspath(os.path.join(SPECPATH, "..", "..", "..", ".."))
CONTROLLER_DIR = os.path.join(ROOT, "apps", "local-controller", "python")

datas = []
binaries = []
hiddenimports = [
    "autocompute_controller.main",
    "autocompute_controller.loop",
    "autocompute_controller.client",
    "autocompute_controller.model",
    "autocompute_controller.policy",
    "autocompute_controller.protocol",
    "autocompute_controller.voice_adapter",
    "autocompute_controller.audio",
    "autocompute_controller.audio.hold",
    "autocompute_controller.audio.parakeet",
    "autocompute_controller.audio.recorder",
    "autocompute_controller.audio.tts",
    "autocompute_controller.redaction",
]

a = Analysis(
    [os.path.join(CONTROLLER_DIR, "autocompute_controller", "main.py")],
    pathex=[CONTROLLER_DIR, os.path.join(ROOT, "packages", "protocol", "python")],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="autocompute-controller",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=True,
    disable_windowed_traceback=False,
    argv_emulation=False,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="autocompute-controller",
)
