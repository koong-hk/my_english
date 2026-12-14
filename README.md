# my_english

## 저장 및 API 사용량 수정 적용

기존 앱이 사용하는 Supabase 프로젝트의 SQL Editor에서 `migrations/001_persistence_and_usage.sql`을 먼저 실행한 뒤 수정 코드를 배포합니다. SQL은 기존 학습 기록을 유지하며 재실행할 수 있습니다. 새 프로젝트는 `schema.sql`을 먼저 실행합니다.

- 기존 `SUPABASE_URL`, `SUPABASE_SECRET_KEY`, `OPENAI_API_KEY` 설정을 그대로 사용합니다.
- 번역 결과, 직접 작성한 답안, 문법 자료를 계정별로 클라우드에 저장합니다. 로그인 시 현재 서버에 남아 있는 SQLite 기록을 한 번 가져오며, 이미 클라우드에서 수정한 기록은 유지합니다. 이전 서버에서 이미 소실된 SQLite 데이터는 별도 백업이 필요합니다.
- 기본문제가 없는 날짜에도 답안을 저장합니다. 문제가 등록되면 같은 답안을 다시 제출하여 첨삭받을 수 있습니다.
- `DAILY_API_LIMIT` 기본값은 30회, `MONTHLY_API_BUDGET_USD` 기본값은 5달러이며 전체 계정과 일일 생성·첨삭에 공통 적용합니다. 기존 SQLite 사용량도 계정별 최초 연결 시 가져옵니다.
- API 요청 전에 예산을 예약하고 응답 토큰으로 추정 비용을 기록합니다. `API_RESERVATION_USD`의 기본 예약액은 0.05달러이며 입력 크기와 모델에 따라 늘어납니다. 예약액은 실제 청구액과 구분해야 합니다. 코드의 모델별 단가는 추정용이며 공급자 청구 내역과 대조해야 합니다.
- 10분 이상 중단된 작업은 과금 미확인 요청이 없으면 다시 처리합니다. 저장된 AI 응답이 있으면 재호출 없이 복구합니다. `pending` 또는 `uncertain` 사용량이 연결된 작업은 공급자 처리·과금 내역을 확인한 뒤 상태를 정정해야 합니다.
- Supabase 미설정 환경에서는 로컬 저장을 사용하며 화면에 저장 지속성 안내가 표시됩니다.

검증은 `pip install -r requirements.txt pytest pgserver` 후 `python -m pytest -q`로 실행합니다. 임시 PostgreSQL과 모의 API를 사용합니다.
