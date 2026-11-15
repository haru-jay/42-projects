NAME = so_long
LIBFTDIR	= ./libft
LIBFTFILE	= libft.a
MLXDIR = ./minilibx-linux
MLXFILE = libmlx_Linux.a
MLX = $(MLXDIR)/$(MLXFILE)

SRC = \
	action.c \
	dfs.c \
	map.c \
	so_long_utli.c \
	main.c

CC = cc
CFLAGS = -Wall -Wextra -Werror
LIC = -L$(MLXDIR) -lmlx -lXext -lX11

OBJ = $(SRC:.c=.o)
OBJECTS = $(OBJ)

%.o: %.c
	$(CC) $(CFLAGS) -c -o $@ $<

all:		$(NAME)

$(NAME):	$(OBJECTS) $(LIBFTDIR)/$(LIBFTFILE) $(MLX)
			$(CC) $(CFLAGS) -o $(NAME) $(OBJECTS) $(LIBFTDIR)/$(LIBFTFILE) $(MLX) $(LIC)

$(LIBFTDIR)/$(LIBFTFILE):
			$(MAKE) -C $(LIBFTDIR)

$(MLX): 
			$(MAKE) -C $(MLXDIR)

clean:
			$(MAKE) -C $(LIBFTDIR) clean
			$(MAKE) -C $(MLXDIR) clean
			$(RM) $(OBJ)

fclean:		clean
			$(MAKE) -C $(LIBFTDIR) fclean
			$(MAKE) -C $(MLXDIR) clean
			$(RM) $(NAME)

re:
	$(MAKE) fclean
	$(MAKE) all

.PHONY:		all clean fclean re
