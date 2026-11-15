#include "cub3d.h"

void	ft_press_left(void)
{
	t_player	*player;

	player = ft_player();
	player->angle -= M_PI * player->speed / 5;
}

void	ft_press_right(void)
{
	t_player	*player;

	player = ft_player();
	player->angle += M_PI * player->speed / 5;
}
