# 로컬 비밀번호 준비

프로젝트 루트에서 `make init`을 실행하면 `srcs/.env.example`를 복사하고 비밀번호 파일 4개를 OpenSSL로 생성한다. 기존 파일은 덮어쓰지 않는다. 빈 비밀번호 파일이 있으면 오류를 출력하므로 올바른 값으로 직접 채워야 한다.

- db_user_password.txt
- db_root_password.txt
- wp_admin_password.txt
- wp_user_password.txt

실제 비밀번호는 저장소에 포함하지 않는다. 최상위 .gitignore에서 제외하며, 파일 접근 권한은 생성 시 umask 077로 제한한다.

기존 DB가 있으면 secrets 파일만 변경해도 DB 계정의 비밀번호가 바뀌지 않는다. 기존 자격정보를 유지하거나 DB 계정을 별도로 갱신해야 한다.
