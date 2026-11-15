/* ************************************************************************** */
/*                                                                            */
/*                                                        :::      ::::::::   */
/*   map.c                                              :+:      :+:    :+:   */
/*                                                    +:+ +:+         +:+     */
/*                                                +#+#+#+#+#+   +#+           */
/*                                                                            */
/* ************************************************************************** */

#include "so_long.h"

void	map_checker(t_image *img, t_dfs *df)
{
	df->dx = (int *)malloc(4 * sizeof(int));
	df->dy = (int *)malloc(4 * sizeof(int));
	df->dx[0] = -1;
	df->dx[1] = 0;
	df->dx[2] = 1;
	df->dx[3] = 0;
	df->dy[0] = 0;
	df->dy[1] = 1;
	df->dy[2] = 0;
	df->dy[3] = -1;
	memory_calloc(img, df);
	df->ch[df->pos_p_y][df->pos_p_x] = 1;
	dfs(df->pos_p_x, df->pos_p_y, df, img);
	check_c_map(img, df);
	if (df->success_g == 0 || df->success_c == 0)
		error(img);
}

void	map_read(char *map, t_image *img, t_dfs *df)
{
	int		fd;
	char	*line;

	fd = open(map, O_RDONLY);
	if (fd <= 0)
		exit(1);
	line = get_next_line(fd);
	if (!line)
		exit(1);
	img->width = ft_strlen(line) - 1;
	img->map_line = line;
	while (line != NULL)
	{
		if (img->flag == 0)
		{
			line = get_next_line(fd);
			img->flag++;
		}
		img->tmp_line = ft_strjoin(img->map_line, line);
		free(img->map_line);
		img->map_line = img->tmp_line;
		free(line);
		line = get_next_line(fd);
	}
	pec_check(fd, img, df);
}

void	map_make(t_image *img)
{
	img->space_0 = mlx_xpm_file_to_image(img->mlx_ptr, \
	"./image/Grass.xpm", &img->img_w, &img->img_h);
	img->wall_1 = mlx_xpm_file_to_image(img->mlx_ptr, \
	"./image/Tree.xpm", &img->img_w, &img->img_h);
	img->chest_c = mlx_xpm_file_to_image(img->mlx_ptr, \
	"./image/Chest.xpm", &img->img_w, &img->img_h);
	img->goal_e = mlx_xpm_file_to_image(img->mlx_ptr, \
	"./image/House.xpm", &img->img_w, &img->img_h);
	img->player_p = mlx_xpm_file_to_image(img->mlx_ptr, \
	"./image/Player.xpm", &img->img_w, &img->img_h);
	img->w_m = (800 - (img->width * 32)) / 2;
	img->h_m = (640 - (img->height * 32)) / 2;
	map_img(img);
}

void	map_img(t_image *img)
{
	int	h;
	int	w;

	h = 0;
	w = 0;
	while (h < img->height)
	{
		w = 0;
		while (w < img->width)
		{
			map_img2(h, w, img);
			w++;
		}
		h++;
	}
}

void	map_img2(int h, int w, t_image *i)
{
	if (i->map[h][w] == '1')
		mlx_put_image_to_window(i->mlx_ptr, i->win_ptr, i->wall_1, \
								(w * 32) + i->w_m, (h * 32) + i->h_m);
	else if (i->map[h][w] == 'P')
		mlx_put_image_to_window(i->mlx_ptr, i->win_ptr, i->player_p, \
								(w * 32) + i->w_m, (h * 32) + i->h_m);
	else if (i->map[h][w] == 'C')
		mlx_put_image_to_window(i->mlx_ptr, i->win_ptr, i->chest_c, \
								(w * 32) + i->w_m, (h * 32) + i->h_m);
	else if (i->map[h][w] == 'E')
		mlx_put_image_to_window(i->mlx_ptr, i->win_ptr, i->goal_e, \
								(w * 32) + i->w_m, (h * 32) + i->h_m);
	else
		mlx_put_image_to_window(i->mlx_ptr, i->win_ptr, i->space_0, \
								(w * 32) + i->w_m, (h * 32) + i->h_m);
}
