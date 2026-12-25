<#
Runs Wealth OS on Windows Server 2022/2025 (or Windows 10/11): one dedicated WSL2 Ubuntu named
"wealth-os", Docker Engine inside it, and a task that starts it at boot without anyone signing in.
Docker Desktop is not used; it does not support Windows Server. Safe to run again.

  powershell -ExecutionPolicy Bypass -File setup.ps1

Run it from the folder made by scripts/export.sh to move the data as well. In a folder without
database.dump it only prepares the machine. See docs/windows-server.md.
#>
[CmdletBinding()]
param([string]$Distro = 'wealth-os', [string]$Image = 'Ubuntu-24.04', [string]$Location = '', [string]$Memory = '6GB')
$ErrorActionPreference = 'Stop'
$env:WSL_UTF8 = '1'   # wsl.exe writes UTF-16 otherwise
[Console]::OutputEncoding = [Text.Encoding]::UTF8
$Task = 'Wealth OS'
$Url = 'http://127.0.0.1:8088/api/v1/auth/status'

function Stop-Setup([string]$Message) { Write-Host $Message -ForegroundColor Red; exit 1 }
function Invoke-Checked([string]$What) { if ($LASTEXITCODE -ne 0) { Stop-Setup "$What 失敗（代碼 $LASTEXITCODE）" } }
function Test-Site { try { return (Invoke-WebRequest -UseBasicParsing -TimeoutSec 5 $Url).Content -match 'setup_required' } catch { return $false } }

# --- Windows ---------------------------------------------------------------------------------
$me = [Security.Principal.WindowsIdentity]::GetCurrent()
if (-not ([Security.Principal.WindowsPrincipal]$me).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) { Stop-Setup '請用「以系統管理員身分執行」的 PowerShell' }
$os = Get-CimInstance Win32_OperatingSystem
Write-Host "$($os.Caption)（組建 $($os.BuildNumber)），記憶體 $([math]::Round($os.TotalVisibleMemorySize / 1MB)) GB"
$minimum = if ($os.ProductType -eq 1) { 19041 } else { 20348 }
if ([int]$os.BuildNumber -lt $minimum) { Stop-Setup '這個版本沒有 WSL2（需要 Windows Server 2022 以上）。請改用 Hyper-V 的 Ubuntu 虛擬機，步驟見 docs/windows-server.md' }

