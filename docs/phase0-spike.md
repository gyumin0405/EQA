# Phase 0 스파이크 결과 — Hermes 통합 검증

날짜: 2026-11-01
코드: `spike/` (`mcp_server.py`, `jev.py`, `worker.py`, `run_inproc.py`, 게이트웨이 비교용 `run.py`)
산출 스킬: `skills/venue-artbava/`, `skills/venue-sema/` (Hermes가 작성)
모델: Hermes 기본 = Deploy `deepseek-ai/deepseek-v4.1-flash-1017`, 판정 = OpenRouter `typesafe/jev-1.14`

## 결론

**설계의 핵심 가설이 실제 사이트 두 곳에서 성립했다.** Hermes가 처음 보는 사이트를 읽고 전시를 저장한 뒤 수집 스크립트를 썼고, 그 스크립트는 **Hermes 없이** 에이전트가 저장한 전시를 모두 다시 찾았으며 Jev가 고른 포스터와 **같은 그림 주소**를 냈다. 통합 방식은 in-process(실행별 subprocess)로 확정해도 된다.

## 측정

| | artbava (포털, 게이트웨이 방식) | SeMA (공간, in-process 방식) |
|---|---|---|
| 학습 시간 | 42분 후 게이트웨이가 실행을 취소(`session_turn_lease_lost`) | 19분 (80회 상한 도달 후 요약으로 종료) |
| 도구 호출 | 104회 (terminal 51, patch 18, browser_exec 7) | 94회 (terminal 52, patch 8) |
| 사이트 구조 발견 | 숨은 REST API `api.artbava.com/api/exhibits/` (Next.js RSC 페이로드에서 찾음) | 서버 렌더링 목록, `div.viewLink[data-idx]`, 상세 `.c-image-hero img`, og:image 없음 |
| 저장 | 8건 (상한 8) | 8건 (상한 8) |
| Jev 포스터 채택 | 7/8 | 8/8 |
| **스크립트 재실행 (Hermes 없음)** | **137건, 81.6초**, 저장 8건 모두 포함 | **22건, 19.1초**, 저장 8건 모두 포함 |
| 스크립트 포스터 = Jev 채택 | 3/3 (제목 대조 가능한 것) | 8/8 |
| 스크립트 필드 채움 | 포스터·설명·기간 137/137 | 22/22 |

- Jev: 유료 호출 17회, 합계 $0.0093, 평균 1.57초, 채택 15.
- DeepSeek(Deploy) 비용은 응답에 없어 미측정(대시보드 확인 필요).
- in-process worker 시작(MCP 서버 연결 포함) 약 5~6초. 간단한 MCP 왕복 작업 27초.
- 기존 Hermes 설치 크기: 소스 3.2GB + 런타임 402MB.

## 확인된 사실 (설계의 미확인 항목)

- `AIAgent`를 Hermes 인터프리터 + `python -m pm.environments`가 만드는 환경에서 별도 프로세스로 띄우면 in-process로 정상 동작한다. `browser_exec`, `terminal`, `skill_manage`, MCP 모두 동작.
- `tool_progress_callback(event_type, tool_name, preview, args, **kw)`로 `tool.started`/`tool.completed`를 받을 수 있다 → 진행 표시 가능.
- 역할 경계는 `enabled_toolsets`로 지정된다. MCP 툴셋 이름은 `mcp-eqa`, 도구 이름은 `mcp__eqa__<tool>`.
- `skills.create_dir`로 Hermes가 만든 스킬이 프로젝트 `skills/`에 저장된다.
- 게이트웨이 방식은 "호스트당 게이트웨이 하나" 규칙 때문에 두 번째 프로필을 곧 없어질 임시 설정(`gateway.standalone`)으로만 띄울 수 있었고, 긴 실행이 lease 상실로 취소됐다 → in-process 결정을 뒷받침.
- 사용자가 이전에 Hermes로 만든 스킬 `web-catalogue-harvesting`("목록 뒤의 JSON 엔드포인트부터 찾아라")을 학습 실행이 실제로 읽었고, artbava에서 API를 찾았다. 이 내용은 `venue-skill-author` 메타 스킬의 출발점으로 쓴다.

## 발견한 문제와 조치

| 문제 | 원인 | 조치 |
|---|---|---|
| 한글이 깨져 저장됨 (artbava 저장 8건 제목 복구 불가) | 한국어 Windows에서 stdio 기본 인코딩이 cp949 | MCP 서버 stdin/stdout `reconfigure(encoding='utf-8')`, `mcp_servers.eqa.env.PYTHONUTF8=1`, 스크립트 실행 시 `PYTHONUTF8=1`. **본 구현의 모든 프로세스 경계에서 UTF-8 강제** |
| 새 HERMES_HOME에서 첫 실행이 실패 | Hermes가 데이터 위치별 런타임을 준비한 뒤 프로세스를 한 번 재실행 → stdin으로 넘긴 작업이 사라짐 | 작업은 파일 경로 인자로 넘김. 설치 단계에서 한 번 미리 준비 |
| 에이전트가 `C:\workspace\sema`에 작업 파일을 씀 | 복제한 설정의 `terminal.cwd: C:\workspace` | 파일은 `spike/data/scratch/sema`로 옮김. `terminal.cwd`를 작업 폴더로. **hermes-home 템플릿에 cwd 명시** |
| SeMA 스킬이 `skills/venue-artbava/venue-sema`에 생김 | 에이전트가 `skill_manage`의 category에 다른 스킬 이름을 넣음 | 수동으로 옮김. 메타 스킬과 지시문에 category 명시, `register_skill` 도구가 위치를 검증 |
| 스킬 생성 1회 실패 | 새 스킬 description은 60자 한도 | 메타 스킬에 명시 |
| SeMA가 80회 상한에 걸림 | 스크립트 디버깅을 terminal로 반복(52회) | 상한 120 시험 + 메타 스킬에 "한 항목 먼저, 그다음 전체" 절차 |
| artbava 스크립트 82초 | 매번 137건 상세 API를 모두 호출 | 스크립트 계약을 `list()`(목록만, 수 초) + `detail(item)`(새 항목만)으로 나눈다 — 설계 §5.1 그대로 |
| Jev 4회가 응답 없이 끝남 (비용 0) | 그림 내려받기 실패로 추정 (미조사) | 본 구현에서 실패 사유 기록 |

## 다음 단계 (Phase 1로)

1. `venue-skill-author` 메타 스킬 작성(위 표의 함정 + 스크립트 계약 + list/detail 분리).
2. hermes-home 템플릿(모델·MCP·`skills.create_dir`·`terminal.cwd`·큐레이터 자동 정리 끔).
3. 앱 뼈대(FastAPI·SQLite)와 MCP 서버를 앱 DB에 연결, RunManager가 worker를 띄우고 이벤트를 SSE로 중계.
4. 나머지 포털 3곳(네오룩·서울문화포털·서울 관광 포털)과 MMCA로 학습 반복 측정.
