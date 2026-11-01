# 진행 기록

## 2026-11-01 Phase 1 — 앱 뼈대

### 만든 것 (`backend/eqa/`)

| 모듈 | 내용 |
|---|---|
| `domain.py` | 이전 프로젝트의 규칙을 순수 함수로 이식: 종료일만 있는 기간(시작=오늘), 끝난 전시 제외, 공간 이름 비교 키, 같은 전시(메타데이터), 판정에 올릴 쌍(같은 장소·같은 종료일·제목 4글자), 자동 등록 조건 |
| `store.py` | SQLite(WAL, 웹 앱과 MCP 프로세스가 같은 파일 사용). 공간·출처·전시·출처별 페이지 연결·포스터·재등록 억제·실행·실행 이벤트 |
| `ingest.py` | 에이전트 경로와 스크립트 경로가 같이 쓰는 저장 입구. 페이지 주소 정규화(퍼센트 인코딩 해제), 같은 페이지 → 갱신, 같은 전시 → 병합, Jev 같은 전시 0.8 이상 → 별칭 병합, 자동 등록 또는 검토 대기 |
| `judge.py` | Jev 판정 계층(D4): 포스터 3분류(0.6), 같은 전시(0.8), 전시 여부(0.8), 서울 밖(0.7) |
| `posters.py` | 그림 받기, 여백 자른 dhash로 사본 제거(10비트), 600px WebP(내용 해시 이름) |
| `runner.py` | 모델이 쓴 스크립트 실행(D1): import 허용 목록·금지 호출 정적 검사, `python -I -X utf8` 별도 프로세스, 비밀 없는 환경, 시간 제한. 계약은 `list` / `detail <url>` |
| `fast.py` | 빠른 길: `list` → 새 페이지만 `detail` → 저장 → 포스터. 스크립트 실패를 "새 전시 없음"으로 읽지 않고 출처를 `broken`으로 |
| `mcp_server.py` | Hermes용 MCP: `save_exhibition`, `judge_posters`, `list_saved`, `test_site_script`, `register_skill` |
| `hermes/worker.py`, `hermes/runs.py`, `hermes/prompts.py` | 실행 1건 = worker 프로세스 1개(Hermes 인터프리터). 이벤트를 DB에 쌓고, 한 번에 scout 하나, 멈추기는 프로세스 트리 종료 |
| `web.py` | FastAPI: 출처 추가·학습·수리·빠른 확인, 실행 조회·SSE·멈추기, 전시 목록·확인·삭제, 포스터 |

그 밖에: `skills/venue-skill-author/SKILL.md`(학습용 메타 스킬, 스크립트 계약과 Phase 0의 함정), `hermes-home.template/config.yaml` + `scripts/setup_hermes_home.py`(EQA 전용 Hermes 홈, 모델 키는 `DEPLOY_API_KEY` 하나만 들어감).

### 검증

- 테스트 25개 통과(`backend/tests`: 규칙, 저장 입구, 스크립트 실행기, 빠른 길). 실제 네트워크·모델은 쓰지 않음.
- 실제 SeMA, API 경유:
  - Phase 0 스크립트로 빠른 확인: 22건 목록, 22건 저장(후보 14, 기간 없는 상설 전시 8건은 검토 대기), 포스터 19, **35초**, 에이전트 호출 없음.
  - 앱의 RunManager로 수리 실행(Hermes가 스크립트를 `list`/`detail` 계약으로 바꿈): 11.6분, 도구 66회, `test_site_script` 통과 후 `register_skill`.
  - 바뀐 스크립트로 빠른 확인: 목록 **1.68초**, 전체 **1.69초**, 새 전시 0.
- 실행 이벤트는 `/api/runs/{id}/events` SSE로 화면 없이도 실시간으로 받았다.

- 실제 MMCA, 새 출처 학습 전 과정(API로 출처 추가 → 학습 실행):
  - 8.9분, 도구 69회. Hermes가 jQuery `$.ajax` 뒤의 엔드포인트를 찾아 `list`/`detail` 스크립트를 썼고, 첫 테스트에서 주소 형식 차이로 실패한 뒤 12초 만에 고쳐 통과·등록.
  - 앱 MCP로 저장 8건, Jev 포스터 8/8.
  - 첫 빠른 확인: 목록 21건 0.73초, 새 13건 중 11건 저장(포스터 11), 2건 Jev가 전시 아님으로 제외(서도호 다큐멘터리 상영, MMCA 다원예술 — 후자는 경계 사례), 12.7초.
  - 제외한 페이지가 확인 때마다 다시 판정되던 문제를 고침(`skipped_pages`, 스키마 v2). 이후 확인 **0.68초**, 새 전시 0.

### 알게 된 것

- `python -I`는 `PYTHON*` 환경변수를 무시해 `PYTHONUTF8`이 적용되지 않는다 → `-X utf8` 플래그로 강제.
- Windows의 curl은 한글 인자를 깨뜨린다. API 시험은 Python 클라이언트로.
- 빈 HERMES_HOME은 Hermes가 의존성을 데이터 위치별로 준비하다 실패할 수 있다. 지금은 Phase 0에서 준비된 `.hermes-home`에 템플릿 설정을 덮어쓴다. 새 PC 설치 절차는 미정.

### 남은 일

- 제외 판정을 사용자가 되돌리는 경로(화면에서 "전시 맞음")와 경계 사례(다원예술) 기준.
- artbava 스크립트를 계약으로 바꾸기(수리 실행), 나머지 포털 3곳 학습.
- 일정 실행기(출처별 주기), 스크립트 실패 시 자동 수리 예약.
- 스크립트의 네트워크 목적지 제한(Windows에서 미구현, runner.py에 명시).
- Phase 3(색인·큐레이터), Phase 4(프론트엔드).
