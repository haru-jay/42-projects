# C++ 03 — 상속 구조와 이름 충돌

[C++ 전체](../README.md) · [포트폴리오](../../../README.md)

## 주요 구현

ClapTrap에서 ScavTrap·FragTrap으로 확장하고, DiamondTrap은 FragTrap과 ScavTrap을 함께 상속한다. 자체 name, whoAmI, attack 인터페이스를 둔다.

- 소스 범위: `cpp03/ex00~ex03`
- 빌드: 각 exercise의 Makefile 사용. 원본의 양식용 루트 Makefile은 포함하지 않음

## 배운 점

상속 관계를 늘릴수록 어떤 부모의 상태와 동작을 사용하는지 명확히 해야 한다. 멤버 이름과 생성·복사·대입의 의미를 코드에서 구분하는 연습이다.

## 문제와 대응: 다중 상속에서 객체의 이름과 동작 출처 구분

DiamondTrap.hpp의 두 부모 클래스와 자체 name, attack 선언을 기준으로 호출 경로를 추적할 수 있다. 실제 생성 순서와 복사 결과는 예제 프로그램으로 재확인해야 한다.

## 실행

C++98을 사용하는 exercise별 빌드다. 아래는 projects/cpp_modules 폴더 기준이다.

```bash
cd cpp03/ex03
make
./diamondTrap
```

## 주요 입력 사례

생성·소멸 순서·복사/대입·부모별 attack 호출.

## 코드 근거

- [cpp03/ex03/DiamondTrap.hpp](ex03/DiamondTrap.hpp)
- [cpp03/ex03/Makefile](ex03/Makefile)
