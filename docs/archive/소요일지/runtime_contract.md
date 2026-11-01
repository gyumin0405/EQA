# 공통 실행기와 비용 모듈 계약

구현: `exhibition/runtime.py`, `exhibition/budget.py`. 표준 라이브러리 기반이며 프레임워크·네트워크·API 키 로딩은 없다.

## 모델 어댑터

`maximum(messages, allowed_tools)`는 해당 요청의 모든 유료 서버 도구·이미지를 포함하는 보수적 비용 상한을 정수 micro-USD로 반환해야 한다. 알 수 없으면 예외로 차단한다. `complete(messages, allowed_tools, cancel_event)`는 async이고 `Response(message, actual_micro_usd)`를 반환한다. 실제 사용량이 없으면 None이며 예약 비용은 미확정 상태로 유지한다.

내부 메시지 형식은 `tool_calls: [{name, arguments}]` 또는 `result: {...}`다.
OpenRouter의 tool-call ID·messages·usage와 이 내부 계약 사이 변환은 어댑터가 수행한다.
전시 제안의 실제 관찰 근거 검사는 Scouter 도구가 담당한다.

어댑터는 fenced JSON을 정리해 파싱하고 JSON이 아닌 답변은
`output_format=unstructured_text`, `requires_structured_extraction=true`인 객체로 보존한다.
이 객체를 구조화된 전시 필드로 취급하거나 자동 후보 등록하면 안 된다.
URL 인용은 별도 `source_citations`로 보존한다. 서버 도구와 앱 도구 혼합의
일반 성능은 별도 실험 대상이다.

## 도구와 권한

`Tool.execute(arguments, cancel_event)`는 async, `validate(arguments)`는 부작용 없는 입력 검사다. `maximum=None`은 반드시 외부 과금 없는 로컬 도구만 의미한다. 유료 도구는 상한 함수와 Response를 반환해야 한다. 역할 권한을 만족하는 도구만 모델에게 제공하고 요청 batch 전체를 검증한 뒤 실행한다. 후보/추적 승인이나 예산 설정 도구는 모델에게 노출하지 않는다.

Watcher의 URL 범위, 전시 ID와 원문·억제 기록 검사 등 업무별 경계는 도구 구현 자체에서도 검사한다.
도구 이름 권한만으로 해당 경계를 보장하지 않는다. Scouter/Watcher는 실제 Store와 웹 작업 경로에
연결되어 있으며, 모델에게 후보 승인·추적 활성화 권한은 주지 않는다.

## 취소·실패·로그

 실행 단계·도구 호출 개수·wall-clock 상한을 강제하고 비동기 호출 도중 취소 이벤트를 감시한다. async 어댑터는 취소를 존중해야 하며 블로킹 라이브러리를 그대로 호출해서는 안 된다. 외부 요청 취소는 이미 발생한 과금을 취소하지 않는다. dispatch 후 실패·timeout은 예약 비용을 유지하며 자동 재시도하지 않는다. 예외: 실행 시 `model_timeout_retries`를 지정한 역할은 모델 요청 timeout(`model_request_timeout`)에 한해 같은 요청을 그 횟수만큼 다시 보낸다(현재 큐레이터만 1회, 2026-10-17 사용자 결정). 시간 초과된 요청의 예약은 미확정으로 남고 재전송은 따로 예약하며, 실행 전체 기한은 늘리지 않는다.

SQLite agent_runs에는 역할·상태·단계 수·제한된 오류 유형만 기록한다. 비밀이 섞일 수 있는 raw 예외·페이지·프롬프트는 로그하지 않는다. 원문 근거 저장은 별도 문서 저장 모듈의 책임이다. 프로세스 강제 종료 뒤 미확정 비용은 유지되지만 running 실행 상태 복구 UI는 아직 미구현이다.

## 비용과 승인

1 USD = 1,000,000 micro-USD, 부동소수 금액은 허용하지 않는다. SQLite BEGIN IMMEDIATE 안에서 공통 한도 검사와 예약을 수행한다. 요청 ID 중복 dispatch를 차단한다. 초기 예산은 전체 개발 기간 합산, 운영은 서울 시간 월요일 시작이다. 미확정 이전 주 호출도 현재 주 예산을 점유한다.

