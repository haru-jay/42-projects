# C++ Modules 00–09 — 객체 수명에서 컨테이너 선택까지

C++98을 중심으로 클래스, 복사, 상속, 다형성, 예외, 템플릿과 STL을 단계적으로 구현한 연습 모음이다.

[전체 포트폴리오](../../README.md)

## 실제 포함된 범위

`cpp00`부터 `cpp09`까지 **10개 모듈, 37개 exercise**를 포함한다. 각 exercise 안에서 빌드한다. 

| 모듈 | 포함 범위 | 구현 주제 |
| --- | --- | --- |
| [cpp00](cpp00/README.md) | ex00~ex02 | 클래스와 콘솔 입출력 |
| [cpp01](cpp01/README.md) | ex00~ex06 | 객체 수명과 파일 처리 |
| [cpp02](cpp02/README.md) | ex00~ex03 | 고정소수점과 기하 판정 |
| [cpp03](cpp03/README.md) | ex00~ex03 | 상속 구조와 이름 충돌 |
| [cpp04](cpp04/README.md) | ex00~ex02 | 다형성과 깊은 복사 |
| [cpp05](cpp05/README.md) | ex00~ex03 | 예외와 객체 생성 분리 |
| [cpp06](cpp06/README.md) | ex00~ex02 | 표현과 타입 변환 |
| [cpp07](cpp07/README.md) | ex00~ex02 | 템플릿과 배열 소유권 |
| [cpp08](cpp08/README.md) | ex00~ex02 | STL 알고리즘과 반복자 |
| [cpp09](cpp09/README.md) | ex00~ex02 | 컨테이너를 사용하는 세 가지 문제 |

## 먼저 볼 코드

1. **객체의 복사 의미:** [cpp04/ex01/Dog.cpp](cpp04/ex01/Dog.cpp)의 Brain 깊은 복사.
2. **재사용 가능한 계약:** [cpp07/ex02/Array.hpp](cpp07/ex02/Array.hpp)의 소유 배열과 범위 확인.
3. **컨테이너별 연산:** [cpp09/ex00/BitcoinExchange.cpp](cpp09/ex00/BitcoinExchange.cpp)의 날짜 조회, [cpp09/ex01/RPN.cpp](cpp09/ex01/RPN.cpp)의 후위 표기식, [cpp09/ex02/PmergeMe.cpp](cpp09/ex02/PmergeMe.cpp)의 vector/list 정렬.

## 학습을 연결하는 관점

- C에서 수동으로 다루던 자원 수명을 C++의 생성·복사·대입·소멸과 연결했다.
- 클래스별 코드를 넘어 인터페이스, 생성 책임, 실패 조건을 분리하는 연습으로 확장했다.
- 템플릿과 STL에서는 자료형을 일반화하는 것과 실제 컨테이너 비용을 구분할 수 있다.

## CPP09의 설계 포인트

| 프로그램 | 현재 구현 | 설명할 판단 |
| --- | --- | --- |
| BitcoinExchange | 날짜 문자열을 키로 한 map, lower_bound 후 이전 날짜 선택 | 값이 정확히 있는 날과 없는 날의 조회 분리 |
| RPN | stack에 숫자를 쌓고 오른쪽·왼쪽 피연산자를 순서대로 꺼냄 | 뺄셈/나눗셈의 피연산자 순서, 마지막 스택 크기 |
| PmergeMe | vector/list, 쌍 분리, 재귀 정렬, Jacobsthal 순서 삽입 | 정렬 단계와 컨테이너 탐색·삽입 비용 |

PmergeMe는 컨테이너별 실행 시간을 출력한다. 현재 구현은 큰 값과 작은 값의 짝을 이용해 탐색 상한을 제한하지 않으므로 최적 비교 횟수를 보장하는 Ford–Johnson 구현과는 차이가 있다.

## 실행 예시

projects/cpp_modules 폴더 기준:

```bash
cd cpp09/ex01
make
./RPN "8 9 * 9 - 9 - 9 - 4 - 1 +"
```

위 수식의 계산 결과는 42다.

## 개선 방향

- 깊은 복사 이후 상태 독립성과 할당 실패 시 예외 안전성.
- Span의 극단적인 정수 차이와 RPN의 중간 계산 범위.
- PmergeMe의 정렬 정확성, 비교 횟수, 반복 측정.
- C++98 도구체인 호환성과 PmergeMe의 std::strtol 변경 후 정수 경계 입력.
