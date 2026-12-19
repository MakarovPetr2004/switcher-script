"""Сборка MSwitcher.app. Запускает build.sh: он выбирает процессор, готовит значок, ставит
минимальную версию macOS и подписывает результат — сам по себе этот файл готового приложения
не даёт."""

import os
import sys
from pathlib import Path

ROOT = Path(SPECPATH).parents[1]
ARCH = os.environ["MSWITCHER_ARCH"]
WORK = Path(os.environ["MSWITCHER_WORK"])
sys.path.insert(0, str(ROOT))

from switcher import __version__  # noqa: E402

analysis = Analysis(
    [str(ROOT / "install/macos/mswitcher_main.py")],
    pathex=[str(ROOT)],
    # туда же, где файл ищет switcher/ui/app_icon.py: рядом с модулем
    datas=[(str(ROOT / "switcher/ui/assets/mswitcher.svg"), "switcher/ui/assets")],
    excludes=["tkinter", "switcher.linux", "switcher.ui.linux"],
)
exe = EXE(
    PYZ(analysis.pure),
    analysis.scripts,
    exclude_binaries=True,
    name="MSwitcher",
    console=False,
    upx=False,
    target_arch=ARCH,
)
files = COLLECT(exe, analysis.binaries, analysis.datas, name="MSwitcher", upx=False)
app = BUNDLE(
    files,
    name="MSwitcher.app",
    icon=str(WORK / "MSwitcher.icns"),
    bundle_identifier="net.local.mswitcher",
    version=__version__,
    info_plist={
        "CFBundleDisplayName": "MSwitcher",
        "CFBundleDevelopmentRegion": "ru",
        "CFBundleVersion": __version__,
        "LSUIElement": True,
        "NSHighResolutionCapable": True,
    },
)
