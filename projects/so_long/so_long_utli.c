/* ************************************************************************** */
/*                                                                            */
/*                                                        :::      ::::::::   */
/*   so_long_utli.c                                     :+:      :+:    :+:   */
/*                                                    +:+ +:+         +:+     */
/*                                                +#+#+#+#+#+   +#+           */
/*                                                                            */
/* ************************************************************************** */

#include "so_long.h"

void	free_str(char **str)
{
	int	i;

	i = 0;
	while (str[i])
	{
		free(str[i]);
		i++;
	}
	free(str);
}

void	image_free_all(t_image *img, int flag)
{
	if (flag == 0)
	{
		ft_printf("\n$$$$$$\\   $$$$$$\\   $$$$$$\\   $$\\       \n");
		ft_printf("$$  __$$\\ $$  __$$\\ $$  __$$\\ $$ |      \n");
		ft_printf("$$ /  \\__|$$ /  $$ |$$ /  $$ |$$ |      \n");
		ft_printf("$$ |$$$$\\ $$ |  $$ |$$$$$$$$ |$$ |      \n");
		ft_printf("$$ |\\_$$ |$$ |  $$ |$$  __$$ |$$ |      \n");
		ft_printf("$$ |  $$ |$$ |  $$ |$$ |  $$ |$$ |      \n");
		ft_printf("\\$$$$$$  | $$$$$$  |$$ |  $$ |$$$$$$$$\\ \n");
		ft_printf("\\______/  \\______/ \\__|  \\__|\\________|\n");
	}
	ft_printf("\nWindow close..\n");
	mlx_destroy_image(img->mlx_ptr, img->space_0);
	mlx_destroy_image(img->mlx_ptr, img->wall_1);
	mlx_destroy_image(img->mlx_ptr, img->chest_c);
	mlx_destroy_image(img->mlx_ptr, img->goal_e);
	mlx_destroy_image(img->mlx_ptr, img->player_p);
	mlx_destroy_window(img->mlx_ptr, img->win_ptr);
	mlx_destroy_display(img->mlx_ptr);
	free(img->mlx_ptr);
	free_str(img->map);
	exit(0);
}

void	error_int_array(t_image *img, t_dfs *df)
{
	ft_printf("\nMemory error\n");
	free(df->dx);
	free(df->dy);
	free_str(img->map);
	exit(1);
}

void	error(t_image *img)
{
	write(1, "Error!\n", 7);
	if (img->map)
		free_str(img->map);
	if (img->map_line)
		free(img->map_line);
	exit(1);
}

void	memory_calloc(t_image *img, t_dfs *df)
{
	int	i;

	i = 0;
	df->ch = (int **)ft_calloc(img->height, sizeof(int *));
	if (df->ch == NULL)
		error_int_array(img, df);
	while (i < img->height)
	{
		df->ch[i] = (int *)ft_calloc(img->width, sizeof(int));
		if (df->ch[i] == NULL)
		{
			while (i >= 0)
			{
				free(df->ch[i]);
				i--;
			}
			free(df->ch);
			error_int_array(img, df);
		}
		i++;
	}
}
