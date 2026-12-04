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

## 공개 데모 배포

발표 청중이 전시를 보고, 지도에서 찾고, 큐레이터에게 물어볼 수 있는 데모. 가입은 없고, 목록은 고정이며(아트맵 출처 제외),
전시 수집과 개인 기능(별표·반응·취향)은 꺼져 있다. 큐레이터는 동시에 20개까지 답한다(한 브라우저 하루 10개). 자세한 내용(위험, 서버 사양, HTTPS)은 [docs/deploy.md](docs/deploy.md)에 있다.

```powershell
.\.venv\Scripts\python.exe -X utf8 scripts\make_public_snapshot.py    # deploy\data: 공개용 스냅숏
docker build -t eqa-demo .                                           # 앱 + 화면 + 임베딩 모델 + Hermes v0.22.5(Linux)
Copy-Item deploy\.env.example deploy\.env                            # DEPLOY_API_KEY 등 채우기 (git 밖)
docker run --rm --env-file deploy\.env -p 8765:8765 -v eqa-data:/data eqa-demo
```

발표에는 GitHub Codespaces(4코어·16GB, 무료 사용량)에서 `bash deploy/codespace.sh`로 띄운다(절차는 docs/deploy.md).
서버(VM 한 대, 8 vCPU·8GB)에서는 `EQA_DOMAIN=<도메인> docker compose -f deploy/docker-compose.yml up -d --build`로
Caddy(HTTPS)와 함께 띄운다.

## 구조

```text
backend/eqa/    앱 (규칙·저장·판정·스크립트 실행기·MCP 서버·실행 관리·API)
skills/         venue-skill-author(메타 스킬) + Hermes가 만든 공간별 스킬 venue-*
hermes-home.template/   EQA 전용 Hermes 설정 원본
spike/          Phase 0 실험 코드 (보존)
```
