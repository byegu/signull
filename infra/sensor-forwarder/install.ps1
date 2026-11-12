# Signull 센서 연결 설치 (Windows, S15P31B104-197)
# 프로그램을 %LOCALAPPDATA%\Signull\sensor-agent 로 복사하고 바탕화면에 "Signull 센서 연결" 아이콘을 만든다.
# 다시 실행하면 최신 파일로 덮어쓴다(저장된 서버 주소·키는 %APPDATA%\Signull 에 있어 그대로 유지).
$ErrorActionPreference = 'Stop'

$dest = Join-Path $env:LOCALAPPDATA 'Signull\sensor-agent'
New-Item -ItemType Directory -Force -Path $dest | Out-Null
foreach ($f in 'agent.py', 'forward.py', 'signull_sensor.pyw') {
    Copy-Item -Force (Join-Path $PSScriptRoot $f) $dest
}

# 창 없는 pythonw.exe 찾기 (py 런처 → python 순서)
$python = $null
foreach ($cmd in @(@('py', '-3'), @('python'))) {
    try {
        $exe = & $cmd[0] $cmd[1..($cmd.Length - 1)] -c 'import sys, tkinter; print(sys.executable)' 2>$null
        if ($LASTEXITCODE -eq 0 -and $exe) { $python = $exe.Trim(); break }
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
$sc.Description = 'Signull 센서 연결 (센서 상태를 서버로 보냄)'
$sc.Save()

Write-Host "설치 완료: $dest"
Write-Host "바탕화면 아이콘: $link"
