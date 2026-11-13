# Signull 센서 연결 설치 (Windows, S15P31B104-197)
# UTF-8 BOM 으로 저장한다 — Windows PowerShell 5.1 은 BOM 없는 파일을 CP949 로 읽어 한글 아이콘 이름이 깨진다
# 프로그램을 %LOCALAPPDATA%\Signull\sensor-agent 로 복사하고 바탕화면에 "Signull 센서 연결" 아이콘을 만든다.
# 다시 실행하면 최신 파일로 덮어쓴다(저장된 서버 주소·키는 %APPDATA%\Signull 에 있어 그대로 유지).
$ErrorActionPreference = 'Stop'

$dest = Join-Path $env:LOCALAPPDATA 'Signull\sensor-agent'
New-Item -ItemType Directory -Force -Path $dest | Out-Null
foreach ($f in 'agent.py', 'forward.py', 'signull_sensor.pyw', 'signull.ico',
          'mqtt_lite.py', 'net_decode.py', 'gateway_publish.py') {   # MQTT 관측 전송(S15P31B104-110)
    Copy-Item -Force (Join-Path $PSScriptRoot $f) $dest
}
# 웹에서 받은 zip 을 풀면 '인터넷에서 받은 파일' 표시가 붙는다. 설치한 사본에서는 지운다
Get-ChildItem $dest -File | Unblock-File

# 창 없는 pythonw.exe 찾기 (py 런처 → python 순서)
$python = $null
# 후보마다 실행 파일과 앞 인자를 따로 둔다. 원소 1개 배열에 1..0 범위를 쓰면 $null 인자가 끼어 python 폴백이 깨진다
$candidates = @(
    @{ Exe = 'py';     Pre = @('-3') },
    @{ Exe = 'python'; Pre = @() }
)
foreach ($c in $candidates) {
    try {
        $pre = $c.Pre
        $exe = & $c.Exe @pre -c 'import sys, tkinter; print(sys.executable)' 2>$null
        if ($LASTEXITCODE -eq 0 -and $exe) { $python = ($exe | Select-Object -Last 1).Trim(); break }
    } catch { }
}
if (-not $python) { throw 'Python 3 (tkinter 포함)을 찾지 못했어요. python.org 의 Windows 설치본을 설치해 주세요.' }
$pythonw = Join-Path (Split-Path $python) 'pythonw.exe'
if (-not (Test-Path $pythonw)) { $pythonw = $python }

$desktop = [Environment]::GetFolderPath('Desktop')
$link = Join-Path $desktop 'Signull 센서 연결.lnk'
$shell = New-Object -ComObject WScript.Shell
$sc = $shell.CreateShortcut($link)
$sc.TargetPath = $pythonw
$sc.Arguments = '"' + (Join-Path $dest 'signull_sensor.pyw') + '"'
$sc.WorkingDirectory = $dest
# Windows 는 바로가기 아이콘을 경로로 기억(아이콘 캐시)해 같은 이름이면 아이콘을 바꿔도 예전 그림이 남는다.
# 내용 해시를 붙인 이름으로 복사해 아이콘이 바뀌면 경로도 바뀌게 한다(창 아이콘은 signull.ico 그대로 씀).
$hash = (Get-FileHash (Join-Path $dest 'signull.ico') -Algorithm SHA256).Hash.Substring(0, 8).ToLower()
$icon = Join-Path $dest "signull-$hash.ico"
Get-ChildItem $dest -Filter 'signull-*.ico' | Where-Object FullName -ne $icon | Remove-Item -Force
Copy-Item -Force (Join-Path $dest 'signull.ico') $icon
$sc.IconLocation = $icon + ',0'
$sc.Description = 'Signull 센서 연결 (센서 상태를 서버로 보냄)'
$sc.Save()
# 바탕화면 아이콘 다시 그리기 (실패해도 설치는 끝남)
try { & ie4uinit.exe -show } catch { }

Write-Host "설치 완료: $dest"
Write-Host "바탕화면 아이콘: $link"
