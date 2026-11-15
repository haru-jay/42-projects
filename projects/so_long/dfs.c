/* ************************************************************************** */
/*                                                                            */
/*                                                        :::      ::::::::   */
/*   dfs.c                                              :+:      :+:    :+:   */
/*                                                    +:+ +:+         +:+     */
/*                                                +#+#+#+#+#+   +#+           */
/*                                                                            */
/* ************************************************************************** */

#include "so_long.h"

void	dfs(int x, int y, t_dfs *df, t_image *img)
{
	int	i;
	int	xx;
	int	yy;

	if (x == df->pos_e_x && y == df->pos_e_y)
		df->success_g++;
	else
	{
		i = -1;
		while (++i < 4)
		{
			xx = x + df->dx[i];
			yy = y + df->dy[i];
			if (xx < 0 || xx >= img->width || yy < 0 || \
				yy >= img->height || img->map[yy][xx] == '1')
				continue ;
			if ((img->map[yy][xx] == '0' && df->ch[yy][xx] == 0) || \
				(img->map[yy][xx] == 'C' && df->ch[yy][xx] == 0) || \
				(img->map[yy][xx] == 'E' && df->ch[yy][xx] == 0))
			{
				df->ch[yy][xx] = 1;
				dfs(xx, yy, df, img);
			}
		}
	}
}

void	pec_check(int fd, t_image *img, t_dfs *df)
{
	int		i;

	i = 0;
	while (img->map_line[i] != '\0')
	{
		if (img->map_line[i] == '\n')
			img->height++;
		else if (img->map_line[i] == 'C')
			img->goal_cnt++;
		else if (img->map_line[i] == 'P')
			img->p++;
		else if (img->map_line[i] == 'E')
			img->e++;
		else if (!(img->map_line[i] == '1' || img->map_line[i] == '0'))
		{
			ft_printf("Different word detected(10PEC\\n)\n");
			free(img->map_line);
			close(fd);
			exit(1);
		}
		i++;
	}
	str_check(img, fd);
	map_pos(fd, img, df);
	map_checker(img, df);
}

void	map_pos(int fd, t_image *img, t_dfs *df)
{
	int	i;
	int	j;

	i = 0;
	img->map = ft_split(img->map_line, '\n');
	free(img->map_line);
	close(fd);
	if (!img->map)
		error(img);
	while (img->map[i] != NULL)
	{
		j = 0;
		while (img->map[i][j] != '\0')
		{
			if (img->map[0][j] != '1')
				error(img);
			if (img->map[img->height - 1][j] != '1')
				error(img);
			if (img->map[i][img->width - 1] != '1' || img->map[i][0] != '1')
				error(img);
			map_pos2(img, df, i, j);
			j++;
		}
		i++;
	}
}

void	map_pos2(t_image *img, t_dfs *df, int i, int j)
{
	if (img->map[i][j] == 'P')
	{
		df->pos_p_x = j;
		df->pos_p_y = i;
	}
	if (img->map[i][j] == 'E')
	{
		df->pos_e_x = j;
		df->pos_e_y = i;
	}
	if (img->map[i][j] == 'C')
	{
		df->pos_c_x = j;
		df->pos_c_y = i;
		df->n++;
	}
}

void	check_c_map(t_image *img, t_dfs *df)
{
	int	i;
	int	j;

	i = 0;
	while (img->map[i] != NULL)
	{
		j = 0;
		while (img->map[i][j] != '\0')
		{
			if (img->map[i][j] == 'C' && df->ch[i][j] == 1)
				df->success_c++;
			j++;
		}
		i++;
	}
	i--;
	while (i >= 0)
	{
		free(df->ch[i]);
		i--;
	}
	free(df->ch);
	free(df->dx);
	free(df->dy);
}
