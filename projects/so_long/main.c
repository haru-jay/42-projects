/* ************************************************************************** */
/*                                                                            */
/*                                                        :::      ::::::::   */
/*   main.c                                             :+:      :+:    :+:   */
/*                                                    +:+ +:+         +:+     */
/*                                                +#+#+#+#+#+   +#+           */
/*                                                                            */
/* ************************************************************************** */

#include "so_long.h"

void	str_check(t_image *img, int fd)
{
	int	len;

	len = ft_strlen(img->map_line);
	if (len % (img->width + 1) != 0 || img->width < 5)
	{
		ft_printf("error\n");
		free(img->map_line);
		close(fd);
		exit(1);
	}
	if (img->width == img->height || img->p != 1 || img->e != 1 \
	|| img->goal_cnt == 0 || img->width > 25 || img->height > 19)
	{
		ft_printf("Map Error!\nwidth Max : 25!\nheight Max : 20!\n");
		ft_printf("player & goal : 1 & collection Min : 1\n");
		free(img->map_line);
		close(fd);
		exit(1);
	}
}

void	def_win(t_image *img)
{
	if (img->win_ptr == NULL)
	{
		write(1, "Error!\n", 7);
		free(img->mlx_ptr);
		free_str(img->map);
		exit(1);
	}
}

void	map_name(int argc, char **argv)
{
	int	len;

	len = 0;
	if (argc != 2 || argv[1] == NULL)
	{
		ft_printf("Map is missing.\n");
		exit(1);
	}
	len = ft_strlen(argv[1]);
	if (len <= 4)
	{
		ft_printf("Map title is wrong.\n");
		exit(1);
	}
	if (ft_strncmp(argv[1] + len - 4, ".ber", 4) != 0)
	{
		ft_printf("Map title is wrong.\n");
		exit(1);
	}
}

int	main(int argc, char **argv)
{
	t_image	img;
	t_dfs	df;

	map_name(argc, argv);
	img = (t_image){0};
	df = (t_dfs){0};
	map_read(argv[1], &img, &df);
	img.mlx_ptr = mlx_init();
	if (img.mlx_ptr == NULL)
	{
		write(1, "Error!\n", 7);
		free_str(img.map);
		exit(1);
	}
	img.win_ptr = mlx_new_window(img.mlx_ptr, 800, 640, "so_long");
	def_win(&img);
	map_make(&img);
	mlx_hook(img.win_ptr, KEYPRESS, 1L << 0, &key_press, &img);
	mlx_hook(img.win_ptr, 17, 0, (void *)image_free_all, &img);
	mlx_hook(img.win_ptr, 25, 1L << 18, 0, &img);
	mlx_loop(img.mlx_ptr);
}
