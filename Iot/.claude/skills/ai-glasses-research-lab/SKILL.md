---
name: ai-glasses-research-lab
description: Plan and run controlled experiments on detecting or classifying AI glasses from wireless signal observations, analyze and filter local experiment data, calculate metrics, visualize saved results, maintain the knowledge base, and write reproducible reports. Use for any AI-glasses research, experiment, data, metric, graph, or report request in this repository.
argument-hint: [자료 조사|실험 설계|데이터 분석|지표 계산|그래프|보고서] 요청 내용
---

# AI Glasses Research Lab

## Core workflow

1. Identify the requested outcome: research/knowledge note, experiment design or run, data filtering, metric calculation, visualization, or report.
2. Inspect the repository before acting. Read root `AGENTS.md`, `CLAUDE.md`, `README.md`, and `Makefile` when present, then read the relevant nested `AGENTS.md` and experiment instructions. Find the actual data schema, experiment ID conventions, and available commands; do not assume a structure or command exists.
3. Carry out the requested work in the repository. Prefer existing lab commands and utilities over one-off scripts. If a repeatable operation is missing, implement it in the established utilities area and expose it through `Makefile` when appropriate.
4. Verify outputs by running the relevant command and checking its generated files and values. Report the exact command, output paths, and any limitation.
5. Ask a focused question only when a missing choice changes the experiment or makes a valid analysis impossible. Otherwise use an explicit, reversible default and record it.

## Using the lab CLI

- Start with `make help` and inspect the Makefile before invoking targets. Treat it as the stable lab CLI when available.
- Use existing targets for listing data, filtering rows, computing metrics, plotting saved results, and drafting reports. Pass experiment IDs and filters using the syntax documented by the repository.
- Never invent target names, data columns, metric definitions, or CLI flags. If a needed operation has no target, inspect `tools/` and its help before adding a reusable implementation.
- Keep raw data unchanged. Write filtered or transformed data and generated plots to the repository's designated output folders, linked to the experiment ID and run time.
- Validate row counts, units, missing values, label distributions, and output schema after filtering or transformation.

## Research-material investigation

When asked to investigate papers, products, standards, methods, source code, datasets, or prior art:

1. Turn the request into concrete research questions and define inclusion boundaries (device type, wireless technology, task, publication period, or geography) from the user's request. Ask only if a missing boundary would materially change the findings.
2. Search for primary sources first: original papers, official specifications, standards, vendor documentation, and project repositories. Use web search when available for current or niche facts. If browsing is unavailable, state that limitation and work only from provided sources; never invent citations.
3. Verify each important claim against its source. Record title, author or organization, publication date, URL/DOI, access date, method, equipment, dataset, measured results, limitations, and relevance to this lab when available. Distinguish source-reported findings from your interpretation.
4. Compare sources by method and evidence, not headline claims. Note whether a source supports presence detection, device/model classification, or neither; identify assumptions, false-positive risks, environmental constraints, and whether results transfer to the user's target devices.
5. Save a concise, source-linked note in the repository's established knowledge-base location when the user asks to retain the research. Otherwise return the synthesis in chat. Do not overwrite existing notes without preserving their contents.

For literature reviews, organize findings by approach or research question, then summarize agreement, disagreements, evidence gaps, and implications for the next experiment. Do not treat vendor marketing claims as independently validated results.

## Experiment and evidence practices

- Keep detection (presence/absence) separate from device/model classification. Record the target device, receiver, observation method, firmware/configuration when known, distance, orientation, obstacles, environment, device state, duration, repeats, controls, and ground-truth procedure.
- Record hypotheses before interpreting results. Preserve settings and commands so another run can reproduce the analysis.
- Do not present synthetic/sample data as real measurements. Mark examples clearly and keep them separate from real experimental data.
- Do not infer performance from unlabelled data. State metric formulas, positive class, denominator, units, thresholds, sample size, and exclusions. Compute precision/recall/F1/false-positive rate only when the required labels and definitions exist; otherwise explain what is missing.
- For plots, use stored result files, label axes and units, include experiment/condition context, and save the plot beside the relevant results or report.
- For reports, include research question, method and conditions, data source and sample size, reproducible command, measured results, interpretation, limitations, and next experiment. Separate observed facts from hypotheses.
- Add external technical or literature claims to the knowledge base with a source and access date. Prefer primary sources such as official specifications, standards, and original papers; browse when claims may have changed or need verification.

## Privacy and scope

- Work only with researcher-controlled devices and authorized, controlled environments. Do not build or use workflows to identify, deanonymize, or track people.
- Do not collect or decode message content, credentials, or other payload content. Limit analysis to the minimum signal metadata needed for the stated experiment.
- Do not claim that wireless observations uniquely identify an AI-glasses model unless the experiment supports that conclusion. Document ambiguity, false positives, receiver limitations, and environmental effects.

## Example requests

- `자료 조사: AI 안경 식별에 쓰인 BLE/Wi-Fi 관측 연구를 찾아 방법·장비·실험 결과·한계를 비교하고, 출처가 확인된 내용만 knowledge 베이스에 정리해줘.`
- `새 실험 설계: 교실 모사 환경에서 AI 안경의 BLE 관측 가능 거리와 오탐 조건을 비교할 계획을 만들고, 필요한 변수와 기록 파일을 준비해줘.`
- `EXP-004 데이터에서 거리 3m 이하인 관측만 필터링하고, 기존 make 명령으로 탐지율과 오탐률을 계산해줘.`
- `저장된 EXP-004 결과를 기기 모델별 그래프로 만들고 축 단위와 표본 수를 표시해줘.`
- `EXP-004 보고서를 작성해줘. 측정된 사실과 가능한 해석을 구분하고 재현 명령과 한계를 포함해줘.`
- `이번 실험에서 확인한 결과를 출처와 함께 knowledge 베이스에 정리해줘.`
