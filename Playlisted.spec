# -*- mode: python ; coding: utf-8 -*-
import os
import shutil

import deno
import imageio_ffmpeg
from PyInstaller.utils.hooks import collect_all

datas = []
binaries = []
hiddenimports = []
for package in ('customtkinter', 'yt_dlp_ejs'):
    tmp_ret = collect_all(package)
    datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]

# ffmpeg and deno are bundled under fixed names, main.py looks for them there
os.makedirs('build', exist_ok=True)
shutil.copy(imageio_ffmpeg.get_ffmpeg_exe(), 'build/ffmpeg.exe')
datas += [('build/ffmpeg.exe', '.'), (deno.find_deno_bin(), '.')]


a = Analysis(
    ['main.py'],
    pathex=[],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=['imageio_ffmpeg', 'deno', 'numpy', 'PIL.ImageQt'],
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
    name='Playlisted',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
