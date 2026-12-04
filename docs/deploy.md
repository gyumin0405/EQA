# 공개 데모 배포 (2026-12-03)

12월 16일 발표 청중이 직접 써 볼 수 있는 공개 데모다. 청중은 미리 모은 전시를 보고, 지도에서 찾고,
큐레이터에게 물을 수 있다. 전시 수집과 개인 기능(별표·반응·취향)은 끈다(사용자 결정, 2026-12-03). 회원가입은 없다. 로컬 앱과 같은 코드를
`EQA_PUBLIC=1`로 띄우고, 컨테이너 하나에 앱·화면·임베딩 모델·Hermes v0.22.5를 함께 담는다.

## 무엇이 달라지나

| | 로컬 앱 | 공개 데모 |
|---|---|---|
| 전시 목록 | 공간을 추적하며 늘어남 | 발표용 스냅숏으로 고정(아트맵 출처 제외) |
| 관심 공간 추가·학습·수리·확인, 일정 | 켜짐 | 꺼짐(403), 화면에서 메뉴 숨김 |
| 전시 지우기·확인·지역 지정, 색인 재작성 | 켜짐 | 꺼짐 |
| 별표·반응·취향 화면, 취향 요약 에이전트 | 켜짐 | 꺼짐(403), 메뉴 숨김. 큐레이터도 "취향으로 남길까요?"를 묻지 않음 |
| 큐레이터 질문 기록 | 한 사람 | 브라우저마다 따로(`X-EQA-Visitor` 헤더, 브라우저 localStorage) |
| 큐레이터 | 제한 없음 | 동시 20개, 한 브라우저 하루 10개, 전체 하루 1000개(비용 상한), 질문 500자 |

- **방문자별 질문 기록**: 처음 질문할 때 스냅숏 DB를 복사해 `/data/visitors/<id>/app.db`를 만든다(약 14MB).
  그 뒤 그 브라우저의 요청은 모두 이 사본을 쓴다. 사본은 최대 400개까지 두고, 가장 오래 안 쓴 것부터 지운다.
- **동시 20개**: 발표 중 청중 약 20명이 3분 안에 1~2개씩 묻는 상황을 기준으로 했다(사용자 결정, 2026-12-03).
  질문마다 큐레이터 MCP 서버를 따로 띄우면 임베딩 모델(torch + e5)이 질문마다 새로 올라가 약 1GB씩 든다.
  그래서 컨테이너 안에서 큐레이터 MCP 서버 하나를 루프백 HTTP(127.0.0.1:8766, 밖에 열지 않음)로 띄우고,
  질문마다 뜨는 Hermes 워커가 모두 여기에 붙게 했다(`python -m eqa.curator_server --http 8766`, `EQA_CURATOR_MCP_URL`).
- **쿠키를 쓰지 않는 이유**: Codespaces 포트 프록시는 앱이 보낸 쿠키를 자기 쿠키 안에 모아 두었다가
  다른 접속자의 요청에도 붙여 보냈다(2026-12-04 확인: 방문자 20명 시험에서 모두 남의 질문 기록을 읽음).
  그래서 방문자 id는 응답 헤더로 받아 localStorage에 두고, 요청마다 `X-EQA-Visitor` 헤더로 보낸다. 서버는 쿠키를 보지 않는다.
- **같은 와이파이**: 발표장 청중은 공인 IP 하나를 함께 쓸 수 있다. 그래서 한도는 브라우저(방문자 id) 단위로 건다.
  IP 단위 한도(하루 200개)는 id를 버려 가며 퍼붓는 기계 하나를 막는 느슨한 장치일 뿐이다.
- **역할 경계는 그대로다**: 큐레이터는 읽기 전용 `curator` MCP 서버로 공유 스냅숏만 읽는다.
  가드레일 세 겹(`backend/eqa/guard.py`)과 인용 검사도 그대로다. 입력 레일에 막힌 질문은 에이전트를 띄우지 않으므로 횟수에서 빠진다.
- **긴급 정지**: `EQA_CURATOR_OFF=1`로 다시 띄우면 새 질문만 막힌다. 목록과 지도는 계속 볼 수 있다.

코드: `backend/eqa/public.py`(미들웨어·제한), `backend/eqa/config.py`(`VISITOR_DB`), `backend/tests/test_public.py`.

## 위험과 대응

- **아트맵 약관**(무단 복제·배포 금지): `scripts/make_public_snapshot.py`가 art-map.co.kr에 링크된 전시를 모두 뺀다.
  다른 출처와 합쳐진 전시도 소개문이나 포스터가 어디서 왔는지 가릴 수 없어서 함께 뺀다(2026-12-03 기준 18건과 삭제된 2건, 466건 남음).
  아트맵 공간과 링크도 지우고, 이미지에는 `skills/`를 넣지 않는다.
- **API 키**: 이미지와 git에는 키가 없다. 서버의 `deploy/.env`에만 두고, 실행할 때 컨테이너 안의 파일(권한 600)로 옮긴다.
  데모에는 `DEPLOY_API_KEY`(모델)와 선택 사항인 `KAKAO_REST_API_KEY`(장소 질문)만 넘긴다. `OPENROUTER_API_KEY_B`(Jev)는 넘기지 않는다.
