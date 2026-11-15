#include "cub3d.h"

void	ft_find_start(void)
{
	t_data	*data;
	char	**map;
	int		row;
	int		col;

	data = ft_data();
	map = data->map;
	row = 0;
	while (map[row])
	{
		col = 0;
		while (map[row][col])
		{
			if (ft_is_start(map[row][col]))
				ft_init_start(row, col);
			col++;
		}
		row++;
	}
	if (!data->start)
	{
		ft_free_all();
		printf("[ERROR] There is no start point\n");
		exit(1);
	}
}

void	ft_check_map_element(void)
{
	t_data	*data;
	char	**map;
	int		row;
	int		col;

	data = ft_data();
	map = data->map;
	row = 0;
	while (map[row])
	{
		col = 0;
		while (map[row][col])
		{
			if (!ft_is_map_element(map[row][col]))
			{
				ft_free_all();
				printf("[ERROR] Invalid map format\n");
				exit(1);
			}
			col++;
		}
		row++;
	}
}

int	ft_check_around(char **map, int row, int col)
{
	int	len;
	int	width;

	len = ft_strptrlen(map);
	width = ft_strlen(map[row]);
	if (row - 1 < 0 || map[row - 1][col] == ' ')
		return (1);
	if (row + 1 > len - 1 || map[row + 1][col] == ' ')
		return (1);
	if (col - 1 < 0 || map[row][col - 1] == ' ')
		return (1);
	if (col + 1 > width - 1 || map[row][col + 1] == ' ')
		return (1);
	return (0);
}

void	ft_check_map_close(void)
{
	t_data	*data;
	char	**map;
	int		row;
	int		col;

	data = ft_data();
	map = data->map;
	row = 0;
	while (map[row])
	{
		col = 0;
		while (map[row][col])
		{
			if (map[row][col] == '0' && ft_check_around(map, row, col))
			{
				ft_free_all();
				printf("[ERROR] Invalid map format\n");
				exit(1);
			}
			col++;
		}
		row++;
	}
}

void	ft_check_map(void)
{
	// t_data	*data;
	// char	**map;

	// data = ft_data();
	// map = data->map;
	ft_check_map_element();
	ft_find_start();
	ft_check_map_close();
}
