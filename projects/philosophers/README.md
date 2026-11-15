# Philosophers — 잠금 순서와 종료 상태

pthread와 mutex로 철학자의 자원 획득·식사·휴식과 종료 감시를 구현한 시뮬레이션.

[전체 포트폴리오](../../README.md)

## 주요 구현

- 철학자마다 스레드를 생성하고 메인 흐름에서 생존 시간과 식사 완료를 감시한다.
- 짝수/홀수 ID에 따라 좌우 포크 ID 배치를 바꿔 획득 순서를 엇갈리게 한다.
- fork, 출력, 시간, 종료 상태를 각각의 mutex로 관리한다.
- spend_time은 짧게 대기하며 종료 상태를 다시 확인하고, 생성한 스레드는 join한다.

## 배운 점

1. 교착 상태 대응은 잠금 순서와 연결된다: philo_init의 홀짝 포크 배치가 fork_eat_action의 동일한 두 lock 호출에 서로 다른 획득 순서를 준다.

2. 공유 상태 보호는 변수별로 설명해야 한다: last_meal은 mutex_time, finished와 finished_eat은 mutex_finish로 접근한다.

3. 시간 대기는 정확한 예약 실행이 아니다: gettimeofday와 usleep 기반 관측은 스케줄링 영향을 받으므로 반복 조건을 함께 기록해야 한다.

## 문제와 대응

**여러 작업자가 두 자원을 공유하며 종료 조건도 관측해야 하는 상황**

홀짝별 포크 배치와 시작 지연을 사용하고, 완료/사망 감시 및 출력에 별도의 보호 규칙을 둔다. 잠금 순서와 종료 조건은 서로 다른 책임으로 관리한다.

## 실행 / 사용

인자는 철학자 수, 사망 제한 시간, 식사 시간, 수면 시간, 선택 식사 횟수다. 시간 단위는 ms다. Makefile의 컴파일·링크 옵션에 -pthread를 추가했다.

```bash
make
./philo 5 800 200 200 7
```

명령은 이 README가 있는 프로젝트 폴더에서 실행한다.

## 주요 입력과 동작

- **입력 사례:**
  - 1명·2명·홀수/짝수 인원
  - 식사 횟수 조건과 사망 종료
  - 반복 실행 및 가능한 환경에서 ThreadSanitizer

## 한계와 다음 개선

사망 검사에서 대상 ph[i]와 출력에 전달하는 ph 포인터가 일치하는지 추가 검증할 필요가 있다. 시작 지연을 기아 방지의 증명으로 설명하지 않는다.

## 코드 근거

- [philosopher/philo/init.c](init.c)
- [philosopher/philo/philo.c](philo.c)
- [philosopher/philo/time.c](time.c)
- [philosopher/philo/Makefile](Makefile)
