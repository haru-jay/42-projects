#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
command -v openssl >/dev/null 2>&1 || {
    echo 'OpenSSL is required to generate local passwords.' >&2
    exit 1
}
umask 077
mkdir -p secrets
if [ ! -e srcs/.env ]; then
    (set -C; cat srcs/.env.example > srcs/.env)
fi
for name in db_user_password db_root_password wp_admin_password wp_user_password; do
    file="secrets/$name.txt"
    if [ -e "$file" ]; then
        test -s "$file" || { echo "Empty secret: $file; supply a valid value." >&2; exit 1; }
    else
        value=$(openssl rand -hex 24)
        (set -C; printf '%s\n' "$value" > "$file")
    fi
done
printf '%s\n' 'Local configuration is ready. Edit srcs/.env and configure your hosts entry before make.'
