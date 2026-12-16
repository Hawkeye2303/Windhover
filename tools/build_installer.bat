@echo off
rem Builds the Windhover installer from a clean checkout with one command (docs/installer.md
rem "Building"). Everything it downloads or makes stays in .build-tools\ (git-ignored):
rem   venv\        Python 3.13 with PySide6 Essentials and PyInstaller, exact versions and
rem                SHA-256 hashes from packaging\build-requirements.txt
rem   innosetup\   Inno Setup 6.7.4, downloaded only when missing, after asking; its SHA-256
rem                and its signature (Pyrsys B.V.) are checked before it runs
rem   dist\        the app folder (PyInstaller), checked by tools\check_bundle.py
rem   installer\   Windhover-<version>-setup.exe
rem Game data a source copy may lack (data\regex_own\, data\currency_names.json) is made
rem first by tools\generate_game_data.py, after asking; nothing happens when it is there.
rem Usage: tools\build_installer.bat [--yes]     (--yes: download Inno Setup and the game
rem        data without asking; the game data then needs WINDHOVER_CONTACT set)
setlocal EnableExtensions
cd /d "%~dp0.."
set "ROOT=%CD%"
set "TOOLS=%ROOT%\.build-tools"
set "VENV=%TOOLS%\venv"
set "PY=%VENV%\Scripts\python.exe"
set "ISCC=%TOOLS%\innosetup\ISCC.exe"
set "INNO_VERSION=6.7.4"
set "INNO_URL=https://github.com/jrsoftware/issrc/releases/download/is-6_7_4/innosetup-6.7.4.exe"
set "INNO_SHA256=A549929319F9120716677C685535CA4671E4B937B5FDC87E2585F32D8EB30E8C"
set "INNO_SIGNER=CN=Pyrsys B.V.*"

echo [1/6] Build environment (.build-tools\venv)
if not exist "%PY%" (
    py -3.13 -m venv "%VENV%" || goto :fail
)
set "LINKS="
if exist "%TOOLS%\wheels" set LINKS=--find-links "%TOOLS%\wheels"
"%PY%" -m pip install --quiet --disable-pip-version-check --require-hashes %LINKS% -r packaging\build-requirements.txt || goto :fail

echo [2/6] Game data
"%PY%" tools\generate_game_data.py %1 || goto :fail

echo [3/6] Inno Setup %INNO_VERSION%
if not exist "%ISCC%" call :get_inno %1 || goto :fail

echo [4/6] The app (PyInstaller, one folder)
"%PY%" -m PyInstaller --noconfirm --clean --log-level WARN --distpath "%TOOLS%\dist" --workpath "%TOOLS%\work" packaging\windhover.spec || goto :fail

echo [5/6] Browser extension and bundle check
rem the extension with the app's version, at <program folder>\browser-extension (1.0.1.13)
"%PY%" tools\extension_package.py folder "%TOOLS%\dist\Windhover\browser-extension" || goto :fail
"%PY%" tools\check_bundle.py "%TOOLS%\dist\Windhover" || goto :fail

echo [6/6] The installer (Inno Setup)
"%PY%" tools\installer_lists.py "%TOOLS%\work\installer" || goto :fail
set /p VERSION=<"%TOOLS%\work\installer\version.txt"
"%ISCC%" /Q "/DGenDir=%TOOLS%\work\installer" "/DDistDir=%TOOLS%\dist\Windhover" "/DOutDir=%TOOLS%\installer" packaging\windhover.iss || goto :fail
set "SETUP=%TOOLS%\installer\Windhover-%VERSION%-setup.exe"
if not exist "%SETUP%" goto :fail
echo.
for %%f in ("%SETUP%") do echo Installer: %%~ff  (%%~zf bytes)
for /f "usebackq delims=" %%h in (`powershell -NoProfile -Command "(Get-FileHash -Algorithm SHA256 -LiteralPath $env:SETUP).Hash.ToLower()"`) do echo SHA-256:   %%h
echo Next for a release: tools\release.py (docs/installer.md "Releasing").
exit /b 0

:get_inno
if exist "%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe" (
    set "ISCC=%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe"
    exit /b 0
)
if exist "%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe" (
    set "ISCC=%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe"
    exit /b 0
)
echo Inno Setup %INNO_VERSION% is needed: about 10.6 MB from its official release,
echo   %INNO_URL%
echo It is installed for this user only into .build-tools\innosetup (no admin rights).
if /i not "%~1"=="--yes" (
    choice /M "Download it"
    if errorlevel 2 exit /b 1
)
if not exist "%TOOLS%\downloads" mkdir "%TOOLS%\downloads"
set "INNO_FILE=%TOOLS%\downloads\innosetup-%INNO_VERSION%.exe"
curl -fsSL -o "%INNO_FILE%" "%INNO_URL%" || exit /b 1
powershell -NoProfile -Command "$f=$env:INNO_FILE; if ((Get-FileHash -Algorithm SHA256 -LiteralPath $f).Hash -ne $env:INNO_SHA256) { Write-Host 'Inno Setup: SHA-256 does not match: not run.'; exit 1 }; $s=Get-AuthenticodeSignature -LiteralPath $f; if ($s.Status -ne 'Valid' -or $s.SignerCertificate.Subject -notlike $env:INNO_SIGNER) { Write-Host 'Inno Setup: signature not valid: not run.'; exit 1 }; Write-Host ('Inno Setup: SHA-256 and signature checked (' + $s.SignerCertificate.Subject + ')')" || exit /b 1
start "" /wait "%INNO_FILE%" /VERYSILENT /SUPPRESSMSGBOXES /NORESTART /CURRENTUSER /PORTABLE=1 /NOICONS "/DIR=%TOOLS%\innosetup"
if not exist "%TOOLS%\innosetup\ISCC.exe" exit /b 1
set "ISCC=%TOOLS%\innosetup\ISCC.exe"
exit /b 0

:fail
echo.
echo Build stopped: see the messages above.
exit /b 1
