# Minishell — 문자열 해석에서 명령 실행까지

> C로 구현한 작은 셸. **본인 담당은 파싱과 실행 분기**이며, 입력을 실행 가능한 명령 단위로 바꾸고 builtin과 외부 프로그램의 실행 경로를 연결했다.

[전체 포트폴리오](../../README.md)

## 구현과 내 기여

| 항목 | 내용 |
| --- | --- |
| 언어 / 의존성 | C, POSIX 프로세스·FD API, GNU Readline, Libft |
| 본인 담당 | 파싱, 실행 분기 |
| 설명 범위 | 정규화·토큰 분류·파이프/리다이렉션 분기·builtin/외부 명령 dispatch |
| 팀 전체 기능 | 프롬프트·히스토리, 환경 변수, builtin, 파이프, 리다이렉션, 시그널 처리 코드 |

## 처리 구조

```text
Readline 입력
  → ft_normalization
      환경 변수 치환
      인용 구간 공백 보호 · 연산자 주변 공백 삽입
      문자열 분할 · 토큰 생성
  → ft_token_type / ft_token_quote_del
  → ft_pipe_order
      파이프 있음 → 좌우 토큰 분리 → ft_pipe
      파이프 없음 → ft_redir_order
  → ft_execute_cmd
      builtin → 해당 함수 호출
      외부 명령 → fork → argv/envp 구성 → execve
  → 종료 상태 수집 · 표준 FD 복구 · 토큰 정리
```

현재 구현은 토큰 연결 리스트와 재귀적인 파이프 분기를 사용한다. AST 기반 구조로 설명하지 않는다.

| 읽을 코드 | 역할 |
| --- | --- |
| [minishell/normalization.c](normalization.c) | 환경 변수 치환 이후 인용 구간과 연산자를 정규화 |
| [minishell/nomalization_utils.c](nomalization_utils.c) | 변수 이름 해석, 값 치환, `$?` 처리 |
| [minishell/token_utils2.c](token_utils2.c) | 토큰 생성·종류 지정·파이프 기준 분리 |
| [minishell/pasing_token.c](pasing_token.c) | 파싱 결과를 파이프/리다이렉션 실행 경로로 연결 |
| [minishell/minishell_execve.c](minishell_execve.c) | builtin dispatch, argv/envp 생성, PATH 검색, fork/execve |
| [minishell/redirection.c](redirection.c) / [minishell/redirection_utils.c](redirection_utils.c) | 파일 열기·파이프 연결·표준 FD 복구 |

## 배운 점

### 1. 문자열을 나누기 전에 문맥을 보존해야 한다

공백으로 바로 분할하면 `echo "hello world"`의 인자를 보존할 수 없다. `ft_normalization_trans_space`는 인용 구간의 공백을 값 31의 임시 문자로 보호하고, 연산자 주변에 공백을 넣은 뒤 분할한다. 변수 치환에서는 `ft_skip_quote`로 작은따옴표 구간을 건너뛴다.

이 구현에서 설명할 핵심은 **처리 순서가 의미를 바꾼다**는 점이다. 인용 상태를 별도 토큰 메타데이터로 보존하는 구조와 비교하면, 문자열을 직접 바꾸는 방식은 작게 시작하기 쉽지만 여러 변환 함수의 순서와 복원 규칙에 의존한다.

### 2. 파싱 결과는 실행기가 사용할 계약이 된다

`t_token`은 내용뿐 아니라 종류, 인덱스, 앞뒤 연결을 갖는다. `ft_pipe_order`는 파이프 토큰을 찾아 양쪽으로 나누고, 파이프가 없는 단위는 `ft_redir_order`로 넘긴다. 문자열 분석과 실행을 연결하려면 “어느 토큰이 명령이고 어느 토큰이 파일 경로인가”를 같은 규칙으로 해석해야 한다.

### 3. builtin과 외부 명령은 실행 문맥이 다르다

`ft_execute_cmd`는 `echo/cd/pwd/export/unset/env/exit`를 직접 분기하고, 나머지는 `ft_execve`로 보낸다. 외부 프로그램에는 연결 리스트의 환경 변수를 `char **envp`로 변환해 전달한다. `cd`처럼 셸 상태를 바꾸는 명령을 이해하려면 함수 구현과 함께 어느 프로세스에서 실행되는지도 봐야 한다.

현재 구현은 builtin을 별도 자식 프로세스로 격리하지 않는다. builtin의 실행 문맥과 셸 상태 변경의 관계가 중요한 설계 지점이다.

## 문제와 해결 방식: 인용 구간 보존과 실행 분기

| 단계 | 구현 내용 |
| --- | --- |
| 문제 | 인용 구간의 공백과 일반 공백, 연산자와 일반 인자를 구분해야 함 |
| 처리 | 변수 치환 → 인용 공백 보호 → 연산자 정규화 → 분할 → 토큰 분류 |
| 실행 연결 | 파이프 유무와 리다이렉션 유무를 나눈 뒤 builtin/외부 명령으로 dispatch |
| 근거 | 위 표의 정규화·토큰·파싱·실행 파일 |
| 입력 사례 | 빈 인자, 인용된 연산자, 확장 결과에 공백이 있는 경우를 기준 셸과 비교 |

## 빌드와 실행

Linux의 C 컴파일러, Make, Readline 개발 헤더/라이브러리가 필요하다. 작업 디렉터리는 이 저장소의 `projects/minishell/`이다.

Makefile은 실행 분기에 필요한 소스와 Libft 의존성을 함께 빌드한다.

현재 구성의 명령:

```bash
make
./minishell
```

입력 예시:

```sh
echo "hello world"
echo '$HOME'
echo "$HOME"
printf hello | wc -c
echo hello > result.txt
cat < result.txt
```

## 구현 정리와 개선 방향

- **빌드 구성:** 실행에 필요한 소스와 Libft 의존성 포함.
- **개선 방향:** 인용 문맥을 구조체로 보존하는 파서, 실행 단위별 FD 소유 관계 명시, 회귀 입력 모음.

문자열 처리부터 실행 흐름까지 연결한 경험을 담았으며, 전체 Bash 기능을 구현하는 프로젝트는 아니다.
