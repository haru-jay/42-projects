# C++ 08 — STL 알고리즘과 반복자

[C++ 전체](../README.md) · [포트폴리오](../../../README.md)

## 주요 구현

easyfind, Span, MutantStack을 구현했다. Span은 복사한 vector를 정렬해 차이를 계산하며, MutantStack은 기반 컨테이너의 정방향·역방향·const 반복자를 노출한다.

- 소스 범위: `cpp08/ex00~ex02`
- 빌드: 각 exercise의 Makefile 사용. 원본의 양식용 루트 Makefile은 포함하지 않음

## 배운 점

자료를 보관하는 방식과 탐색 인터페이스를 분리해 볼 수 있다. 같은 결과를 내더라도 원본을 변경하는지, 복사·정렬 비용이 있는지 설명해야 한다.

## 문제와 대응: 원본 순서를 유지하면서 수치 간격 계산

Span은 _number의 복사본을 정렬한다. shortestSpan은 adjacent_difference와 min_element를 사용한다. int 뺄셈 뒤 unsigned로 바꾸므로 극단값 간격의 오버플로는 별도 검증이 필요하다.

## 실행

C++98을 사용하는 exercise별 빌드다. 아래는 projects/cpp_modules 폴더 기준이다.

```bash
cd cpp08/ex01
make
./span
```

## 주요 입력 사례

요소 0/1개·용량 초과·중복값·INT_MIN/INT_MAX.

## 코드 근거

- [cpp08/ex01/Span.cpp](ex01/Span.cpp)
- [cpp08/ex01/Makefile](ex01/Makefile)
