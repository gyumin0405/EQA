# EQA — 전시 큐레이터 에이전트 (v3)

전시 정보를 찾고, 공간 웹사이트를 추적하고, 큐레이터 에이전트와 대화하며 볼 전시를 고르는 단일 사용자 로컬 앱.
사이트를 처음 읽고 수집 스크립트를 쓰는 일은 [Hermes Agent](https://github.com/NousResearch/hermes-agent)(v0.22.5, 고치지 않고 사용)가,
저장·규칙·판정(Jev)·일정·화면은 이 저장소의 코드가 맡는다. 한 번 배운 사이트는 다음부터 에이전트 없이 스크립트로 수 초 안에 다시 확인한다.

- 설계: [docs/design.md](docs/design.md)
- Phase 0 검증: [docs/phase0-spike.md](docs/phase0-spike.md)
- 진행 기록: [docs/progress.md](docs/progress.md)
- 다음에 할 일: [docs/next.md](docs/next.md)

## 실행 (Windows)

전제: Hermes Agent가 `%LOCALAPPDATA%\hermes`에 설치되어 있고, 프로젝트 `.env`에 `DEPLOY_API_KEY`와 `OPENROUTER_API_KEY_B`가 있다.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e "backend[test]"
.\.venv\Scripts\python.exe scripts\setup_hermes_home.py
.\.venv\Scripts\python.exe -X utf8 -m eqa.web          # http://127.0.0.1:8765
.\.venv\Scripts\python.exe -m pytest backend
```

## 구조

```text
backend/eqa/    앱 (규칙·저장·판정·스크립트 실행기·MCP 서버·실행 관리·API)
skills/         venue-skill-author(메타 스킬) + Hermes가 만든 공간별 스킬 venue-*
hermes-home.template/   EQA 전용 Hermes 설정 원본
spike/          Phase 0 실험 코드 (보존)
```