- **비용·지연**: 질문 하나에 입력 약 2.3만·출력 약 0.3만 토큰, 60~90초가 든다. deploy.com은 커스텀 제공자라서 Hermes가 비용을 0으로 적는다.
  그래서 상한은 질문 수로 건다. 하루 비용 상한은 300 × 질문당 비용이다.
- **몰림**: 동시 20개를 넘으면 "1~2분 뒤에" 안내(429)를 보낸다. 측정값은 아래 '부하 시험'에 있다.
- **스냅숏 텍스트**: 이미지 안에 다른 사이트에서 모은 전시 소개문과 포스터가 들어 있다. 그래서 공개 레지스트리에 올리지 않고, `deploy/data/`도 git에 넣지 않는다.
- **AI 고지**: 화면 상단에 큐레이터의 답은 AI가 쓴다는 문구와, 질문 기록이 이 브라우저에만 남는다는 문구를 띄운다(AI 기본법의 사전 고지).

## 부하 시험 (2026-12-03, 로컬 Docker, 8 CPU·7.5GB 할당)

`python scripts/load_test.py http://127.0.0.1:8790 20`: 서로 다른 브라우저 20개가 서로 다른 질문을 동시에 보냈다.

| | 질문 1개 | 질문 20개 동시 |
|---|---|---|
| 답이 돌아온 질문 | 1/1 | 20/20(인용 있음 18, 날짜 목록만 답한 2건은 인용 없음) |
| 응답 시간 | 28초 | 중앙값 56초, 가장 느린 것 77초 |
| 컨테이너 메모리 최고치 | 1.04GB(대기 0.85GB) | 4.35GB |
| CPU 최고치 | | 약 8코어(워커가 시작할 때 몰림) |

질문 하나가 더해질 때마다 늘어나는 메모리는 약 0.2GB다. 서버는 **8GB RAM이면 충분하다.** CPU는 4 vCPU면 워커 시작이 몰릴 때 응답이 더 느려질 수 있으니
**8 vCPU를 권한다.** 시험은 실제 모델을 불러서 질문 20개분 토큰을 썼다.

## 만들기

```powershell
# 1. 스냅숏 (로컬 data/는 읽기만 함)
.\.venv\Scripts\python.exe -X utf8 scripts\make_public_snapshot.py      # deploy\data\app.db, posters\

# 2. 이미지 (Hermes는 bf0203a…를 공식 install.sh로 설치하고 커밋을 확인함)
docker build -t eqa-demo .

# 3. 로컬에서 확인
Copy-Item deploy\.env.example deploy\.env    # 키를 채운다
docker run --rm --env-file deploy\.env -p 8765:8765 -v eqa-data:/data eqa-demo
```

## GitHub Codespaces에 올리기 (발표에 쓰는 방법)

결제 카드가 없어서 Fly.io 대신 고른 방법이다(사용자 결정, 2026-12-04). Codespaces는 GitHub 계정의 무료 사용량
(한 달 120 코어·시간)으로 4코어·16GB 머신을 띄운다(무료 계정이 고를 수 있는 가장 큰 머신). 3시간이면 12 코어·시간이다. 저장소의 `.devcontainer/`가 Docker를 넣은 머신을 고르고,
`deploy/codespace.sh`가 이미지를 만들어 띄운 뒤 8765 포트를 공개(Public)로 바꾼다. 주소는 `https://<Codespace 이름>-8765.app.github.dev`다.

```powershell
# 한 번만: gh에 Codespaces 권한 추가 (브라우저가 열림)
gh auth refresh -h github.com -s codespace

# Codespace 만들기 (브랜치는 이 배포 코드가 있는 것으로)
gh codespace create -R gyumin0405/EQA -b <브랜치> -m standardLinux32gb --idle-timeout 240m --retention-period 720h
$cs = (gh codespace list --json name -q '.[0].name')

# 스냅숏과 키는 git에 없으므로 따로 복사
gh codespace ssh -c $cs -- mkdir -p /workspaces/EQA/deploy/data
gh codespace cp -c $cs -r -e deploy/data/posters deploy/data/app.db remote:/workspaces/EQA/deploy/data/
gh codespace cp -c $cs -e deploy/.env remote:/workspaces/EQA/deploy/.env

# 빌드(처음 한 번 약 10분)와 시작, 공개 주소 출력
gh codespace ssh -c $cs -- bash /workspaces/EQA/deploy/codespace.sh
```

- 쓰지 않을 때는 `gh codespace stop -c $cs`로 멈춘다. 멈춘 동안에는 코어·시간이 줄지 않고 디스크만 쓴다.
  다시 켜면(`gh codespace ssh -c $cs -- bash /workspaces/EQA/deploy/codespace.sh`) **주소가 그대로**라서 슬라이드에 미리 넣을 수 있다. 이미지도 다시 만들지 않는다.
