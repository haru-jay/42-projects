NAME = inception
COMPOSE = docker compose --env-file srcs/.env -f srcs/docker-compose.yml
DATA_DIR := $(CURDIR)/data
export DATA_DIR
SECRETS = secrets/db_user_password.txt secrets/db_root_password.txt \
          secrets/wp_admin_password.txt secrets/wp_user_password.txt

all: $(NAME)

init:
	sh tools/init-local.sh

preflight:
	@test -f srcs/.env || { echo 'Run make init, then edit srcs/.env.' >&2; exit 1; }
	@for file in $(SECRETS); do \
		test -s "$$file" || { echo "Missing or empty $$file; run make init." >&2; exit 1; }; \
	done

$(NAME): preflight
	mkdir -p "$(DATA_DIR)/mariadb" "$(DATA_DIR)/wordpress"
	$(COMPOSE) up -d --build

down:
	$(COMPOSE) down

ps:
	$(COMPOSE) ps

logs:
	$(COMPOSE) logs

config: preflight
	$(COMPOSE) config --quiet

clean: down

fclean: clean
	$(COMPOSE) down --rmi local

re:
	$(MAKE) down
	$(MAKE) all

.PHONY: all $(NAME) init preflight down ps logs config clean fclean re
