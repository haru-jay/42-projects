#!/bin/sh
set -e

WP_ADMIN_PASSWORD_FILE=$(cat /run/secrets/wp_admin_password)
DB_USER_PASSWORD_FILE=$(cat /run/secrets/db_user_password)
WP_USER_PASSWORD_FILE=$(cat /run/secrets/wp_user_password)

SITE_URL="https://${DOMAIN_NAME}"
DB_PORT=3306

attempt=0
until mysql -h mariadb -P ${DB_PORT} -u ${MYSQL_USER} -p${DB_USER_PASSWORD_FILE} ${MYSQL_DATABASE} -e "SELECT 1" > /dev/null 2>&1; do
    attempt=$((attempt + 1))
    if [ $attempt -ge 120 ]; then
        echo "mariadb unreachable after ${attempt} attempts" >&2
        exit 1
    fi
    sleep 1
done

if [ ! -f /var/www/html/wp-config.php ]; then
    wp core download --path=/var/www/html --allow-root

    wp config create \
        --path=/var/www/html \
        --dbname=${MYSQL_DATABASE} \
        --dbuser=${MYSQL_USER} \
        --dbpass=${DB_USER_PASSWORD_FILE} \
        --dbhost=mariadb:${DB_PORT} \
        --allow-root

    wp core install \
        --path=/var/www/html \
        --url=${SITE_URL} \
        --title="Inception" \
        --admin_user=${WP_ADMIN_USER} \
        --admin_password=${WP_ADMIN_PASSWORD_FILE} \
        --admin_email=${WP_ADMIN_EMAIL} \
        --skip-email \
        --allow-root

    wp user create \
        ${WP_USER} \
        ${WP_USER_EMAIL} \
        --path=/var/www/html \
        --role=author \
        --user_pass=${WP_USER_PASSWORD_FILE} \
        --allow-root
fi

wp config set DB_HOST mariadb:${DB_PORT} --path=/var/www/html --allow-root
wp config set WP_HOME "${SITE_URL}" --path=/var/www/html --allow-root
wp config set WP_SITEURL "${SITE_URL}" --path=/var/www/html --allow-root

chown -R nobody:nobody /var/www/html

exec php-fpm83 -F