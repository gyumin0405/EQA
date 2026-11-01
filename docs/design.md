# 전시 큐레이터 에이전트 v3 설계 — Hermes Agent 통합판

작성일: 2026-11-01
상태: 설계 초안 + Phase 0 스파이크 진행 중(`spike/`). Hermes Agent 관련 사실은 공식 문서(v0.22.5, 2026-10-22 릴리스) 기준이며, 직접 실행해 확인하지 않은 항목은 **(미확인)** 으로 표시했다.
참고한 이전 프로젝트: 소요일지 (v2.2 설계 + 2026-10-29까지의 진행 기록). 원래 폴더는 2026-11-01에 지웠고, 판단·진행 기록은 [archive/소요일지](archive/소요일지/README-보관.md)에 남김.

---

## 0. 한 문단 요약

전시 정보를 **찾고·읽고·사이트별 수집 스크립트를 스스로 만들고 고치는 일**은 Hermes Agent에 맡긴다. 우리 앱은 **저장·중복 판정·승인 규칙·벡터 색인·일정 실행·화면**만 맡는다. 두 쪽은 정해진 인터페이스 두 개로만 만난다. 하나는 앱이 실행 1건마다 띄우는 **worker 프로세스**(Hermes의 `AIAgent`를 그 안에서 직접 실행하고 진행 이벤트를 JSON 줄로 돌려줌)이고, 다른 하나는 Hermes가 앱의 데이터를 읽고 쓰는 **우리 MCP 서버(`eqa`)** 다. Hermes 소스는 고치지 않고 버전 고정으로 vendor한다(§2.1). 한 번 배운 사이트는 다음부터 **Hermes를 부르지 않고** 앱이 스크립트를 직접 돌린다(빠른 길). 스크립트가 깨지면 그때만 Hermes를 불러 고친다(복구 길).

---

## 1. 이전 프로젝트에서 배운 것

### 1.1 가져갈 것 (검증된 결정)

| 영역 | 이전 결정 | v3에서 |
|---|---|---|
| 역할 분담 | "판단은 모델, 권한·저장·예산·격리는 코드" | 그대로. 판단 주체가 자체 루프 → Hermes로 바뀔 뿐 |
| 출처 | 설명이 두꺼운 출처로 좁힘: artbava, 네오룩, 서울문화포털, 서울 관광 포털 + 국공립 미술관 | 초기 시드 그대로 (`sources.py`의 월별 주소 생성 포함) |
| 포털 ≠ 공간 | 포털은 발견 경로일 뿐 공간 출처가 아님. 같은 웹사이트 = 같은 공간 | 그대로 데이터 모델에 반영 |
| 자동 등록 | 공간 이름 확인 + 온전한 기간 + 오늘 끝나지 않음 + 그림에서 읽은 기간 아님 + 지운 전시 아님 | 코드 규칙으로 그대로 이식 |
| 종료일만 있는 전시 | 시작일 = 오늘(서울), `start_date_assumed` 표시, 동일성 판정에서 무시 | 그대로 |
| 끝난 전시 | 저장 거절 | 그대로 |
| 중복 병합 | 같은 공간·같은 기간·다른 제목 → 같은 전시인지 모델에 묻고 0.8 이상이면 별칭으로 병합 | 판정 주체만 Hermes(또는 저가 모델)로 |
| 포스터 | 그림별로 "이 전시 포스터 / 다른 전시 포스터 / 포스터 아님"을 따로 묻기, 지각 해시로 같은 그림 사본 제거(여백 잘라낸 뒤 10비트 이내), 600px WebP 내용 해시 저장 | 판정 로직과 저장 형식 그대로. **스크립트가 배운 포스터 위치를 다음부터 재사용**하는 것이 새로 추가됨 |
| RAG | 승인된 전시의 원문만 색인, 인용은 원문에서 코드가 복사·검증 | 그대로. 저장소만 sqlite-vec로 |
| 큐레이터 대화 | 대화(스레드) 단위, '이어서 묻기'만 맥락 유지 | Hermes 세션 = 스레드로 대응 |
| 웹 문장은 데이터 | 프롬프트 주입 방어 | MCP 도구 쪽 검증으로 유지 |

### 1.2 버릴 것 / 벽에 부딪힌 원인

- **자체 에이전트 런타임(`runtime.py`, `scouter.py` 1,556줄, `openrouter.py`)**: 도구 루프·요소 ID·조각 ID 인용·목록 대기열을 전부 직접 만들다 보니 사이트 하나 대응할 때마다 코드가 늘었다. → Hermes의 `browser_exec`·`vision_analyze`·`execute_code`로 대체.
- **`web_watch_recipe.py`의 "재생 레시피"**: selector 경로와 페이지 해시만 저장해서 "바뀌었는가"는 알 수 있어도 **"무엇이 새로 생겼는가"를 추출하지 못했다.** 페이지가 조금만 바뀌어도 해시가 달라져 결국 모델 재실행. → 실제로 데이터를 뽑는 **스크립트**를 저장하는 방식으로 바꾼다. 이것이 v3의 핵심 변경이다.
- **요청 단위 micro-USD 예약 원장(`budget.py`)**: Hermes가 제공자를 직접 호출하므로 요청마다 끼어들 수 없다. → 실행(run) 단위 상한 + 제공자 측 키 한도로 단순화(§8).
- ~~Jev(TypeSafe) 의존 제거~~ → **철회(2026-11-01, 사용자 결정)**: Jev는 유지하고 워크플로의 판정 계층으로 통합한다(§5.5). 닫힌 선택지 판정에서 비용·속도 이점이 크다.
- **단일 `index.html`(1,458줄)**: 화면을 새로 설계하면서 프레임워크로 옮긴다(§7).

