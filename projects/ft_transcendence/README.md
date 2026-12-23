# ft_transcendence — Crewloom

[42 프로젝트 전체 보기](../../README.md)

Crewloom은 팀이 요구사항을 관리하고 코딩 에이전트의 변경을 검증한 뒤 리뷰를 거쳐 Git에 반영하는 개발 워크스페이스입니다. 4인 팀에서 초기 아이디어를 제안하고 **코어 엔진**을 개발했습니다.

이 폴더에는 제가 맡은 코어의 Python 소스, PostgreSQL 마이그레이션, 테스트, 실행 설정이 들어 있습니다. 웹 화면과 사용자 인증, 개발 세션 실행, 실제 Git 쓰기는 다른 서비스가 담당합니다.

## 코드에서 먼저 볼 부분

| 질문 | 핵심 구현 | 관련 테스트 |
| --- | --- | --- |
| AI가 어떤 버전의 문서를 근거로 답했는가? | [문서 버전과 검색](src/crewloom_core/db/rag.py), [작업별 문서 묶음](src/crewloom_core/db/packs.py) | [버전별 인용과 색인 지연](tests/integration/test_rag.py) |
| 승인된 코드를 지금도 병합할 수 있는가? | [리뷰와 승인 효력](src/crewloom_core/db/reviews.py), [검증 계획](src/crewloom_core/db/verification.py) | [요구사항 변경과 승인 이력](tests/integration/test_reviews.py) |
| Git 반영 직후 연결이 끊기면 어떻게 판단하는가? | [병합과 복구](src/crewloom_core/db/merges.py) | [결과 확인과 재시도](tests/integration/test_merge_operations.py) |

## 요구사항이 바뀌어도 리뷰 이력을 남기는 방법

검색 결과를 한 번에 10개씩 보여 주는 코드를 승인한 뒤 요구사항이 20개로 바뀌는 상황을 예로 들 수 있습니다. 승인을 지우면 당시의 결정 근거가 사라지고, 승인 여부만 보고 병합하면 이전 명세에 맞춘 코드가 반영될 수 있습니다.

그래서 코어에서 **과거의 리뷰 결정**, **현재 승인 효력**, **현재 병합 가능 여부**를 구분했습니다. [리뷰 조회 로직](src/crewloom_core/db/reviews.py)에서는 결정 이력을 보존한 채 필수 문서 버전과 정책, 검토 권한, 최신 검증 후보를 차례로 확인합니다.

| 바뀐 조건 | 다음 동작 |
| --- | --- |
| 필수 요구사항이 변경됨 | 과거 결정은 보존하고 새 명세에 맞게 검증 계획과 승인을 갱신 |
| 대상 브랜치에 다른 변경이 먼저 반영됨 | 새 후보를 재검증하고 승인 범위와 정책, 변경 경로와 의존성을 비교해 재승인 필요 여부 판단 |
| Git 쓰기 결과를 알 수 없음 | 이전 작업자의 쓰기 차단 여부와 실행 기록을 대조하고 후보 커밋이 실제 이력에 포함됐는지 확인 |

**배운 점**은 사람이 내린 결정과 시스템이 지금 실행할 수 있는 동작은 서로 다른 시점의 정보에 의존한다는 것입니다. 두 판단을 분리하니 과거에 승인한 이유와 지금 병합을 보류한 이유를 함께 설명할 수 있었습니다.

## 실행과 테스트

Python 3.14와 uv를 사용합니다. 저장소 루트에서 아래 명령을 실행하면 코어 의존성을 설치하고, 별도 데이터베이스 없이 단위 테스트와 API, 계약, Git 반영 결과 복구 규칙을 확인할 수 있습니다.

```bash
cd projects/ft_transcendence
uv sync --locked
uv run --locked pytest -q tests/unit tests/api tests/contracts tests/integration/test_merge_operations.py::test_recovery_needs_operation_bound_evidence
```

Python 3.14.10 환경에서 위 범위의 **테스트 66건이 통과**했습니다. 이 중 14건은 [리뷰 결정 전환](tests/unit/test_reviews.py)과 [Git 반영 결과 복구](tests/integration/test_merge_operations.py) 규칙을 각각 7가지 입력 조합으로 확인한 것입니다.

코어 API의 기동 상태는 다음과 같이 확인할 수 있습니다.

```bash
uv run --locked uvicorn crewloom_core.api:app --host 127.0.0.1 --port 8000
# 다른 터미널에서 실행
curl http://127.0.0.1:8000/healthz
```

전체 서비스 연동에는 PostgreSQL과 외부 실행 서비스가 필요합니다. 위 테스트 집계에는 실제 DB를 사용하는 통합 테스트와 웹 E2E 테스트가 포함되지 않습니다.

## 구성

- [API](src/crewloom_core/api/)에서 요청을 받고 [데이터 모델](src/crewloom_core/contracts/shared_schemas.py)로 입력과 응답을 정의합니다.
- [DB 계층](src/crewloom_core/db/)에서 작업 상태, 지식과 버전, 검증, 리뷰 및 병합 조건을 관리합니다.
- [백그라운드 워커](src/crewloom_core/worker/)에서 검색 색인과 분석 작업을 처리합니다.
- [팀 저작권 고지](LICENSE)를 이 폴더에 보존했습니다.
