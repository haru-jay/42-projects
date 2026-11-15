NAME = philo

CC = cc
CFLAGS = -Wall -Wextra -Werror -g -pthread

SRC = \
		main.c \
		philo_error.c \
		philo.c \
		time.c \
		init.c

OBJ = $(SRC:.c=.o)
OBJECTS = $(OBJ)

%.o: %.c
	$(CC) $(CFLAGS) -c -o $@ $<

all:		$(NAME)

$(NAME):	$(OBJECTS)
			$(CC) $(CFLAGS) -o $(NAME) $(OBJECTS)

clean:
			$(RM) $(OBJECTS)

fclean:		clean
			$(RM) $(NAME)

re:
	$(MAKE) fclean
	$(MAKE) all

.PHONY:		all clean fclean re