---

## 2. Hermes Agent에서 쓰는 것과 그 근거

| Hermes 기능 | 쓰는 곳 | 비고 |
|---|---|---|
| 네이티브 Windows 지원(Tier 1, WSL2 불필요) | 설치 | 설치 경로 `%LOCALAPPDATA%\hermes\`. `terminal` 도구는 **Git Bash** 필요 |
| `AIAgent`(라이브러리, `run_agent.py`) + `tool_progress_callback` | 앱 → Hermes 작업 지시, 진행 상황 실시간 표시 | 실행 1건 = worker 프로세스 1개. 멈추기 = 프로세스 종료 |
| MCP 클라이언트(`config.yaml`의 `mcp_servers`) | Hermes → 우리 앱 데이터 | 툴셋 이름 `mcp-eqa`, 도구 이름 `mcp__eqa__<tool>` (확인 2026-11-01) |
| 스킬(agentskills.io 형식, `SKILL.md` + `scripts/`) + `skill_manage`(create/patch/write_file) | 공간별 수집 스크립트 저장·수정 | `skills.create_dir`로 **프로젝트 폴더 안**(`skills/`)에 쓰게 해 git으로 버전 관리 (`external_dirs`는 읽기 전용) |
| `browser_exec`(로컬 헤드리스 Chromium, 무료) | 처음 보는 사이트 탐색 | `hermes pm install chromium` |
| `vision_analyze` / 스크린샷 자동 첨부 | 포스터 판정, 그림 속 기간 읽기 | vision 지원 모델 필요 |
| `web_search`, `web_extract` | 공간 사이트 찾기, 포털에 설명이 없을 때 보강 | 무료 제공자 범위 **(미확인)** |
| `AIAgent(enabled_toolsets=…, max_iterations=…)` | 역할별 도구 권한 분리 | 프로필 대신 **코드의 생성자 인자**로 경계를 둔다 |
| `memory`(USER.md) | 큐레이터의 사용자 취향 기억 | 1,375자 한도라 요약용으로만. scout는 `skip_memory=True` |

**쓰지 않는 것**: API 서버·게이트웨이, 프로필 여러 개, Hermes cron(앱이 직접 일정 관리, §6), 메시징 게이트웨이, TUI·데스크톱 앱·ACP, 원격 터미널 백엔드, 스킬 큐레이터의 자동 정리(수집 스킬이 30일 미사용으로 보관되지 않게 끔). 모두 설정으로 끄거나 쓰지 않을 뿐 소스는 고치지 않는다.

### 2.1 통합 방식 결정 (2026-11-01, 사용자 결정)

- **포크하지 않는다.** 버리려던 것(게이트웨이·cron·TUI 등)은 대부분 설정으로 꺼지고, 남는 것(브라우저·스킬·MCP·에이전트 루프)이 정확히 쓰려는 몸통이다. 포크하면 "무엇을 직접 썼는가"의 경계가 흐려진다.
- **vendor + 버전 고정**: `vendor/hermes`에 `git clone --depth 1 --branch v0.22.5`. 엔진은 vendored, 계약(MCP·스크립트 계약)과 판정 계층(Jev)·도메인 규칙은 우리 코드(`backend/eqa`)로 git에서 구분된다. 개발 중에는 이미 설치된 `%LOCALAPPDATA%\hermes`(같은 v0.22.5)를 써도 된다.
- **in-process, 실행별 subprocess**: 처음 설계의 "게이트웨이 + `/v1/runs`"를 버린다. Phase 0에서 실제로 "호스트당 게이트웨이 하나" 규칙에 걸려 곧 없어질 임시 설정(`gateway.standalone`)으로만 두 번째 프로필을 띄울 수 있었다. 대신:
  - `worker.py`가 Hermes 인터프리터(Python 3.14.9)와 Hermes의 조합 환경(`python -m pm.environments` = `activate.ps1`이 만드는 것)에서 `AIAgent`를 실행한다. FastAPI 프로세스에는 Hermes를 import하지 않는다 → 의존성이 섞이지 않고, 에이전트가 죽어도 웹서버는 산다.
  - 진행 이벤트: `tool_progress_callback("tool.started"/"tool.completed", …)` → JSON 줄 → 앱이 화면용 SSE로 중계.
  - 큐레이터 대화는 우리 DB의 메시지를 `conversation_history`로 넘긴다(대화 데이터의 주인이 앱).
  - `HERMES_HOME`은 하나 필요하다(모델 제공자·`mcp_servers`·`skills.create_dir`를 config.yaml에서 읽음). 저장소 안 `.hermes-home/`(git 제외)에 EQA 전용으로 두어 사용자 개인 Hermes와 분리한다.
- **MCP는 유지**: in-process라 Hermes 도구 레지스트리에 직접 꽂을 수도 있지만, MCP로 두어야 계약이 독립된 코드로 남고 worker가 DB를 직접 만지지 않는다.
- 이전에 쓴 "활성화 스크립트가 POSIX 기준"은 틀렸다. `activate.ps1`이 있다.

---

## 3. 전체 구조

```text
┌──────────────────────── 브라우저 (프론트엔드, Vite + React) ────────────────────────┐
│  전시 그리드 · 공간/추적 · 발견(실행 실시간 로그) · 큐레이터 대화 · 설정           │
└───────────────▲──────────────────────────────────────────────┬─────────────────────┘
                │ REST + SSE                                     │
