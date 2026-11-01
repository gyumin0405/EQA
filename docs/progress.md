# 진행 기록

## 2026-11-01 Phase 2 — 출처 6곳, 실행 큐, 일정 실행 (브랜치 `phase-2-sources`)

### 만든 것

- **실행 큐**(`hermes/runs.py`): 학습·수리 요청은 `queued`로 기록되고 한 번에 하나씩 실행. 같은 출처의 대기·실행 중 요청은 하나로 합침. 대기 중 멈추기는 큐에서 뺌. 앱 재시작 시 끝나지 않은 실행은 `app_restarted`로 실패 처리(`interrupt_unfinished_runs`).
- **일정 실행기**(`scheduler.py`): 앱이 켜져 있는 동안 1분마다 출처별 주기(`schedule_days`)가 지난 출처를 스크립트로 확인. 스크립트가 고장 나면 수리 실행을 큐에 넣고, 그 시도를 이번 주기 확인으로 쳐서 매 분 반복하지 않음. 꺼져 있던 동안 밀린 확인은 켜질 때 출처당 한 번.
- 스킬 이름 규칙 개선: `korean.visitseoul.net` → `venue-visitseoul`, `culture.seoul.go.kr` → `venue-culture-seoul`(언어 하위 도메인·공용 접미사 제거). 이미 만든 `venue-korean`은 `venue-visitseoul`로 바꿈.
- 메타 스킬: 월별 목록은 스크립트가 날짜로 계산, 출처 쪽 필터를 쓸 것. 서울 날짜는 `timezone(timedelta(hours=9))`(Windows에 tzdata가 없어 `zoneinfo`가 실패).

### 실제 실행 (큐로 연속 4건, 앱 API 경유)

| 출처 | 실행 | 시간 | 스크립트가 찾은 방식 | 첫 확인 | 이후 확인 |
|---|---|---|---|---|---|
| artbava | 수리(전체 실행 → list/detail) | — (도구 34회) | REST API, `tags[0]`로 서울만 | 137건 목록 5.2초, 새 117(포스터 117), 병합 13, 서울 밖 3, 312초 | **5.3초** |
| 네오룩 | 학습 | 17.6분 (도구 105회) | API 없음, `/archives` HTML 한 장이 진행·예정을 나눠 줌. 지역은 상세의 주소에만 있어 상세 98장을 병렬로 읽고 서울만 | 40건, 새 19(포스터 19), 병합 5, 47초 | **1.5초** |
| 서울문화포털 | 학습 | 12.6분 (도구 110회) | 화면은 빈 껍데기, 숨은 `jsonList.json`(`searchField=EXHIBITION`) | 82건, 새 58(포스터 58), 병합 12, 132초 | **1.3초** |
| 서울 관광 포털 | 학습 | 19.7분 (도구 104회) | HTML 목록 + 장소는 달력 API | 27건, 새 15(포스터 15), 병합 2, 47초 | **1.7초** |

- 누적: 출처 6곳 모두 `active`, 전시 473건(목록 459, 검토 대기 14).
- 출처 사이 병합 13건(artbava ↔ SeMA·MMCA)을 눈으로 확인: 모두 같은 전시(영문 부제·기관 접두어 차이).
- **Hermes가 우리 메타 스킬을 스스로 고쳤다**: artbava 수리 뒤 "`list`는 상세 페이지로 퍼지지 말 것", "마감일은 서울 날짜로 비교"를 `venue-skill-author`에 추가. git에서 검토 가능. (서울 날짜 방법은 Windows에 맞게 다시 고침.)
- 에이전트가 스킬 폴더에 이름이 깨진 임시 파일을 남김(`......dataworkscratch-cultureerr.txt`: Windows 경로가 파일 이름으로 붙음). 지움. 스킬 폴더 쓰기 검사가 필요.

### 남은 일

- `register_skill`이 스킬 폴더에 `extract.py`·`SKILL.md` 외 파일이 있으면 거절하거나 정리.
- 네오룩 `list`가 상세 98장을 읽는 것은 메타 스킬 규칙과 어긋나지만 지역 판정 때문(1.5초라 실용상 문제없음).
- 검토 대기 14건과 '자동 등록 · 확인 전' 459건의 확인 방식은 화면(Phase 4)에서.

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
