# ทดสอบตัวติดตั้งจริงบน GitHub Actions: ติดตั้ง → เปิดโปรแกรม + ตัวตรวจจับ → ติดตั้งทับขณะเปิดอยู่ → ถอน
$ErrorActionPreference = 'Stop'
$setup = (Get-ChildItem dist\*-setup.exe)[0].FullName
$app = "$env:LOCALAPPDATA\Programs\CCTV Desktop"
$py = "$app\python\pythonw.exe"
$data = "$env:LOCALAPPDATA\cctv-desktop"

function Ours { @(Get-CimInstance Win32_Process -Filter "Name='pythonw.exe'" | Where-Object { $_.CommandLine -like "*CCTV Desktop*" }) }
function WaitFor($what, $cond, $sec = 40) {
    for ($i = 0; $i -lt $sec * 2; $i++) { if (& $cond) { Write-Host "ok: $what"; return }; Start-Sleep -Milliseconds 500 }
    Ours | Format-List ProcessId, CommandLine | Out-String | Write-Host
    Get-ChildItem "$data\*.log" -ErrorAction SilentlyContinue | ForEach-Object { Write-Host "== $_"; Get-Content $_ -Tail 40 }
    throw "failed: $what"
}
function Install { $p = Start-Process $setup '/VERYSILENT /SUPPRESSMSGBOXES /NORESTART' -Wait -PassThru; if ($p.ExitCode) { throw "setup exit $($p.ExitCode)" } }

Install
if (-not (Test-Path "$env:APPDATA\Microsoft\Windows\Start Menu\Programs\CCTV Desktop.lnk")) { throw 'no Start menu shortcut' }
New-Item -ItemType Directory -Force "$env:APPDATA\cctv-desktop" | Out-Null
'{"cameras":[{"name":"x","rtsp":"rtsp://127.0.0.1:9/x"}],"detection":{"enabled":false}}' | Set-Content -Encoding ascii "$env:APPDATA\cctv-desktop\config.json"
"[detect]`nmode=app" | Set-Content -Encoding ascii "$env:APPDATA\cctv-desktop\gui.ini"

Start-Process $py "`"$app\bin\cctv-desktop.pyw`""
WaitFor 'window and engine are running' { (Ours).Count -eq 2 }
WaitFor 'engine log' { (Test-Path "$data\engine.log") -and ((Get-Content "$data\engine.log" -Raw) -match 'engine started') }

# กดแจ้งเตือน = เปิดลิงก์นี้ → ต้องส่งให้ตัวที่เปิดอยู่ ไม่เปิดเพิ่ม
Start-Process 'cctv-desktop:cam/1'
Start-Sleep 5
if ((Ours).Count -ne 2) { throw "link started another copy: $((Ours).Count)" }
Write-Host 'ok: alert link reuses the open window'

Install
WaitFor 'upgrade closed the running app' { (Ours).Count -eq 0 } 10
Start-Process $py "`"$app\bin\cctv-desktop.pyw`""
WaitFor 'starts again after upgrade' { (Ours).Count -eq 2 }

$p = Start-Process "$app\unins000.exe" '/VERYSILENT /SUPPRESSMSGBOXES /NORESTART' -Wait -PassThru
WaitFor 'uninstalled' { -not (Test-Path "$app\python") -and (Ours).Count -eq 0 }
if (Test-Path 'HKCU:\Software\Classes\cctv-desktop') { throw 'link registration left behind' }
if (-not (Test-Path "$env:APPDATA\cctv-desktop\config.json")) { throw 'settings were deleted' }
Write-Host 'ok: settings kept'
Get-Content "$data\gui.log" -ErrorAction SilentlyContinue | Select-Object -Last 30