┌───────────────┴──────────────── EQA 앱 서버 (FastAPI, 127.0.0.1) ────────────────────┐
│ API 라우터 │ 실행 관리자(RunManager) │ 일정 실행기 │ 스크립트 실행기(빠른 길)         │
│ 도메인 규칙(자동 등록·중복·기간) │ 포스터 저장 │ 색인기(임베딩) │ SQLite + sqlite-vec  │
│ MCP 서버 "eqa"                                                                         │
└───────▲──────────────────────────────────┬──────────────────────────▲────────────────┘
        │ mcp__eqa__* 도구 호출            │ subprocess (실행 1건당)   │ subprocess
        │                                  │ stdin: 작업 JSON           │ (스크립트 실행기)
        │                                  ▼ stdout: 이벤트 JSON 줄     │
┌───────┴──────── worker.py (Hermes 인터프리터, HERMES_HOME=.hermes-home) ┐ ┌──────┴────────────┐
│ AIAgent(role="scout")  browser·web·skills·file·terminal·mcp-eqa, 80회 │ │ skills/venue-*/    │
│ AIAgent(role="curator") mcp-eqa·clarify(+memory), 15회                │─▶│  SKILL.md          │
│ 역할 경계 = 생성자 인자(enabled_toolsets, max_iterations)              │ │  scripts/extract.py│
└────────────────────────────────────────────────────────────────────────┘ └───────────────────┘
```

- 서버는 loopback에만 바인딩. 단일 사용자. 열린 포트는 앱 서버 하나뿐이다.
- 역할 경계는 worker의 `ROLES` 표(코드)에 있다. 큐레이터는 브라우저·터미널·스킬 쓰기 권한이 없다.
- MCP 서버는 Phase 0에선 Hermes가 stdio로 띄운다. 본 구현에서는 앱 DB를 쓰므로 앱 서버의 Streamable HTTP 엔드포인트로 옮길지 Phase 1에서 정한다.

---

## 4. 데이터 모델 (SQLite)

```text
venues            공간. id, name, aliases[], website, instagram, address, district, deleted_at
sources           추적 대상 URL. id, venue_id?(포털이면 null), kind(portal|venue_site|instagram),
                  url 또는 url_template(월별), schedule_days, status(learning|active|broken|paused),
                  skill_name, skill_version(git hash), last_fast_run_at, last_repair_at
exhibitions       id, venue_id, title, title_aliases[], artists[], start_date, end_date,
                  start_date_assumed, period_from_image, price, hours, status(proposed|candidate|deleted),
                  auto_registered_at, reviewed_at, poster_id
exhibition_links  exhibition_id, source_id, page_url, external_key, first_seen_at, last_seen_at
posters           id(내용 해시 32자), width, height, origin_url, phash, confidence
documents         id, exhibition_id, url, kind(intro|curator_note|artist_note|caption), text, fetched_at, version
chunks            id, document_id, text, start, end   +  chunks_vec (sqlite-vec 가상 테이블)
                  + chunks_fts (FTS5, 한국어 키워드 보조)
runs              id, kind(learn|fast|repair|curate), source_id?, hermes_run_id, status, started/ended,
                  cost_usd(사후 집계), tool_calls, error
run_events        run_id, ts, type, summary            ← SSE를 화면에 다시 보여주기 위한 요약만
suppressions      지운 전시·숨긴 제안의 최소 식별 기록 (재등록 억제)
curator_threads   id, hermes_session_id, title, created_at
curator_messages  id, thread_id, role, text, cited_exhibitions[], cited_chunks[]
preferences       사용자가 직접 쓴 취향 메모 (Hermes USER.md와 동기화)
```

이전 `app.db`(후보 488건, 포스터 등)는 Phase 2 이후 일회성 가져오기 스크립트로 옮길 수 있다(선택).

---

## 5. 핵심 흐름: 사이트를 배우고, 다음부터 빠르게

### 5.1 스크립트 계약 (가장 중요한 인터페이스)

모든 공간 스킬은 같은 계약을 지킨다. Hermes가 만든 스크립트지만 **실행은 항상 앱의 스크립트 실행기**가 한다.

```text
skills/venue-<slug>/
  SKILL.md              이 사이트의 구조, 함정, 포스터 위치, 마지막 수리 이유 (사람·에이전트용 메모)
  scripts/extract.py    def list_page(ctx) -> list[Item]
                        def detail_page(ctx, item) -> Detail      # 선택
  references/sample.json  학습 때 실제로 저장한 결과 (회귀 기준)
