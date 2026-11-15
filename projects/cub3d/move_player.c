#include "cub3d.h"

void	ft_press_w(void)
{
	t_player	*player;
	double		dx;
	double		dy;

	player = ft_player();
	dx = cos(player->angle) * player->speed;
	dy = sin(player->angle) * player->speed;
	if (ft_in_range(player->x + dx, player->y) && \
		ft_is_movable(player->x + dx, player->y))
		player->x += cos(player->angle) * player->speed;
	if (ft_in_range(player->x, player->y + dy) && \
		ft_is_movable(player->x, player->y + dy))
		player->y += sin(player->angle) * player->speed;
}

void	ft_press_a(void)
{
	t_player	*player;
	double		dx;
	double		dy;

	player = ft_player();
	dx = cos(player->angle - M_PI / 2) * player->speed;
	dy = sin(player->angle - M_PI / 2) * player->speed;
	if (ft_in_range(player->x + dx, player->y) && \
		ft_is_movable(player->x + dx, player->y))
		player->x += cos(player->angle - M_PI / 2) * player->speed;
	if (ft_in_range(player->x, player->y + dy) && \
		ft_is_movable(player->x, player->y + dy))
		player->y += sin(player->angle - M_PI / 2) * player->speed;
}

void	ft_press_s(void)
{
	t_player	*player;
	double		dx;
	double		dy;

	player = ft_player();
	dx = cos(player->angle - M_PI) * player->speed;
	dy = sin(player->angle - M_PI) * player->speed;
	if (ft_in_range(player->x + dx, player->y) && \
		ft_is_movable(player->x + dx, player->y))
		player->x += cos(player->angle - M_PI) * player->speed;
	if (ft_in_range(player->x, player->y + dy) && \
		ft_is_movable(player->x, player->y + dy))
		player->y += sin(player->angle - M_PI) * player->speed;
}

void	ft_press_d(void)
{
	t_player	*player;
	double		dx;
	double		dy;

	player = ft_player();
	dx = cos(player->angle + M_PI / 2) * player->speed;
	dy = sin(player->angle + M_PI / 2) * player->speed;
	if (ft_in_range(player->x + dx, player->y) && \
		ft_is_movable(player->x + dx, player->y))
		player->x += cos(player->angle + M_PI / 2) * player->speed;
	if (ft_in_range(player->x, player->y + dy) && \
		ft_is_movable(player->x, player->y + dy))
		player->y += sin(player->angle + M_PI / 2) * player->speed;
}
