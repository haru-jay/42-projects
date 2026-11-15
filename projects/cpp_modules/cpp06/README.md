# C++ 06 — 표현과 타입 변환

[C++ 전체](../README.md) · [포트폴리오](../../../README.md)

## 주요 구현

ScalarConverter, Serializer, 런타임 타입 식별 예제가 있다. ScalarConverter는 문자·정수·실수 문법을 구분하고 변환 결과별 범위와 출력 가능성을 검사한다.

- 소스 범위: `cpp06/ex00~ex02`
- 빌드: 각 exercise의 Makefile 사용. 원본의 양식용 루트 Makefile은 포함하지 않음

## 배운 점

문자열이 숫자로 해석되는지, 목표 타입에 표현 가능한지, 문자로 출력 가능한지는 별개의 조건이다. nan/inf 같은 특수값도 일반 입력 경로와 나눠 처리한다.

## 문제와 대응: 숫자처럼 보이지만 목표 타입 범위를 벗어나는 입력

printInt와 printFloat는 타입 한계를 비교한 뒤 변환한다. 특수 표현은 printSpecial로 분리한다. 초기 strtol/strtod 변환의 오류·범위와 지수 표기 지원은 추가 검증 대상이다.

## 실행

C++98을 사용하는 exercise별 빌드다. 아래는 projects/cpp_modules 폴더 기준이다.

```bash
cd cpp06/ex00
make
./convert "42"
```

## 주요 입력 사례

0·음수·문자·nan/inf·타입 한계·잘못된 형식.

## 코드 근거

- [cpp06/ex00/ScalarConverter.cpp](ex00/ScalarConverter.cpp)
- [cpp06/ex00/Makefile](ex00/Makefile)