```

- 입력: `ctx`는 앱이 주입하는 제한된 도구 상자 — `ctx.get(url)`(허용 도메인만, 속도 제한), `ctx.render(url)`(JS 필요 시 Playwright), `ctx.html(text)`(selectolax 파서), `ctx.today`.
- 출력: `{title, url, start, end, venue_name, artists, poster_url, description}` JSON. 스키마 검사(pydantic)를 통과해야 한다.
- 금지: 파일 쓰기, 임의 네트워크, 하위 프로세스. 정적 검사(AST로 import 허용 목록)와 실행 시 격리(별도 프로세스, 시간 제한 60초, 환경변수 비움)로 강제.
- 이유: 이전 설계는 "selector는 데이터, 실행 코드는 금지"였다. v3는 모델이 쓴 코드를 실행하므로 이 원칙을 **"정해진 도구 상자 안의 코드만 실행"** 으로 바꾼다. (D1 결정, 2026-11-01)

### 5.2 처음 보는 사이트: 학습 실행 (`learn`)

```text
사용자: 공간/포털 URL 추가 (또는 큐레이터 대화에서 "여기 추적해줘")
앱:  sources(status=learning) 생성 → scout 프로필에 /v1/runs
     지시문 = 고정 템플릿 + /venue-skill-author 스킬(우리가 미리 작성) 프리로드
Hermes:
  1. browser_exec로 목록 → 상세 탐색, 현재·예정 전시만 읽음
  2. 전시마다 mcp_eqa_save_exhibition(...)            ← 앱이 규칙 검사 후 저장/자동 등록
  3. 상세 페이지 큰 그림 후보 → vision으로 그림별 3분류 → mcp_eqa_attach_poster(...)
  4. skill_manage create venue-<slug> + write_file scripts/extract.py
  5. mcp_eqa_test_site_script(source_id)              ← 앱이 계약대로 실행해 결과와
                                                         2단계에서 저장한 목록을 비교해 돌려줌
  6. 불일치하면 스크립트 고치고 5로 (최대 N회)
  7. mcp_eqa_register_skill(source_id, skill_name)    ← 앱이 마지막으로 직접 검증 후 status=active
앱:  SSE 이벤트를 run_events에 요약 저장, 화면에 실시간 표시
```

`venue-skill-author`는 우리가 저장소에 넣어 두는 **메타 스킬**이다. 스크립트 계약, `ctx` 사용법, 포스터 판정 기준, 이전 프로젝트에서 얻은 함정(같은 포스터 두 사본, '관련 전시' 영역의 다른 포스터, 목록 페이지를 출처로 저장하지 말 것, 종료일만 있는 기간, 서울 밖 전시)을 담는다. 이전 프로젝트의 진행 기록이 사실상 이 스킬의 원재료다.

### 5.3 다음부터: 빠른 실행 (`fast`) — Hermes 호출 없음

```text
일정 실행기 → 스크립트 실행기(extract.py) → 스키마 검사 + 건전성 검사
  ├ 통과: 기존 exhibition_links와 비교 → 새 항목만 저장 규칙 적용 → 새 포스터만 내려받기
  │       새 전시의 원문은 detail_page로 가져와 색인
  └ 실패: 0건, 필수값 누락 비율 과다, 이전 대비 급감, 예외, 시간 초과
          → "새 전시 없음"으로 확정하지 않음 → 복구 실행 예약
