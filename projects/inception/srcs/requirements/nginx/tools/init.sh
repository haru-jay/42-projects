#!/bin/sh
set -e

if [ ! -f /etc/ssl/certs/nginx.crt ]; then
    openssl req -x509 -newkey rsa:4096 \
        -keyout /etc/ssl/private/nginx.key \
        -out    /etc/ssl/certs/nginx.crt \
        -days 365 -nodes \
        -subj "/CN=${DOMAIN_NAME}"
fi

envsubst '$DOMAIN_NAME' < /etc/nginx/http.d/default.conf.template > /etc/nginx/http.d/default.conf

exec nginx -g 'daemon off;'