초기 미설정 상태는 0원 호출도 차단한다. 규민님은 2026-09-14 API key B 전체 $50 중 $25를 개발에 승인했다. 앱 개발 한도는 $25이며 키의 전체 잔액과 별개다. 실제 provider 과거 사용량·다른 앱 비용은 이 로컬 모듈에 자동 반영되지 않으므로 별도 확인해야 한다. 실제 비용이 상한을 넘으면 정산 사실은 기록하고 cap=0으로 후속 호출을 정지한다. provider 정산 누락을 조회/조정하는 실제 어댑터는 미구현이다.

신뢰된 CLI에서 `python -m exhibition.configure_budget --approve-development-25`로 승인 한도를 적용한다. 안정화 전환은 `--approve-weekly`로 0.99달러를 적용한다. 모드 변경은 기존 호출 이력을 지우지 않으며 같은 초기 모드 재설정도 사용량을 리셋하지 않는다. CLI는 비밀 파일을 읽지 않는다. 웹 화면의 한도·점유·잔여·미확정 비용 조회는 구현됐지만 역할별 우선순위 예산 배정과 주간 운영 실측은 남아 있다.

## 개정: 도구 오류 전달·첨부·요청 크기 기반 예약

도구 실패는 실행 중단이 아니라 데이터다. `Tool.execute`가 예외를 던지거나 `validate`가 거부하면 실행기는
해당 호출에 `{ok:false, error, detail}` 도구 메시지를 넣어 모델이 다른 경로를 고르게 한다. 검증에 실패한
batch는 어떤 호출도 실행하지 않으므로 부작용 없는 선검증 성질은 유지된다. 취소·시간 초과·예산 차단은
여전히 즉시 중단한다. 연속 실패 4회, 파싱 불가 모델 응답 2회에서 실행을 끝내며 자동 재시도는 없다.
업무 모듈은 여기에 더해 같은 인자 반복·누적 실패·이동/이미지 횟수 상한을 자체적으로 건다.

도구 결과의 `attachments`는 모델 콘텐츠 파트 목록이며 실행기가 도구 메시지에서 분리해 별도 user 메시지로
넣는다. 스크린샷·포스터 같은 제한된 이미지 입력 경로이고, 크기·치수·모달리티 검사는 과금 전에 이미지
모듈과 모델 어댑터가 수행한다.

`maximum`은 더 이상 공표 전체 context를 예약하지 않는다. 이미지 data URL을 제외한 직렬화 요청 문자 수의
3배(바이트 단위 최악 토큰화), 이미지당 고정 상한, 고정 여유를 더해 공표 context로 자른 값을 쓴다. 상한을
넘는 실제 정산은 여전히 사실대로 기록하고 cap=0으로 후속 호출을 정지한다.

`agent_runs.reason`에는 고정 식별자 목록에 있는 값만 저장하고 나머지는 예외 타입 이름으로 줄인다.
페이지 본문·프롬프트·비밀이 사유 문자열로 새지 않게 하기 위한 것이다.

## 2026-09-14 요청 시간 초과/취소 보완

실행기의 실제 전체 기한 초과는 RunDeadlineExceeded/deadline_exceeded, 모델 요청 timeout은 model_request_timeout으로 구분한다. timed_out 상태 계약은 유지한다. 처음 구현했을 때의 40초 제한은 현재값이 아니다. `OpenRouterModel`의 현재 요청 전체 제한은 텍스트 60초·이미지 포함 120초이며 취소 가능한 HTTPX async 요청을 사용하고 자동 재시도하지 않는다.

공유 budget DB의 api_request_diagnostics는 비용 원장 request_id와 run_id/step/elapsed_seconds/phase/outcome/제한된 generation_id만 보존한다. 프롬프트·본문·키·헤더를 넣지 않는다. 취소는 로컬 HTTP 자원을 닫지만 제공자 추론/과금 취소를 보장하지 않으며 dispatch 후 미확정 예약을 유지한다.

## 2026-10-17 큐레이터 모델 요청 timeout 1회 재전송

사용자 결정으로 큐레이터 실행에만 `Runtime.run(model_timeout_retries=1)`을 적용한다. 근거: 같은 날 일괄 질문 약 150요청 중 12건이 60초 응답 본문 대기에서 멈췄고, 완료된 요청은 최대 41초(출력 2,600토큰 상한도 약 100 tok/s로 25초)였다. 즉 긴 생성이 아니라 제공자 정지로 보았다. 재전송은 실행당 1회, 실행 전체 기한(180초) 안에서만 하며, 화면에는 '모델 응답이 늦어 같은 요청을 한 번 다시 보내는 중'을 보인다. Scouter·Watcher·Jev는 이전 계약(자동 재시도 없음)을 유지한다.