```

- 이전 Watcher 실측: 일민미술관 재확인 141초 → 6초(레시피). v3 목표는 **스크립트 실행 수 초 + API 비용 0**을 기본 경로로 만드는 것.
- 포스터: 스크립트가 배운 위치(`og:image`, 특정 영역 등)에서 `poster_url`을 낸다. 신뢰도 낮은 사이트만 vision 판정을 추가로 돌린다(§5.4).

### 5.4 깨졌을 때: 복구 실행 (`repair`)

- 트리거: 빠른 실행 실패, 또는 주기적 감사(예: 14일마다 한 번은 Hermes로 직접 읽고 스크립트 결과와 대조 — 이전 설계의 "조용한 오추출 점검").
- `/venue-<slug>` 스킬을 프리로드한 scout 실행. 지시: "실패 원인 + 마지막 결과를 보고 `skill_manage patch`로 고친 뒤 `test_site_script` 통과시키기".
- 실행당 최대 시간·반복 수 제한. 실패하면 source.status=broken, 화면에 표시. 사용자에게 selector나 코드를 보여주지 않는다(이전 원칙 유지).
- 스킬 폴더는 git 저장소 안이므로 수리 전후 diff가 남는다.

### 5.5 판정 계층: Jev (D4 결정, 2026-11-01)

**원칙: 생각과 탐색은 Hermes(기본 모델), 닫힌 선택지 판정은 Jev.** 판정 로직은 앱의 `judge/` 모듈 하나에만 있고, 두 경로가 같은 함수를 쓴다.

- 학습·복구 중(Hermes 실행 안): Hermes가 직접 판단하지 않고 MCP 도구 `mcp_eqa_judge_*`를 부른다 → 앱이 Jev를 호출해 선택지·확신도를 돌려준다. 기본 모델(DeepSeek v4.1 flash)은 이미지 입력이 없을 수 있어(Phase 0에서 확인) 포스터 판정은 어차피 Jev가 맡아야 한다.
- 빠른 실행 중(Hermes 없음): 앱이 같은 `judge/` 함수를 직접 부른다. 에이전트 루프 없이 수 초 안에 끝난다.
- Jev는 저장·승인·병합을 하지 않는다. 앱 코드가 선택지와 확신도를 읽고 규칙대로 처리한다(이전 원칙 유지).

| 판정 | 입력 | 선택지 | 문턱 | 쓰는 곳 |
|---|---|---|---|---|
| `judge_posters` | 상세 페이지 큰 그림 ≤4장(지각 해시로 사본 제거 후) + 제목 | 그림마다 이 전시 포스터 / 다른 전시 포스터 / 포스터 아님 | 페이지 순서상 첫 0.6 이상 채택 | 학습, 빠른 실행의 새 전시 |
| `screen_listing` | 목록 항목 제목 + 주변 글 (30개씩 묶음) | 서울 / 서울 밖 / 모름, 끝남 / 진행 / 모름 | 0.7 이상만 건너뜀 | 포털 목록 (빠른 실행에서 상세를 열기 전) |
| `is_exhibition` | 상세 페이지 글 | 전시 / 다른 것(공연·상영·강연·공모) | 다른 것 0.8 이상이면 저장 안 함 | 저장 직전 |
| `same_exhibition` | 같은 공간·겹치는 기간의 두 전시 | 같음 / 다름 | 같음 0.8 이상이면 별칭으로 병합 | 저장 직전 |
| `extraction_sane` (새) | 스크립트가 낸 항목 + 그 페이지 글 일부 | 맞게 뽑힘 / 틀림(제목·기간·다른 전시 섞임) | 틀림 비율이 높으면 복구 실행 | 빠른 실행의 조용한 오추출 감시 |
| `query_relevant` (검토) | 큐레이터 질문 + 검색된 조각 | 관련 / 무관 | Phase 3 평가로 결정 | 검색 결과 재정렬 |

이전 프로젝트에서 확인된 사실은 그대로 이어받는다: `typesafe/jev-1.14`, OpenRouter `systemone` 경로, 이미지는 base64 `assets` + `TypeSafe-Danger-Zone-Images: true` 헤더(OpenRouter 경유 통과 확인), PNG/JPEG 한 변 280~1568px, 요청당 32k(이미지 64k) 토큰, 40항목 ≈ 16k 토큰.

---

## 6. 일정 실행

- 앱 안의 스케줄러(APScheduler 또는 asyncio 루프)가 `sources.schedule_days`에 따라 빠른 실행을 돌린다. 앱이 꺼져 있으면 돌지 않고, 켜질 때 밀린 확인을 출처당 한 번으로 합친다(이전 결정 유지).
- Hermes cron을 쓰지 않는 이유: 빠른 길은 Hermes가 필요 없고, cron은 gateway 상시 실행이 필요하며, 실행 기록이 앱 DB와 분리된다.
- 동시성: scout 프로필 실행은 **한 번에 하나**(같은 프로필 공유 금지 원칙, 스킬 파일 경합 방지). 빠른 실행은 병렬 4개까지.

---

## 7. 큐레이터와 벡터 DB

- 저장: SQLite + **sqlite-vec**(별도 서버 없음) + FTS5 하이브리드 검색. 임베딩은 로컬 `multilingual-e5-small`(이전 캐시 재사용 가능) 또는 `bge-m3`(더 정확, 2.2GB) — Phase 3에서 이전 평가 질문 40개로 비교.
- 색인 대상: 후보로 등록된 전시의 원문만(이전 원칙). 지우면 즉시 검색에서 제외.
- 큐레이터는 **curator 프로필 Hermes 세션**으로 돈다. 스레드 하나 = Hermes 세션 하나(`X-Hermes-Session-Id`), 그래서 '이어서 묻기'가 자연스럽게 된다.
- MCP 도구(읽기 위주):
  - `search_exhibitions(query, filters{지역, 기간, 무료, 지금 볼 수 있음})` → 전시 + 관련 원문 조각(짧은 번호 p1…)
  - `get_exhibition(id)` → 메타데이터 + 원문 문맥
  - `list_upcoming(days)`, `get_preferences()`, `record_feedback(exhibition_id, kind, note)`
- 답변 인용 검증: 앱이 답변 속 `[p3]` 같은 인용 번호를 실제 조각과 대조해 화면에 원문·출처·수집일과 함께 보여준다. 존재하지 않는 인용은 표시하지 않는다.
- 취향: Hermes `memory`(USER.md)에 짧은 요약, 원본 피드백은 앱 DB. 설정 화면에서 사용자가 직접 보고 고친다.
- 큐레이터는 전시를 등록하거나 추적을 켜지 못한다. "여기 추적해줘" 같은 요청은 `propose_source(url)`로 **제안**만 만들고 사용자가 화면에서 승인한다.

---

## 8. 비용과 안전

### 모델과 키 (2026-11-01)

| 용도 | 모델 | 경로 | 키(.env) |
|---|---|---|---|
| Hermes 기본 모델(탐색·스크립트 작성·큐레이터) | `deepseek-ai/deepseek-v4.1-flash-1017` | Deploy(구 Hive) `https://api-sf1-cdn.deploy.com/api/v1` (OpenAI 호환, 도구 호출 확인) | `DEPLOY_API_KEY` |
| 판정 | `typesafe/jev-1.14` | OpenRouter `systemone` | `OPENROUTER_API_KEY_B` |

