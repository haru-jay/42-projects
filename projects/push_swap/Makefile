NAME = push_swap
LIBFTDIR = ./libft
LIBFTFILE = libft.a
SRC = \
	push_swap.c \
	push_swap_util.c \
	ft_atol.c \
	ps_node_tool.c \
	push_swap_sort.c \
	push_swap_sort_util.c \
	push_swap_push.c \
	push_swap_rotate.c \
	push_swap_r_rotate.c \
	push_swap_swap.c \

CC = cc
CFLAGS = -Wall -Wextra -Werror

OBJ = $(SRC:.c=.o)
OBJECTS = $(OBJ)

%.o: %.c
	$(CC) $(CFLAGS) -c -o $@ $<

all:		$(NAME)

$(NAME):	$(OBJECTS)
			make -C $(LIBFTDIR)
			cp $(LIBFTDIR)/$(LIBFTFILE) $(NAME)
			$(CC) $(CFLAGS) -o $(NAME) $(OBJECTS) $(LIBFTDIR)/$(LIBFTFILE)

clean:
			make -C $(LIBFTDIR) clean
			$(RM) $(OBJECTS)

fclean:		clean
			make -C $(LIBFTDIR) fclean
			$(RM) $(NAME)

re:
	$(MAKE) fclean
	$(MAKE) all

.PHONY:		all clean fclean re