# The copy in Program Files also works at boot, before anyone signs in; the one in System32 may not.
$wsl = Join-Path $env:ProgramFiles 'WSL\wsl.exe'
if (-not (Test-Path $wsl)) {
    Write-Host '安裝 WSL…'
    # "wsl --install" only prints a hint and ends when there is no desktop, as over SSH. Microsoft's package installs either way.
    [Net.ServicePointManager]::SecurityProtocol = 'Tls12'
    $kind = if ($env:PROCESSOR_ARCHITECTURE -eq 'ARM64') { 'arm64' } else { 'x64' }
    $asset = (Invoke-RestMethod -UseBasicParsing 'https://api.github.com/repos/microsoft/WSL/releases/latest').assets | Where-Object { $_.name -like "*.$kind.msi" } | Select-Object -First 1
    if (-not $asset) { Stop-Setup '找不到 WSL 的安裝檔' }
    $package = Join-Path $env:TEMP $asset.name
    $ProgressPreference = 'SilentlyContinue'   # the progress bar makes the download many times slower
    Invoke-WebRequest -UseBasicParsing $asset.browser_download_url -OutFile $package
    $signature = Get-AuthenticodeSignature $package
    if ($signature.Status -ne 'Valid' -or $signature.SignerCertificate.Subject -notmatch 'O=Microsoft Corporation') { Stop-Setup 'WSL 安裝檔的簽章不是微軟的，沒有安裝' }
    Enable-WindowsOptionalFeature -Online -FeatureName VirtualMachinePlatform -NoRestart -WarningAction SilentlyContinue | Out-Null
    $done = Start-Process msiexec.exe -ArgumentList '/i', "`"$package`"", '/qn', '/norestart' -Wait -PassThru
    Remove-Item $package
    if ($done.ExitCode -notin 0, 3010 -or -not (Test-Path $wsl)) { Stop-Setup "安裝 WSL 失敗（代碼 $($done.ExitCode)）" }
    Write-Host '請重新開機，再執行一次這個程式。' -ForegroundColor Yellow
    exit 3010
}
& $wsl --version; Invoke-Checked '讀取 WSL 版本'

# Without these, WSL stops an instance 15 seconds after the last window closes, services or not.
$file = Join-Path $env:USERPROFILE '.wslconfig'
$lines = [Collections.Generic.List[string]]@(if (Test-Path $file) { [IO.File]::ReadAllLines($file) })
$changed = $false
foreach ($want in @(@('general', 'instanceIdleTimeout'), @('wsl2', 'vmIdleTimeout'))) {
    $section = $lines.FindIndex({ param($x) $x.Trim() -eq "[$($want[0])]" })
    if ($section -lt 0) { $lines.Add("[$($want[0])]"); $section = $lines.Count - 1 }
    $at = $lines.FindIndex({ param($x) $x -match "^\s*$($want[1])\s*=" })
    if ($at -lt 0) { $lines.Insert($section + 1, "$($want[1])=-1"); $changed = $true }
    elseif ($lines[$at] -notmatch '=\s*-1\s*$') { $lines[$at] = "$($want[1])=-1"; $changed = $true }
}
# WSL may take half of the memory otherwise, also from a model server on the same computer. A limit already there stays.
if (-not ($lines -match '^\s*memory\s*=')) { $lines.Insert($lines.FindIndex({ param($x) $x.Trim() -eq '[wsl2]' }) + 1, "memory=$Memory"); $changed = $true }
if ($changed) {
    if (Test-Path $file) { Copy-Item $file "$file.before-wealth-os" -Force }
    [IO.File]::WriteAllLines($file, $lines)
}

# --- Ubuntu ----------------------------------------------------------------------------------
if (@(& $wsl --list --quiet) -notcontains $Distro) {
    Write-Host "安裝 $Image（名稱 $Distro）…"
    $options = @('--install', $Image, '--name', $Distro, '--no-launch', '--web-download')
    if ($Location) { $options += @('--location', $Location) }
    & $wsl @options; Invoke-Checked '安裝 Ubuntu'
}
$conf = '[boot]\nsystemd=true\n[user]\ndefault=root\n[interop]\nappendWindowsPath=false\n'
& $wsl -d $Distro -u root --exec /bin/sh -c "printf '$conf' > /etc/wsl.conf"; Invoke-Checked '設定 Ubuntu'
$installed = @(& $wsl --list --quiet)
$others = @(& $wsl --list --running --quiet | Where-Object { $_ -ne $Distro -and $installed -contains $_ })
if ($changed -and $others.Count) {
    Write-Host '其他 WSL 系統正在執行，沒有替你關閉。請找時間執行 wsl --shutdown，閒置設定才會生效。' -ForegroundColor Yellow
    & $wsl --terminate $Distro
}
elseif ($changed) { & $wsl --shutdown }
else { & $wsl --terminate $Distro }

# --- Start at boot, without a login ----------------------------------------------------------
# WSL belongs to a user and refuses the SYSTEM account, so the task runs as the current user (S4U:
# no password is stored). The endless sleep also keeps the instance alive.
# Priority 4 is normal; tasks get 7 otherwise, which puts their processor and disk work behind everything else.
$action = New-ScheduledTaskAction -Execute $wsl -Argument "-d $Distro -u root --exec /bin/sleep infinity"
$trigger = New-ScheduledTaskTrigger -AtStartup
$principal = New-ScheduledTaskPrincipal -UserId $me.Name -LogonType S4U -RunLevel Highest
$settings = New-ScheduledTaskSettingsSet -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1) -Priority 4 -MultipleInstances IgnoreNew -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable
Stop-ScheduledTask -TaskName $Task -ErrorAction SilentlyContinue
Register-ScheduledTask -TaskName $Task -Action $action -Trigger $trigger -Principal $principal -Settings $settings -Force | Out-Null
Start-ScheduledTask -TaskName $Task
Start-Sleep -Seconds 10
if ((Get-ScheduledTask -TaskName $Task).State -ne 'Running') { Stop-Setup "開機工作無法在背景啟動 WSL（結果 $((Get-ScheduledTaskInfo -TaskName $Task).LastTaskResult)）。請先執行 wsl --update，仍失敗請見 docs/windows-server.md" }
& $wsl -d $Distro -u root --exec /bin/sh -c 'systemctl is-system-running --wait >/dev/null; test -d /run/systemd/system'; Invoke-Checked '啟動 systemd'

# --- Docker and Wealth OS --------------------------------------------------------------------
$here = (& $wsl -d $Distro -u root --exec wslpath -a ($PSScriptRoot -replace '\\', '/')).Trim(); Invoke-Checked '讀取資料夾'
$bundle = Test-Path (Join-Path $PSScriptRoot 'database.dump')
$arguments = @('-d', $Distro, '-u', 'root', '--exec', '/bin/sh', "$here/setup.sh")
if ($bundle) { $arguments += $here }
& $wsl @arguments; Invoke-Checked '安裝 Docker 與 Wealth OS'
if (-not $bundle) { Write-Host '主機已準備好。接著在原本的電腦執行 scripts/export.sh，把資料夾複製過來再執行一次。' -ForegroundColor Green; exit 0 }

Write-Host '下載映像、匯入資料並啟動，第一次需要幾分鐘…'
$deadline = (Get-Date).AddMinutes(20)
while (-not (Test-Site)) {
    if ((Get-Date) -gt $deadline) { & $wsl -d $Distro -u root --exec tail -n 20 /root/.wealth-os/deploy.log; Stop-Setup '20 分鐘內沒有啟動完成，以上是部署紀錄' }
    Start-Sleep -Seconds 10
}
& $wsl -d $Distro -u root --exec tail -n 8 /root/.wealth-os/deploy.log
Write-Host '已啟動：http://127.0.0.1:8088' -ForegroundColor Green
Write-Host "確認資料無誤後，請刪除 $PSScriptRoot（內含全部帳務資料與金鑰）。" -ForegroundColor Yellow
