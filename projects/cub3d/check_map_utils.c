#include "cub3d.h"

int	ft_is_map_element(char c)
{
	if (c == '0' || c == '1' || c == ' ' \
			|| c == 'E' || c == 'W' || c == 'S' || c == 'N')
		return (1);
	else
		return (0);
}

int	ft_is_start(char c)
{
	if (c == 'E' || c == 'W' || c == 'S' || c == 'N')
		return (1);
	else
		return (0);
}

void	ft_init_start(int row, int col)
{
	t_data	*data;

	data = ft_data();
	if (data->start)
	{
		ft_free_all();
		printf("[ERROR] More than one start point.\n");
		exit(1);
	}
	data->start = (int *)malloc(sizeof(int) * 2);
	data->start[0] = row;
	data->start[1] = col;
}
