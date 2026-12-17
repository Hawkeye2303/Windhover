# PyInstaller spec: the app as one folder with its exe (v0.73.0, docs/installer.md).
# Run through tools\build_installer.bat (or: pyinstaller --noconfirm packaging\windhover.spec
# from the repository root, with the build venv). Never packs userdata, samples, data_raw,
# a virtual environment or picture files other than our own logo: tools/check_bundle.py
# checks the result and fails the build otherwise.
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_submodules
from PyInstaller.utils.win32.versioninfo import (FixedFileInfo, StringFileInfo, StringStruct,
                                                 StringTable, VarFileInfo, VarStruct,
                                                 VSVersionInfo)

ROOT = Path(SPECPATH).parent
SRC = ROOT / "src"
sys.path.insert(0, str(SRC))
from windhover import APP_NAME, APP_VERSION, git_commit  # noqa: E402

WORK = Path(workpath)
WORK.mkdir(parents=True, exist_ok=True)

# The commit the exe was built from (About shows it; there is no .git in the exe). Read from
# the .git folder's own files (windhover.git_commit: worktrees and packed refs too), not by
# running git: the build runs with a clean PATH, no Git folders on it (CLAUDE.md section 6;
# 1.0.4 was built so, and its build_commit.txt came out empty while this ran `git`, 1.0.4.1).
commit = git_commit(ROOT)
(WORK / "build_commit.txt").write_text(commit, encoding="utf-8")

# The browser extension with the app's version in its manifest (1.0.1.13,
# tools/extension_package.py); tools/build_installer.bat puts the same copy into
# <program folder>\browser-extension, the folder Settings shows for Load unpacked.
sys.path.insert(0, str(ROOT / "tools"))
import extension_package  # noqa: E402
EXTENSION = extension_package.make_folder(WORK / "extension", APP_VERSION)

datas = [
    (str(ROOT / "data"), "data"),                                   # the shipped game data
    (str(SRC / "windhover" / "ui" / "assets"), "windhover/ui/assets"),   # our own logo
    (str(SRC / "windhover" / "pob" / "lua"), "windhover/pob/lua"),       # the PoB bridge
    # the item copies and trade texts beside the tests: the regex builder reads them
    # (regex_engine/lines.py), so the exe writes the same regexes as the source tree
    (str(ROOT / "tests" / "fixtures" / "items"), "tests/fixtures/items"),
    (str(ROOT / "tests" / "fixtures" / "regex" / "trade_texts.json"), "tests/fixtures/regex"),
    # the browser extension (v1.0.0.5; its helper is this exe with --browser-host). Since
    # 1.0.1.13 Settings shows <program folder>\browser-extension instead; this copy stays
    # for anyone who loaded it from here (an update keeps both current)
    (str(EXTENSION), "extension"),
    (str(ROOT / "LICENSE"), "."),
    (str(ROOT / "THIRD_PARTY_NOTICES.md"), "."),
    (str(WORK / "build_commit.txt"), "."),
]

numbers = (tuple(int(n) for n in APP_VERSION.split(".")) + (0, 0, 0))[:4]   # 1.0.0 -> 1.0.0.0
version = VSVersionInfo(
    ffi=FixedFileInfo(filevers=numbers, prodvers=numbers),
    kids=[StringFileInfo([StringTable("040904B0", [
        StringStruct("ProductName", APP_NAME),
        StringStruct("FileDescription", APP_NAME),
        StringStruct("FileVersion", APP_VERSION),
        StringStruct("ProductVersion", APP_VERSION),
        StringStruct("OriginalFilename", f"{APP_NAME}.exe"),
        StringStruct("LegalCopyright", "Copyright (c) 2026 The Windhover contributors (MIT)"),
    ])]), VarFileInfo([VarStruct("Translation", [0x0409, 1200])])])

a = Analysis(
    [str(ROOT / "packaging" / "entry.py")],
    pathex=[str(SRC)],
    datas=datas,
    hiddenimports=collect_submodules("windhover"),
    excludes=["tkinter", "tests", "unittest.mock"],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, [],
    exclude_binaries=True,
    name=APP_NAME,
    icon=str(SRC / "windhover" / "ui" / "assets" / "windhover.ico"),
    version=version,
    console=False,          # no console window; the helpers get their pipes all the same
    upx=False,
)
coll = COLLECT(exe, a.binaries, a.datas, name=APP_NAME, upx=False)
