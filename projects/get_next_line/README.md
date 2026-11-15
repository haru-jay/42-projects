# get_next_line — 호출 사이에 남는 읽기 상태

파일 디스크립터에서 읽은 데이터를 누적하고 개행 단위로 반환하는 함수.

[전체 포트폴리오](../../README.md)

## 주요 구현

- 정적 포인터 backup 하나로 호출 사이 잔여 데이터를 보관한다.
- ft_get_read_file은 read 결과를 결합하고 개행을 발견하면 읽기를 멈춘다.
- ft_get_line이 반환할 줄을 만들고 ft_get_backup이 남은 문자열을 새로 구성한다.
- BUFFER_SIZE의 기본값은 소스에서 1이며 컴파일 시 정의로 바꿀 수 있다.

## 배운 점

1. 호출 경계를 넘는 수명: 지역 읽기 버퍼, 반환 문자열, 다음 호출용 backup은 해제 책임과 수명이 다르다.

2. EOF와 데이터 유무: 개행이 없어도 마지막 데이터는 한 줄로 반환할 수 있도록 분리한다.

3. 복사 비용: 매 읽기마다 문자열을 새로 결합하므로 긴 줄과 작은 BUFFER_SIZE에서 복사 비용을 따로 측정해야 한다.

## 문제와 대응

**한 번에 읽은 데이터에서 반환할 줄과 잔여 데이터 분리**

줄 반환과 잔여 버퍼 갱신을 별도 함수로 나누고, 개행 뒤의 문자열을 다음 호출로 넘긴다. 구현은 단일 backup을 사용하므로 여러 FD의 교차 읽기를 독립적으로 보장하는 구조가 아니다.

## 실행 / 사용

원본은 함수 구현이다. 포트폴리오 사용 예제로 [examples/main.c](examples/main.c)와 Makefile을 추가해 파일 또는 표준 입력을 줄 단위로 읽어 출력하도록 했다. 원본 함수 로직은 변경하지 않았다. Makefile의 BUFFER_SIZE 기본값은 42다.

```bash
make
./gnl README.md
printf 'first\nsecond\n' | ./gnl
# 버퍼 크기를 바꾸려면 재빌드
make re BUFFER_SIZE=1
```

이 데모는 원본 API의 NULL 반환만으로 EOF와 읽기/할당 오류를 구분하지 못한다.

명령은 이 README가 있는 프로젝트 폴더에서 실행한다.

## 주요 입력과 동작

- **입력 사례:**
  - 빈 파일·개행만 있는 파일·마지막 개행이 없는 파일
  - BUFFER_SIZE 1과 42, 버퍼보다 긴 줄
  - 읽기 오류와 할당 실패 이후 상태

## 한계와 다음 개선

ft_get_line의 할당 실패 경로는 backup을 해제한 후 상위 함수가 ft_get_backup(backup)을 호출하는 흐름이므로 해당 실패 경로를 우선 점검해야 한다.

## 코드 근거

- [get_next_line/get_next_line.c](get_next_line.c)
- [get_next_line/get_next_line_utils.c](get_next_line_utils.c)
- [get_next_line/get_next_line.h](get_next_line.h)
