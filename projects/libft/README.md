# Libft — 할당과 정리를 함수 계약으로 다루기

문자·문자열·메모리 함수와 단일 연결 리스트 연산을 구현한 C 정적 라이브러리.

[전체 포트폴리오](../../README.md)

## 주요 구현

- 기본 함수와 bonus 리스트 함수를 분리하고 make bonus로 libft.a에 포함한다.
- ft_split은 단어 수 계산 → 개별 문자열 할당 → NULL 종단 배열 반환으로 구성된다.
- ft_lstmap은 변환된 content와 새 리스트 노드의 소유권을 구분해 실패 시 정리한다.

## 배운 점

1. 메모리 소유권: 반환된 문자열 배열은 요소와 배열 모두 호출자가 해제해야 한다. ft_split 내부 실패 경로는 free_all로 이미 만든 요소를 정리한다.

2. 합성 함수의 실패 처리: ft_lstmap은 새 노드 생성 실패 시 해당 content에 del을 적용한 뒤 기존 결과 리스트를 해제한다.

3. 겹치는 메모리: ft_memmove는 주소 관계에 따라 앞/뒤 복사 방향을 나눈다. 복사 방향은 데이터 보존 조건과 연결된다.

## 문제와 대응

**여러 번 할당하는 함수의 중간 실패**

ft_split의 free_all과 ft_lstmap의 del(new_content)·ft_lstclear 호출을 통해 부분 생성된 결과를 회수하는 경로를 확인했다. 이는 실패 시점까지의 소유권을 추적하는 사례다.

## 실행 / 사용

출력물은 libft.a다. 실행 파일이 아니므로 사용할 프로그램의 헤더 경로와 링크 대상에 연결한다.

```bash
make
make bonus
```

명령은 이 README가 있는 프로젝트 폴더에서 실행한다.

## 주요 입력과 동작

- **입력 사례:**
  - 빈 문자열·연속 구분자·구분자가 없는 split 입력
  - 메모리 겹침 방향별 memmove 결과
  - 중간 할당 실패와 리스트 해제 경로

## 한계와 다음 개선

ft_split은 NULL 검사보다 먼저 ft_countword(str, c)를 호출한다. 따라서 NULL 입력까지 안전하게 처리한다고 설명하지 않는다. 입력 계약과 할당 실패 경로의 실행 검증을 보완할 수 있다.

## 코드 근거

- [libft/ft_split.c](ft_split.c)
- [libft/ft_lstmap_bonus.c](ft_lstmap_bonus.c)
- [libft/ft_memmove.c](ft_memmove.c)
- [libft/Makefile](Makefile)