- Deploy는 응답에 비용을 주지 않는다(사용자가 대시보드에서 확인). 나중에 기본 모델을 OpenRouter로 옮길 수 있게 Hermes 설정의 provider 한 곳만 바꾸면 되도록 둔다.
- **현재 단계에서는 비용을 고려하지 않는다**(사용자 지시, 2026-11-01). 아래 비용 장치는 운영 단계용이며 개발 중에는 실행 상한만 둔다.

### 비용 (D2 결정, 2026-11-01)
요청 단위 예약 원장 대신:
1. **제공자 쪽 상한**: OpenRouter에서 이 앱 전용 키를 만들고 키 자체에 월 한도 설정. 가장 확실한 차단.
2. **실행 단위 상한**: 실행 종류별 최대 시간·`max_iterations`(학습 60, 복구 30, 큐레이터 15 등 Phase 0 측정 후 확정). 초과 시 `/v1/runs/{id}/stop`.
3. **사후 집계**: 실행이 끝나면 OpenRouter 사용량 API로 실행 시간대 비용을 집계해 `runs.cost_usd`에 기록, 설정 화면에 주간 사용액 표시.
4. 빠른 길이 기본이므로 운영 비용의 대부분은 "새 사이트 학습"과 "큐레이터 대화"에서 생긴다. 이전 목표(주간 $1 미만)는 학습이 끝난 뒤의 운영 기준으로 유지.

### 안전 경계
- Hermes에 주는 MCP 쓰기 도구는 앱이 모든 입력을 검증한다: URL은 공개 http(s)만, 날짜 형식·순서, 공간 존재 여부, 지운 전시 억제, 문자열 길이.
- 웹 페이지의 문장은 지시가 아니라 데이터 — 학습 템플릿에 명시하고, 중요한 행위(후보 승인, 추적 활성화, 예산 변경)는 아예 MCP 도구로 노출하지 않는다.
- scout 프로필의 `terminal`·`file` 도구는 Hermes 자체 작업 폴더 안에서만 쓰게 지시하고, `skills.write_approval`은 끔(자동 수리가 목적이므로). 대신 스킬 폴더를 git으로 추적해 변경을 되돌릴 수 있게 한다.
- 스크립트 실행기의 격리(§5.1).
- Instagram 로그인 세션은 v3 초기 범위에서 제외(§10).

---

## 9. 프론트엔드 재설계

### 기술
- **Vite + React + TypeScript**, 서버 상태는 TanStack Query, 실행 진행은 SSE(EventSource). 빌드 결과를 FastAPI가 정적 파일로 서빙(배포는 여전히 로컬 하나).
- 스타일은 CSS 변수 기반 디자인 토큰 + CSS Modules(또는 Tailwind — D3). 한국어 웹폰트는 이전 프로젝트의 Pretendard·고운바탕 서브셋 재사용 가능.

### 화면
| 화면 | 내용 |
|---|---|
| **전시** (홈) | 포스터 3:4 그리드. 탭: 지금 볼 수 있음(종료 임박순) / 곧 시작 / 확인 필요 / 지남. 카드 클릭 → 상세 시트(포스터, 기간·장소·작가, 출처별 링크, '그림에서 읽은 값' 경고, 관심·방문 기록). '자동 등록 · 확인 전' 일괄 확인 |
| **공간** | 추적 중인 공간·포털 목록. 상태 배지: 학습 중 / 정상(마지막 확인 n일 전, 수 초) / 고치는 중 / 고장. 공간 상세에 그 공간의 전시, 스킬 메모(SKILL.md 요약), 수리 이력 |
| **발견** | URL 붙여넣기 또는 "성수동 갤러리 찾아줘" 같은 검색 요청 → 실행 카드에 Hermes 진행이 실시간으로(연 페이지, 저장한 전시, 고른 포스터, 스크립트 테스트 결과). 멈추기 버튼 |
| **큐레이터** | 대화 목록 + 대화창. 답변 안에 언급된 전시가 포스터 카드로 함께 뜨고, 인용 번호를 누르면 원문 조각·출처·수집일 |
| **설정** | 모델·키 상태(값은 표시 안 함), 주간 사용액, 취향 메모, Hermes 연결 상태·버전 |

