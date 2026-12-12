# -*- mode: python ; coding: utf-8 -*-
# 晋江市虹启智信息咨询工作室
# 飞扬研发中心
# 负责人 吴赐虹

import os

# 项目根目录（spec 在 installer/ 下）
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(SPEC)))

block_cipher = None

a = Analysis(
    [os.path.join(ROOT, 'installer', 'agent_entry.py')],
    pathex=[ROOT],
    binaries=[],
    datas=[],
    hiddenimports=[
        'core',
        'core.protocol',
        'core.session',
        'core.audit',
        'core.safety',
        'core.runtime_paths',
        'core.repair_rules',
        'core.ai_engine',
        'agent',
        'agent.agent',
        'agent.executor',
        'agent.agent_tray',
        'controller',
        'controller.cli',
        'tkinter',
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=['numpy', 'pandas', 'matplotlib', 'PIL', 'pytest'],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.zipfiles,
    a.datas,
    [],
    name='WorkingOpsAgent',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,          # windowed：无控制台黑框
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=None,
)
