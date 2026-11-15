# C++ 05 — 예외와 객체 생성 분리

[C++ 전체](../README.md) · [포트폴리오](../../../README.md)

## 주요 구현

Bureaucrat, Form/AForm, 세 구체 Form과 Intern을 구성한다. Intern은 이름 배열과 생성 함수 포인터 배열을 대응시켜 AForm*를 반환한다.

- 소스 범위: `cpp05/ex00~ex03`
- 빌드: 각 exercise의 Makefile 사용. 원본의 양식용 루트 Makefile은 포함하지 않음

## 배운 점

호출자가 구체 클래스 선택 분기를 직접 갖지 않도록 객체 생성을 한 지점에 모을 수 있다. 반환 포인터의 소유자와 실패 반환값 처리도 API 계약이다.

## 문제와 대응: 이름으로 다른 Form 생성

Intern::makeForm은 입력 이름을 3개 후보와 비교하고 대응 생성 함수를 호출한다. 모르는 이름에는 오류 메시지와 NULL을 반환한다. 생성 실패와 사용 권한 실패는 다른 경로로 다룰 필요가 있다.

## 실행

C++98을 사용하는 exercise별 빌드다. 아래는 projects/cpp_modules 폴더 기준이다.

```bash
cd cpp05/ex03
make
./Intern
```

## 주요 입력 사례

알려진/모르는 Form 이름·경계 grade·서명/실행 조건.

## 코드 근거

- [cpp05/ex03/Intern.cpp](ex03/Intern.cpp)
- [cpp05/ex03/Makefile](ex03/Makefile)
