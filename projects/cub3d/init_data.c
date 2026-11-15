#include "cub3d.h"

void	ft_init_map_error(char **map, char *line, int row_idx)
{
	while (0 < row_idx)
		free(map[--row_idx]);
	free(map);
	ft_free_all();
	free(line);
	printf("[ERROR] map should be sequential.\n");
	exit(1);
}

void	ft_init_map(int fd, int row)
{
	char	**map;
	char	*line;
	int		row_idx;

	map = (char **)malloc(sizeof(char *) * (row + 1));
	line = ft_get_next_line(fd);
	row_idx = 0;
	while (line && !ft_is_map_format(line))
	{
		free(line);
		line = ft_get_next_line(fd);
	}
	while (line)
	{
		if (ft_is_map_format(line))
			map[row_idx++] = ft_strdup(line);
		else
			ft_init_map_error(map, line, row_idx);
		free(line);
		line = ft_get_next_line(fd);
	}
	map[row_idx] = NULL;
	ft_set_map(map);
}

void	ft_parse_line(char *line)
{
	char	**id_content;

	if (ft_is_emptyline(line))
	{
		free(line);
		return ;
	}
	id_content = ft_split(line, ' ');
	free(line);
	if (id_content[0] == NULL || id_content[1] == NULL)
	{
		ft_free_all();
		ft_free_vector(id_content);
		printf("[ERROR] Invalid element format.\n");
		exit(1);
	}
	else
		ft_set_element(id_content);
}

int	ft_count_row(int fd)
{
	int		row;
	char	*line;

	row = 0;
	line = ft_get_next_line(fd);
	while (line)
	{
		if (!ft_is_map_format(line))
			ft_parse_line(line);
		else
		{
			row++;
			free(line);
		}
		line = ft_get_next_line(fd);
	}
	return (row);
}

void	ft_init_data(char *map_path)
{
	int		fd;
	int		row;

	fd = ft_open(map_path);
	row = ft_count_row(fd);
	close(fd);
	ft_check_row_count(row);
	fd = ft_open(map_path);
	ft_init_map(fd, row);
	close(fd);
}
