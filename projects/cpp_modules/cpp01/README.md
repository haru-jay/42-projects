# C++ 01 — 객체 수명과 파일 처리

[C++ 전체](../README.md) · [포트폴리오](../../../README.md)

## 주요 구현

Zombie 생성, 포인터/참조, Weapon 관계, 문자열 치환, Harl 분기 예제가 있다. ex04는 find → erase → insert 후 삽입 길이만큼 위치를 옮겨 다음 검색을 이어간다.

- 소스 범위: `cpp01/ex00~ex06`
- 빌드: 각 exercise의 Makefile 사용. 원본의 양식용 루트 Makefile은 포함하지 않음

## 배운 점

객체 수명 연습을 파일 스트림의 열기/닫기와 연결하고, 치환 후 위치를 갱신해 같은 영역을 반복 처리하지 않는 방법을 설명할 수 있다.

## 문제와 대응: 치환 문자열 안에 검색 문자열이 포함되는 경우

치환 후 pos에 s2.length()를 더해 삽입한 구간을 다시 검색하지 않도록 구성한다. 원본 파일의 마지막 개행 보존과 파일 열기 실패 처리는 별도 확인 대상이다.

## 실행

C++98을 사용하는 exercise별 빌드다. 아래는 projects/cpp_modules 폴더 기준이다.

```bash
cd cpp01/ex04
make
./Sed input.txt old new
```

input.txt는 별도로 준비할 입력 파일이며 결과는 input.txt.replace로 생성한다.

## 주요 입력 사례

빈 검색어·반복 패턴·치환문에 원문 포함·개행 없는 파일.

## 코드 근거

- [cpp01/ex04/main.cpp](ex04/main.cpp)
- [cpp01/ex04/Makefile](ex04/Makefile)
