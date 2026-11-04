#Requires -Version 5.1
<#
    GPU 장비에서 layout-api 를 로그인할 때 자동으로 띄우는 작업을 등록합니다.
    장비마다 한 번만 실행하면 됩니다.

        powershell -NoProfile -ExecutionPolicy Bypass -File infra\layout-api-task.ps1

    테일넷 주소는 저장소 루트 .env 의 LAYOUT_HOST 에서 읽습니다. 개인 장비 주소라
    커밋하지 않습니다. 주소는 그 장비에서 `tailscale ip -4` 로 봅니다.
    인자로 직접 넘겨도 됩니다.

        powershell -NoProfile -ExecutionPolicy Bypass -File infra\layout-api-task.ps1 100.x.y.z
#>
param([string]$Address)

$ErrorActionPreference = 'Stop'

$root = Split-Path -Parent $PSScriptRoot

if (-not $Address) { $Address = $env:LAYOUT_HOST }
if (-not $Address) {
    $envFile = Join-Path $root '.env'
    if (Test-Path $envFile) {
        $hit = Select-String -Path $envFile -Pattern '^\s*LAYOUT_HOST\s*=\s*(.+?)\s*$' | Select-Object -First 1
        if ($hit) { $Address = $hit.Matches[0].Groups[1].Value.Trim('"').Trim("'") }
    }
}
if (-not $Address) {
    throw "테일넷 주소를 모릅니다. .env 에 LAYOUT_HOST=100.x.y.z 를 넣거나 인자로 넘기세요. (이 장비에서 ``tailscale ip -4``)"
}
$app  = Join-Path $root 'ai\layout-api'
$py   = Join-Path $app '.venv\Scripts\python.exe'
$log  = Join-Path $app 'out\layout-api.log'

if (-not (Test-Path $py)) {
    throw "$py 가 없습니다. ai/layout-api 의 .venv 를 먼저 만드세요."
}
New-Item -ItemType Directory -Force (Split-Path $log) | Out-Null

# cmd 로 감싸 로그를 파일로 보냅니다. pythonw.exe 로 띄우면 stderr 가 없어서 실패해도
# 아무 흔적이 안 남습니다. 콘솔 창이 하나 뜨는데, 그 창이 서버입니다. 닫으면 멈춥니다.
$arg = '/c ""{0}" -m uvicorn server:app --host {1} --port 8100 >> "{2}" 2>&1"' -f $py, $Address, $log

$action = New-ScheduledTaskAction -Execute "$env:SystemRoot\System32\cmd.exe" `
    -Argument $arg -WorkingDirectory $app

$trigger = New-ScheduledTaskTrigger -AtLogOn -User "$env:USERDOMAIN\$env:USERNAME"

# 로그인 직후에는 Tailscale 이 아직 주소를 안 붙였을 수 있습니다. 그 상태에서
# 100.x 주소로 바인딩하면 uvicorn 이 WinError 10014 로 죽습니다. 1분 기다립니다.
$trigger.Delay = 'PT1M'

# 노트북이라 배터리로 돌 때도 멈추면 안 되고, 분석이 길어서 실행 시간 제한도 없앱니다.
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1)

Register-ScheduledTask -TaskName 'Signull layout-api' -Action $action -Trigger $trigger `
    -Settings $settings -Force | Out-Null

Start-ScheduledTask -TaskName 'Signull layout-api'

for ($i = 0; $i -lt 30; $i++) {
    if (Get-NetTCPConnection -LocalPort 8100 -State Listen -ErrorAction SilentlyContinue) { break }
    Start-Sleep -Seconds 2
}

$info = Get-ScheduledTaskInfo 'Signull layout-api'
"마지막 실행 : $($info.LastRunTime)"
"결과 코드   : $($info.LastTaskResult)"

if (Get-NetTCPConnection -LocalPort 8100 -State Listen -ErrorAction SilentlyContinue) {
    "8100 포트  : 떴습니다 ($Address)"
} else {
    "8100 포트  : 안 떴습니다. 로그를 보세요 -> $log"
}
