FROM alpine:3.23

RUN apk add --no-cache mariadb mariadb-client

RUN install -d -o mysql -g mysql /var/run/mysqld

COPY conf/my.cnf /etc/my.cnf.d/inception.cnf
COPY tools/init.sh /init.sh
RUN chmod +x /init.sh

EXPOSE 3306

ENTRYPOINT ["/init.sh"]