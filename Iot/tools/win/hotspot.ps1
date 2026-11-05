# Windows 모바일 핫스팟 켜기/상태 (make hotspot [OFF=1]) — PowerShell 5, WinRT. 2026-11-05 EXP-017 에서 쓰던 스크립트를 옮김.
# 핫스팟 이름·비밀번호·대역(2.4 GHz)은 Windows 설정에서 한 번 정해 둔다. 이 스크립트는 켜고 끄고 상태만 본다(비밀번호를 읽지 않음).
param([switch]$Off)
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$asTask = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object { $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]
$p = [Windows.Networking.Connectivity.NetworkInformation,Windows.Networking.Connectivity,ContentType=WindowsRuntime]::GetInternetConnectionProfile()
if (-not $p) { "error=인터넷 연결이 없어 핫스팟을 켤 수 없습니다(노트북을 Wi-Fi·유선에 먼저 연결)"; exit 1 }
$m = [Windows.Networking.NetworkOperators.NetworkOperatorTetheringManager,Windows.Networking.NetworkOperators,ContentType=WindowsRuntime]::CreateFromConnectionProfile($p)
$T = [Windows.Networking.NetworkOperators.NetworkOperatorTetheringOperationResult]
if ($Off) {
  if ($m.TetheringOperationalState -eq 'On') {
    $t = $asTask.MakeGenericMethod($T).Invoke($null, @($m.StopTetheringAsync())); $t.Wait(20000) | Out-Null
    "stop_result=" + $t.Result.Status
  }
} elseif ($m.TetheringOperationalState -ne 'On') {
  $t = $asTask.MakeGenericMethod($T).Invoke($null, @($m.StartTetheringAsync())); $t.Wait(20000) | Out-Null
  "start_result=" + $t.Result.Status
}
Start-Sleep -Seconds 2
$c = $m.GetCurrentAccessPointConfiguration()
"hotspot=" + $m.TetheringOperationalState + " band=" + $c.Band + " clients=" + $m.ClientCount + "/" + $m.MaxClientCount
