FROM alpine:3.23

RUN apk add --no-cache nginx openssl gettext

COPY conf/nginx.conf /etc/nginx/http.d/default.conf.template
COPY tools/init.sh /init.sh
RUN chmod +x /init.sh

EXPOSE 443

ENTRYPOINT ["/init.sh"]