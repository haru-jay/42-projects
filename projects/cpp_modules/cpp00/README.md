# C++ 00 — 클래스와 콘솔 입출력

[C++ 전체](../README.md) · [포트폴리오](../../../README.md)

## 주요 구현

PhoneBook.cpp는 8칸 연락처를 순환 인덱스로 갱신하고 ADD/SEARCH/EXIT를 분기한다. 스트림 입력 실패 시 clear와 ignore를 사용하는 경로가 있다.

- 소스 범위: `cpp00/ex00~ex02`
- 빌드: 각 exercise의 Makefile 사용. 원본의 양식용 루트 Makefile은 포함하지 않음

## 배운 점

콘솔 입력의 실패 상태와 객체 내부의 유효 데이터 범위를 함께 관리해야 한다. 입력 복구와 검색 인덱스 검증은 서로 다른 책임이다.

## 문제와 대응: 연락처 저장 공간이 가득 찬 뒤의 갱신

loc %= 8로 저장 위치를 순환한다. 목록에 실제로 들어 있는 수와 선택 가능한 검색 범위가 항상 일치하는지는 별도로 검증해야 한다.

## 실행

C++98을 사용하는 exercise별 빌드다. 아래는 projects/cpp_modules 폴더 기준이다.

```bash
cd cpp00/ex01
make
./PhoneBook
```

## 주요 입력 사례

입력 8개 초과·빈 입력·비숫자 검색·EOF.

## 코드 근거

- [cpp00/ex01/PhoneBook.cpp](ex01/PhoneBook.cpp)
- [cpp00/ex01/Makefile](ex01/Makefile)
