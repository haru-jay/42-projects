/* ************************************************************************** */
/*                                                                            */
/*                                                        :::      ::::::::   */
/*   so_long.h                                          :+:      :+:    :+:   */
/*                                                    +:+ +:+         +:+     */
/*                                                +#+#+#+#+#+   +#+           */
/*                                                                            */
/* ************************************************************************** */

#ifndef SO_LONG_H
# define SO_LONG_H

# include "./libft/libft.h"
# include "./minilibx-linux/mlx.h"
# include <stdio.h>
# include <stdlib.h>
# include <fcntl.h>
# include <unistd.h>

typedef struct s_image
{
	void	*img;
	void	*space_0;
	void	*wall_1;
	void	*chest_c;
	void	*goal_e;
	void	*player_p;
	int		img_w;
	int		img_h;
	void	*mlx_ptr;
	void	*win_ptr;
	int		h_m;
	int		w_m;
	int		width;
	int		height;
	char	**map;
	char	*map_line;
	char	*tmp_line;
	int		cnt;
	int		goal_cnt;
	int		walk_cnt;
	int		i;
	int		flag;
	int		e;
	int		c;
	int		p;
	int		wd_cnt;
}				t_image;

typedef struct s_dfs
{
	int	h;
	int	*dx;
	int	*dy;
	int	pos_p_x;
	int	pos_p_y;
	int	pos_c_x;
	int	pos_c_y;
	int	pos_e_x;
	int	pos_e_y;
	int	**ch;
	int	success_g;
	int	success_c;
	int	n;
}				t_dfs;

# define KEY_ESC		65307
# define KEY_W			119
# define KEY_A			97
# define KEY_S			115
# define KEY_D			100
# define KEYPRESS		2
# define KETRELEASE		3

//so_long_util.c
void	free_str(char **str);
void	image_free_all(t_image *img, int flag);
void	error_int_array(t_image *img, t_dfs *df);
void	error(t_image *img);
void	memory_calloc(t_image *img, t_dfs *df);

//map.c
void	map_make(t_image *img);
void	map_read(char *map, t_image *img, t_dfs *df);
void	map_checker(t_image *img, t_dfs *df);
void	map_img(t_image *img);
void	map_img2(int h, int w, t_image *i);

//main.c
void	str_check(t_image *img, int fd);
void	map_name(int argc, char **argv);
void	def_win(t_image *img);

//action.c
int		key_press(int keyboard, t_image *img);
void	key_act_w(t_image *img);
void	key_act_a(t_image *img);
void	key_act_s(t_image *img);
void	key_act_d(t_image *img);

//dfs.c
void	dfs(int x, int y, t_dfs *df, t_image *img);
void	pec_check(int fd, t_image *img, t_dfs *df);
void	map_pos(int fd, t_image *img, t_dfs *df);
void	map_pos2(t_image *img, t_dfs *df, int i, int j);
void	check_c_map(t_image *img, t_dfs *df);

#endif
