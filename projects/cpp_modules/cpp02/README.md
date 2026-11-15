# C++ 02 — 고정소수점과 기하 판정

[C++ 전체](../README.md) · [포트폴리오](../../../README.md)

## 주요 구현

Fixed, Point, Vector를 사용한다. bsp.cpp는 삼각형 세 변과 대상 점에 대한 외적을 구하고 세 부호가 모두 같은지 판단한다.

- 소스 범위: `cpp02/ex00~ex03`
- 빌드: 각 exercise의 Makefile 사용. 원본의 양식용 루트 Makefile은 포함하지 않음

## 배운 점

수치 타입의 연산을 기하학적 의미와 연결한다. 외적 부호가 방향을 나타내며, 0을 제외하는 비교는 경계 포함 여부를 결정한다.

## 문제와 대응: 삼각형 내부와 경계의 구분

same_sign은 세 값이 모두 양수이거나 모두 음수일 때만 true를 반환한다. 외적이 0인 변 위의 점을 내부로 처리하지 않는 조건이 코드에 명시돼 있다.

## 실행

C++98을 사용하는 exercise별 빌드다. 아래는 projects/cpp_modules 폴더 기준이다.

```bash
cd cpp02/ex03
make
./BSP
```

## 주요 입력 사례

내부·외부·꼭짓점·변 위의 점·퇴화 삼각형.

## 코드 근거

- [cpp02/ex03/bsp.cpp](ex03/bsp.cpp)
- [cpp02/ex03/Makefile](ex03/Makefile)