- Codespace 안에서는 포트를 공개로 바꾸지 못한다. 스크립트가 그렇게 알리면 PC에서 `gh codespace ports visibility 8765:public -c $cs`를 실행한다.
- 브라우저로 처음 열면 GitHub 안내 화면("You are about to access a development port…")이 한 번 나온다. **Continue**를 누르면 앱이 열리고, 그 브라우저에서는 다시 나오지 않는다. 발표 때 청중에게 미리 말해 둔다.
- 아무 조작이 없으면 `--idle-timeout`(최대 240분) 뒤에 멈춘다. 청중 접속은 조작으로 세지 않을 수 있으니, 발표 직전에 다시 켜고 터미널을 열어 둔다.
- 포트를 공개로 바꾸면 주소를 아는 사람은 누구나 로그인 없이 연다. 끝나면 멈추거나 `gh codespace delete -c $cs`로 지운다.
- Codespaces의 포워딩 프록시가 방문자 IP를 넘기지 않으면 모든 방문자가 한 주소로 보인다. 한도는 원래 브라우저 단위라 괜찮지만,
  그래서 `deploy/.env`에 `EQA_QUESTIONS_PER_ADDRESS`가 없으면 스크립트가 주소당 한도를 하루 1000개로 올린다.
- Codespaces는 개발용 서비스다. 상시 서비스가 아니라 시험과 발표 몇 시간에만 쓴다.
- 키(`deploy/.env`)는 Codespace 디스크에만 복사되고 git에는 들어가지 않는다.

## Fly.io에 올리기 (카드가 있을 때)

수업 가이드의 '간편 배포 서비스'에 해당한다. 저장소의 `fly.toml`대로 머신 하나(performance-4x, 8GB)와
`/data` 볼륨(10GB)을 쓰고, HTTPS는 Fly가 붙인다. 리전은 서울에서 가장 가까운 도쿄(nrt)다.

```powershell
# 한 번만: flyctl 설치, 로그인 (계정·카드 등록은 사용자가 직접)
iwr https://fly.io/install.ps1 -useb | iex
fly auth login

fly launch --no-deploy --copy-config            # fly.toml의 앱 이름이 이미 쓰이고 있으면 바꾼다
Get-Content deploy\.env | fly secrets import      # 키는 Fly 비밀값으로만 (파일·이미지에 남지 않음)
fly deploy                                        # deploy\data(스냅숏)가 빌드 맥락에 있어야 한다
```

- 주소는 `https://<앱 이름>.fly.dev`다.
- 비용(2026-12 기준): 머신 $0.1833/시간이므로 발표 전후 4일이면 약 $18, 2주면 약 $62다. 볼륨은 월 $2 미만이다.
- 발표가 끝나면 `fly scale count 0`(멈춤)이나 `fly apps destroy <앱 이름>`(삭제)으로 과금을 멈춘다.
- 긴급 정지: `fly secrets set EQA_CURATOR_OFF=1`(새 질문만 막고 다시 띄움).
- 이미지는 Fly의 비공개 레지스트리에만 올라간다.

## 서버에 올리기 (VM 한 대)

필요한 사양: 8 vCPU(최소 4), 8GB RAM, 디스크 30GB 이상(이미지 약 7GB, 방문자 사본 최대 약 6GB).

```bash
# 서버에서 (Docker와 compose 플러그인 설치 후)
git clone <repo> eqa && cd eqa
scp ...:deploy/data ./deploy/data          # 스냅숏은 git에 없으므로 따로 복사
cp deploy/.env.example deploy/.env && nano deploy/.env
EQA_DOMAIN=eqa.example.com docker compose -f deploy/docker-compose.yml up -d --build
```

- 도메인의 A 레코드를 서버 IP로 맞추면 Caddy가 HTTPS 인증서를 알아서 받는다.
  도메인이 없으면 `EQA_DOMAIN=<IP를 점 대신 대시로>.sslip.io`를 쓰면 된다.
- 방화벽은 80·443만 연다. 8765는 밖으로 열지 않는다.
- 스냅숏을 바꿨으면 이미지를 다시 빌드하고 `EQA_RESET_SNAPSHOT=1`로 한 번 띄운다. 이때 방문자 기록도 지워진다.

## 수업 가이드의 서버 선택지와 맞춰 보기

「AI 에이전트 공개 배포 가이드」(2026-11)에 나온 서버 유형 가운데 이 구조(방문자별 SQLite 파일 + 응답 뒤에도 60~90초 도는 하위 프로세스)에 맞는 것:

- **간편 배포 서비스(Fly.io, Railway, Render)**: Docker 이미지와 영구 볼륨을 붙일 수 있어서 위 구성을 그대로 올릴 수 있다. 인스턴스는 하나로 고정한다.
- **자동 확장형(Cloud Run 등)**: 인스턴스 최소·최대를 1로 두고 CPU를 상시 할당하면 동작한다. 다만 디스크가 휘발성이라 재배포할 때 방문자 기록이 사라지고, 상시 할당이면 VM보다 비싸다.
- **맞지 않는 것**: Vercel(서버리스라 긴 하위 프로세스를 띄울 수 없음), 에이전트 전용 클라우드(Bedrock AgentCore 등, Hermes를 그 런타임에 맞춰 다시 짜야 함).
