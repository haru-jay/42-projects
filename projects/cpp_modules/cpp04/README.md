# C++ 04 — 다형성과 깊은 복사

[C++ 전체](../README.md) · [포트폴리오](../../../README.md)

## 주요 구현

Animal/WrongAnimal 예제, Brain을 소유한 Dog/Cat, 추상 AAnimal을 단계적으로 구성한다. Dog의 대입은 new Brain(*rhs.brain)으로 별도 Brain을 만든다.

- 소스 범위: `cpp04/ex00~ex02`
- 빌드: 각 exercise의 Makefile 사용. 원본의 양식용 루트 Makefile은 포함하지 않음

## 배운 점

포인터의 값 복사와 소유 자원의 복사는 다르다. 복사한 객체의 상태가 독립적이어야 하는 경우 깊은 복사와 소멸 책임을 함께 설명해야 한다.

## 문제와 대응: 동적 자원을 소유한 객체 복사

Dog의 복사 생성자는 새 Brain을 준비하고 대입을 호출한다. 대입은 기존 Brain을 지운 뒤 복제한다. 깊은 복사 경로는 확인했지만 할당 실패까지 강한 예외 안전성을 갖는다고 주장하지 않는다.

## 실행

C++98을 사용하는 exercise별 빌드다. 아래는 projects/cpp_modules 폴더 기준이다.

```bash
cd cpp04/ex01
make
./ex01
```

## 주요 입력 사례

복사 후 독립 변경·자기 대입·기반 인터페이스 소멸·할당 실패.

## 코드 근거

- [cpp04/ex01/Dog.cpp](ex01/Dog.cpp)
- [cpp04/ex01/Makefile](ex01/Makefile)
