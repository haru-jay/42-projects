FROM alpine:3.23

RUN apk add --no-cache \
    php83 \
    php83-fpm \
    php83-mysqli \
    php83-phar \
    php83-iconv \
    php83-mbstring \
    php83-tokenizer \
    php83-openssl \
    php83-curl \
    php83-xml \
    php83-dom \
    php83-simplexml \
    php83-xmlwriter \
    php83-gd \
    php83-exif \
    mariadb-client \
    curl

RUN curl -L -o /usr/local/bin/wp \
    https://raw.githubusercontent.com/wp-cli/builds/gh-pages/phar/wp-cli.phar && \
    chmod +x /usr/local/bin/wp && \
    ln -s /usr/bin/php83 /usr/local/bin/php

COPY conf/www.conf /etc/php83/php-fpm.d/www.conf
COPY conf/php.ini /etc/php83/conf.d/custom.ini
COPY tools/init.sh /init.sh
RUN chmod +x /init.sh

EXPOSE 9000

ENTRYPOINT ["/init.sh"]