### 디자인 작업 방식 (D3 결정, 2026-11-01)

디자인 스킬을 순서대로 조합해 처음부터 다시 만든다. 각 단계의 결과는 `DESIGN.md`에 다시 반영되어 다음 세션의 기준이 된다.

| 순서 | 스킬 | 역할 | 이 앱에서 볼 것 |
|---|---|---|---|
| 0 | 직접 작성한 `DESIGN.md` (프로젝트 루트) | 시스템 고정 | 색·타이포·간격 토큰, 컴포넌트 목록, 금지 사항. 없으면 세션마다 미학이 흔들린다 |
| 1 | Hallmark — app screen 범위 (`flow.md`의 App screens 절) | 구조·레이아웃 | 히어로 없음, eyebrow 금지, "밀도가 곧 디자인", 데이터 영역마다 4상태(loading/empty/error/full) |
| 2 | Emil Kowalski 스킬 | 상태 전환·모바일 | mobile-native(100vh 버그, safe area, 탭 지연), break-ui(긴 제목·빈 목록), review-animations |
| 3 | Jakub Krehel 스킬 | 타이포·색·접근성 | better-typography, better-accessibility, better-ui |
| 4 | Vercel web-design-guidelines | 폼·포커스·성능 점검 | 특히 "URL as state" |

이 앱에 맞춰 미리 정해 둘 점:
- **"테이블 > 카드"의 적용 범위**: 공간·실행 기록·비용처럼 비교하고 훑는 화면은 테이블(행)로 만든다. **전시 화면은 예외로 포스터 그리드를 유지**한다. 포스터 자체가 내용이고, 이전 프로젝트에서 사용자가 3열 포스터 그리드를 직접 골랐다. 이 예외는 `DESIGN.md`에 사유와 함께 적어 둔다.
- **URL as state**: 탭(지금 볼 수 있음/곧 시작…), 검색어, 필터, 열린 전시 상세, 큐레이터 대화 ID, 실행 ID를 모두 URL에 둔다(React Router + search params). 이전 앱은 탭 상태가 URL에 없었다.
- **4상태**: 전시 그리드, 공간 목록, 실행 로그, 큐레이터 답변 각각에 loading/empty/error/full을 설계한다. 실행 로그는 여기에 "진행 중(SSE)"과 "멈춤"이 더해진다.
- **break-ui 시나리오**: 40자 넘는 전시 제목, 작가 20명, 포스터 없음, 기간 미확인, 전시 0건, 추적 공간 고장.
- **설치**: Hallmark는 이전 프로젝트의 `.claude/skills/hallmark`를 가져올 수 있다. 나머지 세 묶음은 이 저장소에 아직 없으므로 Phase 4 시작 때 출처를 확인하고 설치한다.

---

## 10. 범위

**v3 초기 포함**: 포털 4곳 + 사용자가 추가하는 공간 사이트의 학습·빠른 실행·복구, 포스터, 자동 등록 규칙, 벡터 검색 큐레이터, 새 프론트엔드.

**나중에**: Instagram(로그인 세션은 Hermes의 `/browser connect`로 전용 Chrome 프로필에 붙이는 방식 검토), 이전 DB 가져오기, 외부 알림, 정기 자동 '발견'(검색 기반 새 공간 찾기).

**범위 밖**: 다중 사용자, 클라우드 배포, 공연.

---

## 11. 개발 단계

### Phase 0 — Hermes 검증 스파이크 (2026-11-01 완료, 결과: [phase0-spike.md](phase0-spike.md))
목표: 설계의 미확인 항목을 실제로 확인하고 진행 여부 결정.
1. Windows에 Hermes v0.22.5 설치(버전 고정), Git for Windows 확인, Chromium 설치
2. `scout` 프로필 + API 서버 켜기, `/v1/runs` 호출과 SSE 이벤트 형식 확인
3. 최소 MCP 서버(`save_exhibition` 하나, 메모리에 저장)를 연결해 `mcp_eqa_save_exhibition` 호출 확인
4. 실제 사이트 2곳(구조가 다른 곳: 예 artbava, SeMA)에서 "추출 + 스크립트 작성 + 재실행" 왕복 측정: 시간, 비용, 스크립트 품질, 포스터 정확도
5. 확인: 프로필 두 개의 포트 분리, 실행별 도구 세트 지정 가능 여부, `external_dirs`에 스킬 쓰기, 실행 비용을 알아내는 방법
산출물: 측정표 + 이 문서의 (미확인) 항목 갱신.

### Phase 1 — 앱 뼈대
FastAPI, SQLite 스키마·마이그레이션, 도메인 규칙(자동 등록·기간·중복·억제) 이식과 테스트, MCP 서버 전체 도구, RunManager(Hermes 실행·SSE 중계·멈추기).

