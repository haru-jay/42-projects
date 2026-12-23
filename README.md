# 42 Projects

42경산에서 수행한 프로젝트의 소스와 실행 방법을 정리했습니다. Linux에서 테스트와 과제 평가를 받은 C/C++ 프로젝트부터 팀 개발 워크스페이스 Crewloom의 Python 코어 엔진까지, 구현 과정에서 내린 판단과 배운 점을 함께 담았습니다.

## 대표 프로젝트

### ft_transcendence — Crewloom 코어 엔진

**본인 담당은 초기 제품 구상과 코어 엔진 개발입니다.** 팀에서 검증한 코드와 실제로 병합할 코드가 달라지는 문제를 다뤘습니다. 요구사항과 검증 결과를 버전별로 연결하고, 리뷰 이력을 보존하면서 현재 승인 효력과 병합 가능 여부를 따로 판단합니다.

[프로젝트와 실행 방법](projects/ft_transcendence/) · [리뷰 로직](projects/ft_transcendence/src/crewloom_core/db/reviews.py) · [Git 반영 결과 복구](projects/ft_transcendence/src/crewloom_core/db/merges.py) · [테스트](projects/ft_transcendence/tests/)

### Minishell — 문자열을 명령 실행으로 연결

**본인 담당: 파싱과 실행 분기**

인용 구간과 환경 변수를 처리해 토큰을 구성하고, 파이프·리다이렉션 유무에 따라 실행 경로를 나눴습니다. builtin과 외부 명령을 구분해 문자열 분석 결과를 프로세스 실행으로 연결합니다.

- 문제: 공백·연산자·변수 치환을 처리하면서 인용 구간의 의미를 보존해야 합니다.
- 접근: 변수 치환 → 인용 구간 보호 → 토큰 분류 → 파이프·리다이렉션 분기 → 명령 실행.
- 배운 점: 파서와 실행기가 공유할 데이터 구조, builtin의 실행 문맥, 파일 디스크립터의 수명.

[구현과 코드 보기](projects/minishell/README.md)

### cub3D — 격자 맵을 1인칭 화면으로 투영

**본인 담당: 화면 출력 로직**

화면의 각 열에서 광선과 격자의 교차를 계산하고 가까운 벽을 선택합니다. 광선과 시선의 각도 차이를 이용해 거리를 보정한 뒤 방향별 텍스처를 프레임 버퍼에 그립니다.

- 문제: 광선 길이를 그대로 벽 높이에 적용하면 시야 가장자리의 거리 표현이 달라집니다.
- 접근: 교차점 탐색 → 시선 방향 거리 보정 → 벽 높이 계산 → 텍스처 좌표와 픽셀 출력.
- 배운 점: 기하 계산과 화면 좌표의 연결, 렌더링 단계의 분리, 이벤트 기반 프레임 갱신.

[구현과 코드 보기](projects/cub3d/README.md)

## 프로젝트 목록

| 프로젝트 | 기술·분야 | 주요 구현 |
| --- | --- | --- |
| [ft_transcendence](projects/ft_transcendence/) | Python · FastAPI · PostgreSQL | Crewloom 코어, 문서 버전, 검증 계획, 리뷰와 병합 복구 |
| [Minishell](projects/minishell/README.md) | C · POSIX · Readline | 파싱, 파이프·리다이렉션, builtin·외부 명령 실행 |
| [cub3D](projects/cub3d/README.md) | C · MiniLibX · 그래픽스 | 광선 교차, 거리 보정, 텍스처 렌더링 |
| [Inception](projects/inception/README.md) | Docker · Shell | NGINX·WordPress·MariaDB, 초기화와 데이터 볼륨 |
| [Libft](projects/libft/README.md) | C · 메모리 | 문자열·메모리 함수, 연결 리스트, 할당과 정리 |
| [ft_printf](projects/ft_printf/README.md) | C · 가변 인자 | 형식 지정자 분기와 출력 길이 누적 |
| [get_next_line](projects/get_next_line/README.md) | C · 파일 I/O | 호출 사이의 잔여 버퍼와 줄 단위 읽기 |
| [push_swap](projects/push_swap/README.md) | C · 알고리즘 | 순위 정규화, 작은 입력 분기, radix sort |
| [Minitalk](projects/minitalk/README.md) | C · 시그널 | 문자 비트 직렬화와 수신 상태 |
| [so_long](projects/so_long/README.md) | C · MiniLibX | 맵 파싱, DFS, 타일과 게임 상태 |
| [Philosophers](projects/philosophers/README.md) | C · pthread | 잠금 순서, 공유 상태, 종료 감시 |
| [C++ 00–09](projects/cpp_modules/README.md) | C++98 · STL | 10개 모듈·37개 exercise, 복사·상속·예외·템플릿·컨테이너 |

팀 프로젝트의 전체 기능과 본인 담당은 각 프로젝트 README에서 구분했습니다.

## 학습의 연결

| 주제 | 프로젝트에서 다룬 내용 |
| --- | --- |
| 자원 수명 | Libft의 할당·해제 → get_next_line의 호출 간 상태 → C++의 깊은 복사 |
| 실행과 상태 | Minishell의 토큰·프로세스 흐름 → Philosophers의 공유 상태·종료 조건 |
| 자료 표현 | push_swap의 순위 index → C++ 컨테이너별 탐색·삽입 비용 |
| 수학과 출력 | cub3D의 교차 거리 → 투영 높이 → 텍스처 픽셀 |
| 실행 환경 | Inception의 서비스 준비 대기 → 초기화 분기 → 데이터 보존 |

## 빌드와 실행

Crewloom 코어는 [프로젝트별 Python 실행 안내](projects/ft_transcendence/README.md)를 따릅니다. 아래 Make 타깃은 C/C++ 프로젝트용입니다.

[환경과 프로젝트별 실행 안내](docs/SETUP.md)를 먼저 확인하세요.

```bash
git clone https://github.com/haru-jay/42-projects.git
cd 42-projects
make             # 사용 가능한 타깃
make cli         # C 라이브러리와 터미널 프로그램
make cpp         # C++ 00–09
make graphics    # cub3D, so_long — X11 필요
```

Inception은 `make inception-init`으로 로컬 설정을 준비하고 설정값을 편집한 뒤 `make inception`으로 실행합니다.

```text
projects/     프로젝트 소스, 빌드 설정, 리소스, README
docs/         빌드와 실행 안내
Makefile      프로젝트별 빌드 진입점
THIRD_PARTY.md  외부 라이브러리와 리소스 안내
```

[외부 코드와 리소스](THIRD_PARTY.md)
