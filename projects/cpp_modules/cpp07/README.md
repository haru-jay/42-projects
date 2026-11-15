# C++ 07 — 템플릿과 배열 소유권

[C++ 전체](../README.md) · [포트폴리오](../../../README.md)

## 주요 구현

whatever, iter, Array<T>를 구현했다. Array는 new T[n]()로 값을 초기화하고, 복사 시 요소를 복제하며, 첨자 범위를 벗어나면 out_of_range를 던진다.

- 소스 범위: `cpp07/ex00~ex02`
- 빌드: 각 exercise의 Makefile 사용. 원본의 양식용 루트 Makefile은 포함하지 않음

## 배운 점

타입이 바뀌어도 유지되는 계약과 타입별 생성·복사 비용을 구분한다. 배열 크기, 할당 수명, 접근 범위는 템플릿에서도 명시적으로 관리해야 한다.

## 문제와 대응: 배열 복사와 경계 접근

Array::operator=는 자기 대입을 검사하고 새 배열에 요소를 복사한다. operator[]는 i >= size를 검사한다. 기존 배열 해제 후 할당하는 순서의 예외 안전성 및 const 접근 인터페이스는 개선 후보다.

## 실행

C++98을 사용하는 exercise별 빌드다. 아래는 projects/cpp_modules 폴더 기준이다.

```bash
cd cpp07/ex02
make
./array
```

## 주요 입력 사례

빈 배열·크기 1·상한 인덱스·복사 독립성·자기 대입.

## 코드 근거

- [cpp07/ex02/Array.hpp](ex02/Array.hpp)
- [cpp07/ex02/Makefile](ex02/Makefile)
