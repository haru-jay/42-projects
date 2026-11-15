# 빌드와 실행 준비

Linux에서 프로젝트를 빌드하고 실행하기 위한 안내입니다.

## 환경

C/POSIX 프로젝트와 MiniLibX Linux를 사용하므로 Linux 환경을 기준으로 한다. Windows PowerShell에서 직접 빌드하는 구성은 아니다. 프로젝트 경로에는 공백이 없는 구성을 사용한다.

- C/C++: 컴파일러, GNU Make. C++ exercise는 각 Makefile의 C++98 옵션 사용.
- Minishell: GNU Readline 개발 헤더/라이브러리.
- cub3D / so_long: X11, Xext, BSD 개발 라이브러리, zlib 개발 파일과 그래픽 디스플레이. MiniLibX 자체 소스·라이선스는 포함.
- Inception: Linux Docker Engine, Docker Compose 플러그인, Make, OpenSSL.

Debian/Ubuntu 계열 개발 환경에서의 패키지 준비 예시:

```bash
sudo apt-get update
sudo apt-get install build-essential libreadline-dev libx11-dev libxext-dev libbsd-dev zlib1g-dev openssl
```

## 저장소 루트에서 빌드

```bash
make             # 사용 가능한 타깃 안내
make cli         # Libft, ft_printf, GNL 데모, push_swap, Minitalk, Philo, Minishell
make cpp         # C++00–09의 37개 exercise
make graphics    # cub3D, so_long
make minishell   # 개별 C 프로젝트도 지정 가능
make all         # 위 C/C++ 묶음 전체 (Inception 제외)
make clean       # C/C++ 산출물 정리
```

Libft와 ft_printf의 결과물은 실행 파일이 아닌 정적 라이브러리다. GNL에는 사용 예제 main을 포함했다. 각 명령은 독립적인 예시이며 프로젝트별 실행은 아래처럼 해당 디렉터리를 기준으로 한다.

```bash
(cd projects/get_next_line && ./gnl README.md)
(cd projects/push_swap && ./push_swap 3 2 1)
(cd projects/philosophers && ./philo 5 800 200 200 3)
(cd projects/minishell && ./minishell)
(cd projects/cpp_modules/cpp09/ex01 && ./RPN "8 9 * 9 - 9 - 9 - 4 - 1 +")
```

Minitalk은 한 터미널에서 `projects/minitalk`으로 이동해 `./server`를 실행한다. 다른 터미널에서 같은 디렉터리로 이동해 `./client <서버가 출력한 PID> "hello"`를 실행한다.

## 그래픽 실행

```bash
(cd projects/cub3d && ./cub3D resources/sample.cub)
(cd projects/so_long && ./so_long map/test.ber)
```

맵·이미지를 상대 경로로 참조하므로 프로젝트 디렉터리에서 실행한다. MiniLibX의 configure는 Makefile에서 셸로 호출하므로 파일 복사 시 실행 권한이 보존되지 않은 경우도 처리한다. 그래픽 창에는 X11 디스플레이가 필요하다. Windows 네이티브 창이나 headless 실행을 제공하는 구성은 아니다.

## Inception

루트의 `make inception-init`과 `make inception`은 해당 프로젝트 Makefile을 호출한다. 상세 설정은 아래처럼 프로젝트 디렉터리에서 수행한다.

```bash
cd projects/inception
make init
# srcs/.env의 도메인, 사용자, 이메일을 편집한다.
# 해당 도메인이 Docker 호스트 IP를 가리키도록 hosts 항목을 추가한다.
make config
make
make ps
make logs
make down
```

예시 도메인은 portfolio.42.fr다. Docker가 같은 호스트에서 실행되면 hosts에 `127.0.0.1 portfolio.42.fr`를 사용하며, VM이면 VM의 주소로 바꾼다. 브라우저에서 `https://portfolio.42.fr`로 접속한다. 자체 서명 인증서를 사용한다.

make init은 예시 .env와 랜덤 비밀번호 파일 4개를 준비하며 기존 파일을 덮어쓰지 않는다. [비밀번호 안내](../projects/inception/secrets/README.md)를 참고한다. 

데이터 위치는 기본적으로 프로젝트 내부 data/mariadb와 data/wordpress다. Makefile이 절대 DATA_DIR을 Compose로 전달하므로 위 Make 타깃을 사용한다. clean/down/re는 데이터를 보존하며 fclean도 호스트 데이터를 삭제하지 않는다. 이미 같은 프로젝트 이름으로 생성한 Docker 볼륨이 있으면 기존 경로 바인딩과 자격정보를 먼저 확인한다.
