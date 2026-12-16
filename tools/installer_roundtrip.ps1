<#
Installs, checks, starts, quits and uninstalls Windhover once, then lists anything left behind
outside the userdata folder (docs/installer.md "Round trip"). For repeated install/uninstall
tests on this Windows account.

    powershell -NoProfile -ExecutionPolicy Bypass -File tools\installer_roundtrip.ps1
        [-Installer <setup.exe>]   default: the newest in .build-tools\installer
        [-KeepTestUserdata]        keep the userdata folder the test run created

Steps: silent install with a desktop shortcut; check the program files (the browser extension's
folder too), shortcuts and the uninstall entry; start the app once and wait for it; tick Start
with Windows the way the app does (one HKCU Run value pointing to the exe); Install the browser
extension's helper the way Settings does in the installed app (v1.0.0.5: browser/install.py,
host.bat runs "Windhover.exe --browser-host"), start that host the way Chrome does (cmd.exe,
the extension's origin, pipes) and send it one "hello": the running app must answer; quit the app with "Windhover.exe --quit" (its
normal quit, which ends the keyboard helper and the PoB worker); silent uninstall; compare
files and HKCU\Software with the state before. Ends with "nothing left" or one line per
leftover. Windows' own records of a program that ran (MuiCache, Compatibility Assistant,
UserAssist, Windows Backup's AppListBackup, Search's JumplistData) are listed separately:
Windows writes them, an uninstaller doesn't edit Windows' own data.
If the userdata folder didn't exist before, the one this test created is removed at the end
(unless -KeepTestUserdata): a silent uninstall always keeps userdata, which is checked first.
The browser helper's two keys (HKCU\Software\Google\Chrome\NativeMessagingHosts\
windhover.trade_bridge and the same under Microsoft\Edge) are shared by every copy of the app
of this Windows user: their values before the test (a source checkout's, usually) are saved
first, also to a .reg file in the logs folder, and put back at the end, even after a failure.
#>
param([string]$Installer = "", [switch]$KeepTestUserdata)
$ErrorActionPreference = "Stop"
$Name = "Windhover"
$AppId = "{02AFA9D0-2C58-4D40-9375-44E55F60ED7F}_is1"
$Root = Split-Path -Parent $PSScriptRoot
$App = Join-Path $env:LOCALAPPDATA "Programs\$Name"
$Data = Join-Path $env:LOCALAPPDATA $Name
$Exe = Join-Path $App "$Name.exe"
$StartMenu = Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs\$Name.lnk"
$Desktop = Join-Path ([Environment]::GetFolderPath("Desktop")) "$Name.lnk"
$RunKey = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Run"
$UninstallKey = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\$AppId"
$WindowsOwn = 'MuiCache|Compatibility Assistant|UserAssist|FeatureUsage|RecentDocs|AppSwitched|ShellNoRoam|Shell\\BagMRU|Explorer\\ComDlg32|Notifications\\Settings|PushNotifications|AppListBackup|Search\\JumplistData'
$Logs = Join-Path $env:TEMP ("windhover-roundtrip-" + (Get-Date -Format "yyyyMMdd-HHmmss"))
New-Item -ItemType Directory -Force $Logs | Out-Null
$failures = New-Object System.Collections.Generic.List[string]
$BrowserKeys = @("Software\Google\Chrome\NativeMessagingHosts\windhover.trade_bridge",
                 "Software\Microsoft\Edge\NativeMessagingHosts\windhover.trade_bridge")
$PyTools = Join-Path $Root ".build-tools\venv\Scripts\python.exe"

function Step($text) { Write-Host "== $text" }
function Check($ok, $text) {
    if ($ok) { Write-Host "   ok   $text" } else { Write-Host "   FAIL $text"; $script:failures.Add($text) }
}

function Get-FileHits {
    $found = @()
    $places = @(@($env:APPDATA, 6), @($env:LOCALAPPDATA, 2), @([Environment]::GetFolderPath("Desktop"), 1), @($env:TEMP, 1))
    foreach ($p in $places) {
        if (Test-Path -LiteralPath $p[0]) {
            $found += Get-ChildItem -LiteralPath $p[0] -Filter "*$Name*" -Recurse -Depth $p[1] -Force -ErrorAction SilentlyContinue |
                ForEach-Object { $_.FullName } |
                Where-Object { -not $_.StartsWith($Data, [StringComparison]::OrdinalIgnoreCase) -and $_ -notlike "$Logs*" -and $_ -notlike "*windhover-roundtrip-*" }
        }
    }
    return $found | Sort-Object -Unique
}

function Get-RegistryHits {
    $hits = New-Object System.Collections.Generic.List[string]
    $stack = New-Object System.Collections.Stack
    $stack.Push(@([Microsoft.Win32.Registry]::CurrentUser.OpenSubKey("Software"), "HKCU\Software"))
    while ($stack.Count -gt 0) {
        $item = $stack.Pop(); $key = $item[0]; $path = $item[1]
        if ($path -match $Name) { $hits.Add("key   $path") }
        try {
            foreach ($n in $key.GetValueNames()) {
                $v = $key.GetValue($n, $null, "DoNotExpandEnvironmentNames")
                $s = if ($v -is [array]) { "" } else { "$v" }
                if ($n -match $Name -or $s -match $Name) { $hits.Add("value $path\$n = $s") }
            }
            foreach ($sub in $key.GetSubKeyNames()) {
                try { $k = $key.OpenSubKey($sub); if ($k) { $stack.Push(@($k, "$path\$sub")) } } catch {}
            }
        } catch {}
        $key.Close()
    }
    return $hits | Sort-Object -Unique
}

function Get-KeyDefault($key) {
    $k = [Microsoft.Win32.Registry]::CurrentUser.OpenSubKey($key)
    if (-not $k) { return $null }
    try { return $k.GetValue("") } finally { $k.Close() }
}

function Restore-BrowserKeys($saved) {
    foreach ($key in $BrowserKeys) {
        $was = $saved[$key]
        $now = Get-KeyDefault $key
        if ($null -eq $was) {
            if ($null -ne $now) {
                if ("$now".IndexOf($Data, [StringComparison]::OrdinalIgnoreCase) -ge 0) {
                    [Microsoft.Win32.Registry]::CurrentUser.DeleteSubKeyTree($key, $false)
                    Write-Host "   removed the test's key HKCU\$key"
                }
            }
        } elseif ("$now" -ne "$was") {
            $k = [Microsoft.Win32.Registry]::CurrentUser.CreateSubKey($key)
            $k.SetValue("", $was, [Microsoft.Win32.RegistryValueKind]::String); $k.Close()
            Write-Host "   put back HKCU\$key = $was"
        }
    }
}

# Starts host.bat as Chrome does on Windows (cmd.exe /d /s /c ""<bat>" <origin>
# --parent-window=0", pipes, no window) and sends one native messaging frame (4-byte
# little-endian length, then UTF-8 JSON): {"v": 1, "type": "hello"}. In Python, because .NET
# Framework's StandardInput writer puts a byte order mark in front of the first bytes.
$HelloScript = @'
import json, os, struct, subprocess, sys
bat, origin = sys.argv[1], sys.argv[2]
cmd = os.path.join(os.environ["SystemRoot"], "System32", "cmd.exe")
body = json.dumps({"v": 1, "type": "hello"}).encode()
p = subprocess.Popen(f'{cmd} /d /s /c ""{bat}" {origin} --parent-window=0"',
                     stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                     creationflags=subprocess.CREATE_NO_WINDOW)
try:
    out, _ = p.communicate(struct.pack("<I", len(body)) + body, timeout=30)
    code = p.returncode
except subprocess.TimeoutExpired:
    p.kill(); out, code = b"", -1
answer = out[4:4 + struct.unpack("<I", out[:4])[0]].decode() if len(out) >= 4 else ""
print(json.dumps({"answer": answer, "code": code}))
'@

function Send-HostHello($bat, $origin) {
    $file = Join-Path $Logs "browser_hello.py"
    [IO.File]::WriteAllText($file, $HelloScript, (New-Object Text.UTF8Encoding $false))
    $r = (& $PyTools $file $bat $origin) | ConvertFrom-Json
    return @{ answer = $r.answer; ended = ($r.code -ne -1); code = $r.code }
}

function Get-OurProcesses {
    @(Get-Process -ErrorAction SilentlyContinue | Where-Object { $_.Path -and ($_.Path -ieq $Exe) })
}

if (-not $Installer) {
    $Installer = Get-ChildItem (Join-Path $Root ".build-tools\installer") -Filter "$Name-*-setup.exe" |
        Sort-Object LastWriteTime | Select-Object -Last 1 -ExpandProperty FullName
}
if (-not $Installer -or -not (Test-Path -LiteralPath $Installer)) { throw "No installer found; build it with tools\build_installer.bat" }
if (Test-Path -LiteralPath $App) { throw "$Name is already installed in ${App}: uninstall it first (this test must start from nothing)." }
if (Get-ItemProperty -Path $RunKey -Name $Name -ErrorAction SilentlyContinue) { throw "A Start with Windows value '$Name' exists already: untick it in the app first." }

Step "Before: snapshot of files and HKCU\Software (this takes a moment)"
$dataBefore = Test-Path -LiteralPath $Data
$filesBefore = Get-FileHits
$regBefore = Get-RegistryHits
Write-Host "   installer: $Installer"
Write-Host "   userdata existed before: $dataBefore"

Step "Silent install"
$p = Start-Process -FilePath $Installer -ArgumentList "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/TASKS=desktopicon", "/LOG=`"$Logs\install.log`"" -Wait -PassThru
Check ($p.ExitCode -eq 0) "setup exit code 0 (was $($p.ExitCode))"
Check (Test-Path -LiteralPath $Exe) "program: $Exe"
Check (Test-Path -LiteralPath (Join-Path $App "_internal\data\areas.json")) "bundled data: _internal\data"
Check (Test-Path -LiteralPath (Join-Path $App "unins000.exe")) "uninstaller: unins000.exe"
Check (Test-Path -LiteralPath $StartMenu) "Start menu shortcut"
Check (Test-Path -LiteralPath $Desktop) "desktop shortcut"
$u = Get-ItemProperty -Path $UninstallKey -ErrorAction SilentlyContinue
Check ($null -ne $u) "uninstall entry (Apps): $($u.DisplayName) $($u.DisplayVersion)"
Check (-not (Test-Path -LiteralPath (Join-Path $App "_internal\userdata"))) "no userdata inside the program folder"
Check (Test-Path -LiteralPath (Join-Path $App "_internal\extension\manifest.json")) "browser extension folder: _internal\extension"

$savedKeys = @{}
foreach ($key in $BrowserKeys) { $savedKeys[$key] = Get-KeyDefault $key }
foreach ($key in $BrowserKeys) {
    if ($null -ne $savedKeys[$key]) {
        $file = Join-Path $Logs (($key -split "\\")[1] + "-browser-key.reg")
        & reg.exe export "HKCU\$key" $file /y | Out-Null
        Write-Host "   saved HKCU\$key = $($savedKeys[$key]) (also in $file)"
    }
}
try {

Step "Start the app once"
$running = Start-Process -FilePath $Exe -PassThru
$deadline = (Get-Date).AddSeconds(30)
while ((Get-Date) -lt $deadline -and -not (Test-Path -LiteralPath (Join-Path $Data "settings.json"))) { Start-Sleep -Milliseconds 500 }
Start-Sleep -Seconds 4
Check (-not $running.HasExited) "the app runs (pid $($running.Id))"
Check (Test-Path -LiteralPath (Join-Path $Data "windhover.db")) "userdata in $Data"
Set-ItemProperty -Path $RunKey -Name $Name -Value "`"$Exe`""
Check ((Get-ItemProperty -Path $RunKey -Name $Name).$Name -eq "`"$Exe`"") "Start with Windows value set (as the app's Settings tick writes it)"

Step "Browser extension helper from the installed app (Settings > Browser extension > Install)"
$env:PYTHONPATH = Join-Path $Root "src"
$hostScript = Join-Path $Logs "browser_install.py"
[IO.File]::WriteAllText($hostScript, @'
import json, sys
from pathlib import Path
from windhover.browser import messages
from windhover.browser.install import HostInstall
inst = HostInstall(folder=Path(sys.argv[1]), exe=Path(sys.argv[2]), frozen=True)
state = inst.install()
print(json.dumps({"bat": str(inst.bat_path), "manifest": str(inst.manifest_path),
                  "origin": messages.ALLOWED_ORIGIN, "installed": state.installed,
                  "browsers": list(state.browsers)}))
'@, (New-Object Text.UTF8Encoding $false))
$hostJson = & $PyTools $hostScript (Join-Path $Data "browser_host") $Exe
Remove-Item Env:PYTHONPATH
$hostInfo = $hostJson | ConvertFrom-Json
Check $hostInfo.installed "Install: state installed for $($hostInfo.browsers -join ', ')"
$batText = Get-Content -LiteralPath $hostInfo.bat -Raw
Check ($batText -match [regex]::Escape("`"$Exe`" --browser-host %*")) "host.bat starts `"$Exe`" --browser-host"
foreach ($key in $BrowserKeys) {
    Check ((Get-KeyDefault $key) -eq $hostInfo.manifest) "HKCU\$key points at $($hostInfo.manifest)"
}
$manifest = Get-Content -LiteralPath $hostInfo.manifest -Raw | ConvertFrom-Json
Check ($manifest.path -eq $hostInfo.bat) "the manifest's path is host.bat"
$hello = Send-HostHello $hostInfo.bat $hostInfo.origin
Write-Host "   the host answered: $($hello.answer)"
$reply = if ($hello.answer) { $hello.answer | ConvertFrom-Json } else { $null }
Check ($reply -and $reply.type -eq "status" -and $reply.app -eq $true) "the installed exe as host answers a hello, and reaches the running app"
Check ($hello.ended -and $hello.code -eq 0) "the host ends at the end of its input (exit code $($hello.code))"
$refused = Send-HostHello $hostInfo.bat "chrome-extension://someone-else/"
Check ($refused.answer -eq "" -and $refused.ended -and $refused.code -eq 2) "another extension is refused (exit code $($refused.code))"

Step "Quit it cleanly ($Name.exe --quit)"
$quitClock = [Diagnostics.Stopwatch]::StartNew()
$q = Start-Process -FilePath $Exe -ArgumentList "--quit" -Wait -PassThru
Check ($q.ExitCode -eq 0) "--quit exit code 0 (was $($q.ExitCode))"
Write-Host ("   the quit took {0:N2} s (the --quit request until no process of the exe was left)" -f $quitClock.Elapsed.TotalSeconds)
Check ((Get-OurProcesses).Count -eq 0) "no process runs from the program folder (app, keyboard helper, PoB worker)"
$crash = Join-Path $Data "crash.log"
$unfinished = (Test-Path -LiteralPath $crash) -and ((Get-Content -LiteralPath $crash -Raw) -match "started; a crash")
Check (-not $unfinished) "a normal quit (crash.log has no unfinished start line)"

Step "Silent uninstall"
$p = Start-Process -FilePath (Join-Path $App "unins000.exe") -ArgumentList "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/LOG=`"$Logs\uninstall.log`"" -Wait -PassThru
$deadline = (Get-Date).AddSeconds(60)
while ((Get-Date) -lt $deadline -and (Test-Path -LiteralPath $App)) { Start-Sleep -Milliseconds 500 }
Start-Sleep -Seconds 2
Check ($p.ExitCode -eq 0) "uninstaller exit code 0 (was $($p.ExitCode))"
Check (-not (Test-Path -LiteralPath $App)) "program folder removed"
Check (-not (Test-Path -LiteralPath $StartMenu)) "Start menu shortcut removed"
Check (-not (Test-Path -LiteralPath $Desktop)) "desktop shortcut removed"
Check (-not (Test-Path -Path $UninstallKey)) "uninstall entry removed"
Check (-not (Get-ItemProperty -Path $RunKey -Name $Name -ErrorAction SilentlyContinue)) "Start with Windows value removed"
$py = Join-Path $Root ".build-tools\venv\Scripts\python.exe"
if (Test-Path -LiteralPath $py) {
    foreach ($e in ((& $py (Join-Path $Root "tools\installer_lists.py") --json) | ConvertFrom-Json)) {
        # As the uninstaller decides (packaging\windhover.iss RemoveValueIfOurs/RemoveKeyIfOurs):
        # an entry is ours when its data points into the program or userdata folder. One of a
        # source checkout (e.g. the browser helper's key pointing into its userdata\) stays.
        $path = "HKCU:\" + $e.key
        $d = $null
        if ($e.value) { $d = (Get-ItemProperty -Path $path -Name $e.value -ErrorAction SilentlyContinue).($e.value) }
        elseif (Test-Path -Path $path) { $d = (Get-Item -Path $path).GetValue("") }
        $ours = $d -and ("$d".IndexOf($App, [StringComparison]::OrdinalIgnoreCase) -ge 0 -or "$d".IndexOf($Data, [StringComparison]::OrdinalIgnoreCase) -ge 0)
        $kept = if ($d -and -not $ours) { " (kept, not ours: $d)" } else { "" }
        Check (-not $ours) "listed entry gone: HKCU\$($e.key) $($e.value)$kept"
    }
}
Check (Test-Path -LiteralPath (Join-Path $Data "windhover.db")) "userdata kept (silent uninstall)"
foreach ($key in $BrowserKeys) {
    Check ($null -eq (Get-KeyDefault $key)) "the uninstaller removed the browser helper's key HKCU\$key"
}
} finally {
    Restore-BrowserKeys $savedKeys
}
foreach ($key in $BrowserKeys) {
    Check ("$(Get-KeyDefault $key)" -eq "$($savedKeys[$key])") "HKCU\$key as before the test"
}

Step "After: what is left outside userdata"
$filesAfter = Get-FileHits
$regAfter = Get-RegistryHits
$newFiles = @($filesAfter | Where-Object { $filesBefore -notcontains $_ })
$newReg = @($regAfter | Where-Object { $regBefore -notcontains $_ })
$windows = @($newReg | Where-Object { $_ -match $WindowsOwn })
$leftovers = @($newFiles | ForEach-Object { "file  $_" }) + @($newReg | Where-Object { $_ -notmatch $WindowsOwn })
if ($windows.Count) {
    Write-Host "   Windows' own records of a program that ran (written by Windows, not by the installer or the app):"
    $windows | ForEach-Object { Write-Host "     $_" }
}
if (-not $dataBefore -and -not $KeepTestUserdata) {
    Remove-Item -LiteralPath $Data -Recurse -Force
    Write-Host "   the userdata folder this test created was removed: $Data"
}
Write-Host "   logs: $Logs"
if ($failures.Count) { Write-Host ""; Write-Host "$($failures.Count) check(s) failed:"; $failures | ForEach-Object { Write-Host "  - $_" } }
Write-Host ""
if ($leftovers.Count -eq 0) {
    Write-Host "nothing left"
} else {
    Write-Host "left behind ($($leftovers.Count)):"
    $leftovers | ForEach-Object { Write-Host "  $_" }
}
if ($failures.Count -or $leftovers.Count) { exit 1 } else { exit 0 }
