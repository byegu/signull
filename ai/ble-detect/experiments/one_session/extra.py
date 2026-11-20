"""1세션 보정 실험의 추가 특징 - 운영 특징기와 같은 코드(bledetect.period)를 다시 내보낸다.

R14(2026-11-20)부터 합친 광고 사건 간격 정의가 '바로 앞 관측과의 간격'으로 바뀌었다(실시간 버퍼와 비트 일치를 위해).
"""
from bledetect.period import gap_events, merged_gap_events, period_features, rssi_rank  # noqa: F401
