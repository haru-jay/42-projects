NAME = gnl
CC = cc
CFLAGS = -Wall -Wextra -Werror
BUFFER_SIZE ?= 42
CPPFLAGS = -I. -D BUFFER_SIZE=$(BUFFER_SIZE)
SRC = get_next_line.c get_next_line_utils.c examples/main.c
OBJ = $(SRC:.c=.o)

all: $(NAME)

$(NAME): $(OBJ)
	$(CC) $(CFLAGS) $(OBJ) -o $@

%.o: %.c get_next_line.h
	$(CC) $(CPPFLAGS) $(CFLAGS) -c $< -o $@

clean:
	rm -f $(OBJ)

fclean: clean
	rm -f $(NAME)

re:
	$(MAKE) fclean
	$(MAKE) all

.PHONY: all clean fclean re
