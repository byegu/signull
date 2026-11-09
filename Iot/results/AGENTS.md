# results/ 지침

적용 범위: `results/<EXP>/`. 모든 파일은 `make metrics`, `make plot` 이 만든다. 손으로 수정하지 않는다.

- 실행 폴더: `runs/<UTC시각>[__<SUBSET>]/` (덮어쓰지 않음, git 제외). 최신 복사본: `latest/`, `latest__<SUBSET>/`.
- 각 실행 폴더의 `run_manifest.json` 이 실험 ID·실행 명령·시각·설정/입력 SHA-256 으로 원본과 연결한다. 결과를 인용할 때는 `run_id` 를 함께 적는다.
- 그래프는 `plots/<METRIC>__by_<BY>.svg` 와 같은 값의 `.csv` 를 함께 둔다.
- `metrics.json` 의 `data_status` 가 `synthetic_example` 이면 성능 근거로 인용하지 않는다.
- 결과를 지울 때는 `make clean-outputs EXP=…` 를 쓰고, 보고서가 참조하는 실행이면 지우지 않는다.
