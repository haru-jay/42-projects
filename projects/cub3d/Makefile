NAME = cub3D

CC = cc
CFLAGS = -Wall -Wextra -Werror -g
LIBFT_DIR = ./libft
LIBFT = $(LIBFT_DIR)/libft.a
MLXDIR = ./minilibx-linux
MLX = $(MLXDIR)/libmlx_Linux.a
LIC = -L$(MLXDIR) -lmlx -lXext -lX11 -lm

SRC = \
	main.c \
	check_map.c \
	check_map_utils.c \
	static_vals.c \
	str_utils.c \
	init_data.c \
	init_data2.c \
	init_data_utils.c \
	memory_utils.c \
	init_player.c \
	ctl_window.c \
	move_player.c \
	move_player_utils.c \
	move_camera.c \
	rendering.c \
	rendering_utils.c \
	ctl_key.c \
	pixel.c \

OBJS = $(SRC:.c=.o)

%.o: %.c
		$(CC) $(CFLAGS) -c -o $@ $<

all:		$(NAME) $(LIBFT) $(MLX)

$(MLX):
			$(MAKE) -C $(MLXDIR)

$(LIBFT):
			$(MAKE) -C $(LIBFT_DIR)

$(NAME):	$(OBJS) $(LIBFT) $(MLX)
			$(CC) $(CFLAGS) -o $(NAME) $(OBJS) $(LIBFT) $(MLX) $(LIC)

clean:
			$(RM) $(OBJS)
			$(MAKE) clean -C $(LIBFT_DIR)
			$(MAKE) clean -C $(MLXDIR)

fclean:		clean
			$(RM) $(NAME)
			$(MAKE) fclean -C $(LIBFT_DIR)

re:
	$(MAKE) fclean
	$(MAKE) all

.PHONY:		all clean fclean re
