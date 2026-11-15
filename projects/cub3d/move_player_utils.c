#include "cub3d.h"

int	ft_is_movable(double ax, double ay)
{
	t_data	*data;
	char	c;

	data = ft_data();
	c = data->map[(int)floor(ay)][(int)floor(ax)];
	if (c == 'E' || c == 'W' || c == 'S' || c == 'N' || c == '0')
		return (1);
	else
		return (0);
}

int	ft_in_range(double ax, double ay)
{
	t_data	*data;

	data = ft_data();
	if (0 <= (int)floor(ay) && (int)floor(ay) < ft_strptrlen(data->map) && \
		0 <= (int)floor(ax) && (int)floor(ax) < \
		(int)ft_strlen(data->map[(int)floor(ay)]))
		return (1);
	else
		return (0);
}
