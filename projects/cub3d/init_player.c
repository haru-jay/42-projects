#include "cub3d.h"

double	ft_get_angle(char c)
{
	if (c == 'E')
		return (0);
	else if (c == 'W')
		return (M_PI);
	else if (c == 'S')
		return (M_PI / 2);
	else
		return (M_PI / 2 * 3);
}

void	ft_init_player(void)
{
	t_player	*player;
	t_data		*data;
	int			row;
	int			col;

	player = ft_player();
	data = ft_data();
	row = 0;
	while (data->map[row])
	{
		col = 0;
		while (data->map[row][col])
		{
			if (ft_is_start(data->map[row][col]))
			{
				player->angle = ft_get_angle(data->map[row][col]);
				player->x = col + 0.5;
				player->y = row + 0.5;
			}
			col++;
		}
		row++;
	}
	player->fov = M_PI / 3;
	player->speed = 0.0083;
}
