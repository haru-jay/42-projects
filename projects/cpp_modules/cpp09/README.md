# C++ 09 — 컨테이너를 사용하는 세 가지 문제

[C++ 전체](../README.md) · [포트폴리오](../../../README.md)

## 주요 구현

BitcoinExchange는 map과 lower_bound, RPN은 stack, PmergeMe는 vector/list로 같은 입력을 처리한다. PmergeMe는 쌍을 큰 값/작은 값으로 나누고 큰 값 재귀 정렬 뒤 Jacobsthal 기반 순서와 upper_bound 삽입을 사용한다.

- 소스 범위: `cpp09/ex00~ex02`
- 빌드: 각 exercise의 Makefile 사용. 원본의 양식용 루트 Makefile은 포함하지 않음

## 배운 점

날짜 조회는 정렬된 키, 후위 표기식은 피연산자 스택, 정렬 비교는 컨테이너별 탐색·삽입 비용에 맞춰 자료구조를 선택한다.

## 문제와 대응: 정렬 결과와 컨테이너 비용을 함께 비교

PmergeMe는 두 컨테이너의 실행 구간을 gettimeofday로 각각 측정하고 Before/After를 출력한다. 코드에는 작은 값과 원래 큰 값의 짝을 추적해 검색 상한을 제한하는 절차가 없으므로, 최적 비교 횟수를 보장하는 완전한 Ford–Johnson 구현으로 표현하지 않는다.

## 실행

C++98을 사용하는 exercise별 빌드다. 아래는 projects/cpp_modules 폴더 기준이다.

```bash
cd cpp09/ex02
make
./PmergeMe 9 3 7 1 5
```

PmergeMe의 gettimeofday는 POSIX 환경을 요구한다. 정수 파싱은 C++98의 std::strtol로 변경하고 errno/ERANGE와 INT_MAX 검사를 결합했다. 직접 사용하는 표준 헤더도 추가했다.

## 주요 입력 사례

0/음수/범위 초과·중복·홀수 개수·정렬/역순·동일 입력의 두 컨테이너 결과.

## 코드 근거

- [cpp09/ex02/PmergeMe.cpp](ex02/PmergeMe.cpp)
- [cpp09/ex02/Makefile](ex02/Makefile)
