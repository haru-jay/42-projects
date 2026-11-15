/* ************************************************************************** */
/*                                                                            */
/*                                                        :::      ::::::::   */
/*   action.c                                           :+:      :+:    :+:   */
/*                                                    +:+ +:+         +:+     */
/*                                                +#+#+#+#+#+   +#+           */
/*                                                                            */
/* ************************************************************************** */

#include "so_long.h"

int	key_press(int keyboard, t_image *img)
{
	if (keyboard == KEY_W || keyboard == KEY_S || \
		keyboard == KEY_A || keyboard == KEY_D)
	{
		ft_printf("Walk Count : %d\n", img->walk_cnt);
		ft_printf("Count %d\nGoal: %d\n", img->cnt, img->goal_cnt);
	}
	if (keyboard == KEY_W)
		key_act_w(img);
	else if (keyboard == KEY_S)
		key_act_s(img);
	else if (keyboard == KEY_A)
		key_act_a(img);
	else if (keyboard == KEY_D)
		key_act_d(img);
	else if (keyboard == KEY_ESC)
	{
		ft_printf("\nExit! Game Close..\n");
		image_free_all(img, 1);
	}
	return (0);
}

void	key_act_w(t_image *img)
{
	int	w;
	int	h;

	w = 0;
	h = 0;
	while (h++ < img->height)
		if (ft_strchr(img->map[h], 'P'))
			break ;
	while (w++ < img->width)
		if (img->map[h][w] == 'P')
			break ;
	if (img->map[h - 1][w] == 'C')
		img->cnt++;
	if (img->map[h - 1][w] == 'E' && img->cnt == img->goal_cnt)
		image_free_all(img, 0);
	if (h != 1 && img->map[h - 1][w] != '1' && img->map[h - 1][w] != 'E')
	{
		img->map[h][w] = '0';
		img->map[h - 1][w] = 'P';
		img->walk_cnt++;
		map_img(img);
	}
}

void	key_act_s(t_image *img)
{
	int	w;
	int	h;

	w = 0;
	h = 0;
	while (h++ < img->height)
		if (ft_strchr(img->map[h], 'P'))
			break ;
	while (w++ < img->width)
		if (img->map[h][w] == 'P')
			break ;
	if (img->map[h + 1][w] == 'C')
		img->cnt++;
	if (img->map[h + 1][w] == 'E' && img->cnt == img->goal_cnt)
		image_free_all(img, 0);
	if (h + 1 < img->height && img->map[h + 1][w] != '1' \
		&& img->map[h + 1][w] != 'E')
	{
		img->map[h][w] = '0';
		img->map[h + 1][w] = 'P';
		img->walk_cnt++;
		map_img(img);
	}
}

void	key_act_a(t_image *img)
{
	int	w;
	int	h;

	w = 0;
	h = 0;
	while (h++ < img->height)
		if (ft_strchr(img->map[h], 'P'))
			break ;
	while (w++ < img->width)
		if (img->map[h][w] == 'P')
			break ;
	if (img->map[h][w - 1] == 'C')
		img->cnt++;
	if (img->map[h][w - 1] == 'E' && img->cnt == img->goal_cnt)
		image_free_all(img, 0);
	if (w != 1 && img->map[h][w - 1] != '1' && img->map[h][w - 1] != 'E')
	{
		img->map[h][w] = '0';
		img->map[h][w - 1] = 'P';
		img->walk_cnt++;
		map_img(img);
	}
}

void	key_act_d(t_image *img)
{
	int	w;
	int	h;

	w = 0;
	h = 0;
	while (h++ < img->height)
		if (ft_strchr(img->map[h], 'P'))
			break ;
	while (w++ < img->width)
		if (img->map[h][w] == 'P')
			break ;
	if (img->map[h][w + 1] == 'C')
		img->cnt++;
	if (img->map[h][w + 1] == 'E' && img->cnt == img->goal_cnt)
		image_free_all(img, 0);
	if (w + 1 < img->width && img->map[h][w + 1] != '1' \
		&& img->map[h][w + 1] != 'E')
	{
		img->map[h][w] = '0';
		img->map[h][w + 1] = 'P';
		img->walk_cnt++;
		map_img(img);
	}
}
