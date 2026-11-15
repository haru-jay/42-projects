#include "cub3d.h"

int	ft_check_rgb_range(char **r_g_b)
{
	int	red;
	int	green;
	int	blue;

	red = ft_atoi(r_g_b[0]);
	green = ft_atoi(r_g_b[1]);
	blue = ft_atoi(r_g_b[2]);
	if (4 < ft_strlen(r_g_b[0]) || red < 0 || 255 < red || \
		4 < ft_strlen(r_g_b[1]) || green < 0 || 255 < green || \
		4 < ft_strlen(r_g_b[2]) || blue < 0 || 255 < blue)
		return (1);
	else
		return (0);
}

int	ft_open(char *map_path)
{
	t_data	*data;
	int		fd;

	data = ft_data();
	fd = open(map_path, O_RDONLY);
	if (fd == -1)
	{
		perror(map_path);
		exit(1);
	}
	data->fd = fd;
	return (fd);
}

void	ft_check_row_count(int row)
{
	if (row < 3)
	{
		ft_free_all();
		printf("[ERROR] Invalid map format.\n");
		exit(1);
	}
}

int	ft_is_emptyline(char *line)
{
	if (line == NULL)
		return (1);
	while (*line)
	{
		if (*line > 32 && *line < 127)
			return (0);
		line++;
	}
	return (1);
}

int	ft_is_map_format(char *line)
{
	char	c;

	c = line[0];
	if (c == 'E' || c == 'W' || c == 'S' || c == 'N' || c == 'F' || c == 'C')
		return (0);
	else if (ft_is_emptyline(line))
		return (0);
	else
		return (1);
}