### Phase 2 — 학습·빠른 실행·복구
`venue-skill-author` 메타 스킬, 스크립트 실행기와 `ctx` 도구 상자·격리, `test_site_script`, 일정 실행기, 포스터 저장. 포털 4곳으로 검증.

### Phase 3 — 색인과 큐레이터
원문 저장, 청크·임베딩·sqlite-vec·FTS5, curator 프로필, 인용 검증, 이전 평가 질문 40개로 품질 측정.

### Phase 4 — 프론트엔드
`DESIGN.md` 작성 → Hallmark로 화면 구조 → Emil Kowalski(전환·모바일) → Jakub Krehel(타이포·색·접근성) → Vercel 가이드라인 점검 순서로 구현 (§9). 대상 화면: 전시·공간·발견·큐레이터·설정. 백엔드가 늦어지면 Phase 1의 API 스키마로 만든 목 데이터로 먼저 시작할 수 있다.

### Phase 5 — 운영 안정화
주간 비용 측정, 감사 주기 조정, 이전 DB 가져오기(선택), Instagram 검토.

---

## 12. 폴더 구성 (제안)

```text
EQA/
  DESIGN.md                프론트엔드 디자인 시스템의 기준 (D3)
  docs/                    설계·결정 기록·진행 기록
  backend/
    eqa/
      api/                 REST + SSE 라우터
      mcp/                 MCP 서버(eqa) 도구
      domain/              자동 등록·기간·중복·억제 규칙 (순수 함수, 테스트 집중)
      store/               SQLite, 마이그레이션, sqlite-vec
      hermes/              RunManager(worker 띄우기·이벤트 중계·멈추기), worker.py, 지시문 템플릿
      judge/               Jev 판정 (포스터·서울·전시 여부·같은 전시·추출 점검)
      runner/              스크립트 실행기, ctx 도구 상자, 격리
      posters/             내려받기, 지각 해시, WebP
      index/               청크·임베딩·검색
      scheduler.py
    tests/
  frontend/                Vite + React + TS
  skills/
    venue-skill-author/    우리가 쓰는 메타 스킬
    venue-*/               Hermes가 만들고 고치는 공간 스킬 (git 추적)
  vendor/hermes/           Hermes Agent v0.22.5 (--depth 1, 고치지 않음)
  hermes-home.template/    config.yaml 원본 (설치 시 .hermes-home/으로 복사, 키는 .env에서)
  .hermes-home/            EQA 전용 HERMES_HOME (git 제외)
  data/                    app.db, posters/ (git 제외)
```

---

## 13. 결정이 필요한 것

| ID | 질문 | 상태 |
|---|---|---|
| D1 | 모델이 쓴 수집 스크립트를 앱이 실행해도 되는가? (이전 원칙은 "실행 코드 금지") | **결정(2026-11-01)**: 허용. §5.1의 도구 상자·정적 검사·격리 실행으로 제한 |
| D2 | 비용 통제를 요청 단위 예약에서 "키 한도 + 실행 상한 + 사후 집계"로 바꿔도 되는가? | **결정(2026-11-01)**: 바꾼다 (§8) |
| D3 | 프론트엔드 디자인을 어떻게 만드는가 | **결정(2026-11-01)**: 직접 쓴 `DESIGN.md`로 시스템을 먼저 고정하고, 디자인 스킬을 순서대로 조합해 처음부터 다시 만든다 (§9) |
| D4 | 닫힌 선택지 판정을 어디서 하는가 | **결정(2026-11-01)**: Jev 판정 계층. 앱의 `judge/`가 유일한 구현이고 Hermes는 MCP로, 빠른 실행은 직접 부른다 (§5.5) |
| D5 | Hermes가 쓸 모델 | **결정(2026-11-01)**: Deploy의 DeepSeek v4.1 flash 1017. 나중에 OpenRouter로 옮길 수 있음 (§8) |
| D6 | 프로젝트 이름 — '소요일지'를 이어 쓰는가 | 프론트엔트를 먼저 만들고 그 디자인에 어울리는 이름을 지어 볼게요(규민 씀) |
| D7 | Instagram을 초기 범위에서 빼도 되는가 | **결정(2026-11-01)**: 뺀다 (Phase 5에서 검토) |

---

## 부록: Hermes Agent 확인 출처

- 저장소: https://github.com/NousResearch/hermes-agent (MIT, v0.22.5)
- Windows 설치: https://hermes-agent.nousresearch.com/docs/user-guide/windows-native
- API 서버: https://hermes-agent.nousresearch.com/docs/user-guide/features/api-server
- 스킬: https://hermes-agent.nousresearch.com/docs/user-guide/features/skills
- 스킬 큐레이터: https://hermes-agent.nousresearch.com/docs/user-guide/features/curator
- 브라우저: https://hermes-agent.nousresearch.com/docs/user-guide/features/browser
- Python 라이브러리: https://hermes-agent.nousresearch.com/docs/guides/python-library

위 내용은 문서를 읽고 정리한 것이며, 실제 동작은 Phase 0에서 확인한다.
