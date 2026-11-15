# Inception — 서비스 기동과 데이터 수명을 분리한 컨테이너 구성

> NGINX, WordPress/PHP-FPM, MariaDB를 각각의 이미지와 컨테이너로 구성하고 Docker Compose로 연결한 프로젝트.

[전체 포트폴리오](../../README.md) · [포함한 코드와 설정](srcs/docker-compose.yml)

## 구현 범위

| 항목 | 구현 내용 |
| --- | --- |
| 구성 | 서비스 3개, 직접 작성한 Dockerfile과 시작 스크립트 |
| 기반 이미지 | alpine:3.23 |
| 진입점 | NGINX HTTPS 443, TLS 1.2 / 1.3 |
| 내부 연결 | NGINX → WordPress FastCGI 9000 → MariaDB 3306 |
| 저장소 | WordPress·MariaDB용 named volume, 호스트 디렉터리에 bind |
| 시작 제어 | 실제 DB 계정으로 SELECT 1을 시도한 뒤 WordPress 초기화 |
| 자격정보 전달 | Compose secrets 파일을 /run/secrets에서 읽음 |

## 구조

```text
브라우저
  │ HTTPS :443
  ▼
NGINX ── FastCGI :9000 ──▶ WordPress / PHP-FPM
  │                             │
  └──── WordPress 파일 볼륨 ────┘
                                │ DB :3306
                                ▼
                              MariaDB
                                │
                              DB 볼륨
```

Compose에서 호스트에 공개하는 포트는 NGINX의 443이다. 세 서비스는 `inception` bridge 네트워크에 연결되며 모두 `restart: unless-stopped`를 사용한다.

코드: [Compose](srcs/docker-compose.yml), [NGINX 설정](srcs/requirements/nginx/conf/nginx.conf).

## 배운 점

### 1. 컨테이너 시작 순서와 서비스 준비 상태를 구분한다

Compose의 `depends_on`으로 MariaDB를 먼저 시작하고, WordPress 시작 스크립트에서는 실제 애플리케이션 계정으로 DB 쿼리를 실행한다. 실패할 때마다 1초 대기하고 120번째 실패에서 로그를 남기고 종료한다.

이 조건은 단순 포트 개방보다 실제 접속 가능 상태에 가깝다. 반면 잘못된 비밀번호처럼 기다려도 해결되지 않는 원인까지 구분하지는 않는다. “최대 120초 안에 반드시 종료”라고 쓰지 않는다. 각 접속 시도의 소요 시간은 별도이기 때문이다.

근거: [WordPress init.sh](srcs/requirements/wordpress/tools/init.sh).

### 2. 최초 설치와 매번 적용할 설정을 나눈다

WordPress는 `wp-config.php`가 없을 때 다운로드·설정 생성·설치·사용자 생성을 수행한다. DB 주소와 사이트 URL은 설치 블록 밖에서 `wp config set`으로 매 기동 시 갱신한다. MariaDB는 `/var/lib/mysql/mysql` 디렉터리를 확인해 초기화 여부를 판단한다.

이 구조에서는 컨테이너를 다시 만드는 것과 저장된 콘텐츠를 없애는 것이 별개다. 다만 파일·디렉터리의 존재를 설치 완료 신호로 사용하므로, 중간에 끊긴 초기화까지 안전하게 복구된다는 보장은 추가 검증이 필요하다.

### 3. 프로세스 종료와 데이터 삭제의 경계를 명시한다

시작 스크립트의 마지막은 `exec nginx`, `exec php-fpm83`, `exec mysqld`로 실제 서비스를 실행한다. 종료되지 않는 대기 루프로 컨테이너를 유지하지 않는다.

원본 Makefile의 clean은 호스트 데이터까지 삭제했다. 포트폴리오 구성에서는 down/clean/re가 데이터를 보존하도록 변경했다. fclean도 컨테이너 정리 후 로컬 생성 이미지 정리를 요청할 뿐 데이터 디렉터리를 삭제하지 않는다. 컨테이너 수명과 데이터 수명을 분리한 구성이다.

## 문제와 해결 방식: DB 준비 전 WordPress 기동

| 단계 | 현재 구현 |
| --- | --- |
| 문제 | MariaDB 컨테이너가 시작돼도 초기화·계정·DB 준비가 끝났다고 볼 수 없음 |
| 처리 | 실제 계정과 DB로 SELECT 1 반복 |
| 성공 후 | 최초 설치 여부를 판단하고 WordPress를 구성 |
| 실패 후 | 횟수 제한을 넘으면 stderr 출력 후 exit 1 |
| 동작 구분 | 빈 볼륨 기동, 기존 볼륨 재기동, 인증 불일치 각각의 로그와 종료 상태 |

## 실행 준비와 명령

작업 디렉터리는 이 저장소의 `projects/inception/`이다. Docker Engine, `docker compose` 플러그인, Make가 있는 Linux VM을 기준으로 한다.

1. OpenSSL이 있는 환경에서 `make init`을 실행한다. 예시 환경과 랜덤 비밀번호 파일 4개를 만들며 기존 파일은 덮어쓰지 않는다.
2. `srcs/.env`의 도메인·사용자·이메일을 수정한다. 도메인의 hosts 항목이 Docker 호스트를 가리키게 한다. 인증서는 자체 서명이다.
3. 데이터는 이 프로젝트의 `data/mariadb`, `data/wordpress`에 저장한다. Linux 파일시스템의 공백 없는 경로를 권장한다. Makefile이 DATA_DIR을 Compose에 전달한다.
4. 다음 명령을 프로젝트 폴더에서 실행한다.

```bash
make init
# srcs/.env와 hosts 항목 수정 후
make config
make
make ps
make logs
make down
```

`make clean`, `make fclean`, `make re`는 데이터 디렉터리를 보존한다. 예전 볼륨을 같은 Compose 프로젝트 이름으로 이미 만든 환경에서는 기존 바인딩이 남을 수 있으므로 백업 후 경로를 확인한다. 기존 DB의 비밀번호는 secrets 파일만 변경해도 자동 갱신되지 않는다.

이 프로젝트 폴더에는 Dockerfile·Compose·시작 스크립트와 예시 환경 파일을 포함했다. 실제 비밀번호는 [secrets 안내](secrets/README.md)에 따라 로컬에서 생성한다.

## 구현 범위와 개선 방향

- **버전 고정의 한계:** 기반 Alpine 태그는 고정했지만, apk 패키지와 시작 시 다운로드하는 WordPress·WP-CLI의 모든 버전/해시까지 고정한 구성은 아니다.
- **추가 개선:** 준비 상태 진단 분리, 초기화 중단 복구, 설정값 검증, 재시작 검증 기록.
