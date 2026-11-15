#include "cub3d.h"

void	ft_set_map(char **map)
{
	t_data	*data;

	data = ft_data();
	data->map = map;
}

void	ft_set_texture(char **id_content)
{
	t_data	*data;

	data = ft_data();
	if (ft_strcmp(id_content[0], "EA") == 0 && !(data->east.file_path))
		data->east.file_path = ft_strdup(id_content[1]);
	else if (ft_strcmp(id_content[0], "WE") == 0 && !(data->west.file_path))
		data->west.file_path = ft_strdup(id_content[1]);
	else if (ft_strcmp(id_content[0], "SO") == 0 && !(data->south.file_path))
		data->south.file_path = ft_strdup(id_content[1]);
	else if (ft_strcmp(id_content[0], "NO") == 0 && !(data->north.file_path))
		data->north.file_path = ft_strdup(id_content[1]);
	else
	{
		ft_free_all();
		ft_free_vector(id_content);
		printf("[ERROR] Invalid format.\n");
		exit(1);
	}
	ft_free_vector(id_content);
}

int	ft_rgb_cal(char **id_content)
{
	char	**r_g_b;
	int		rgb;

	r_g_b = ft_split(id_content[1], ',');
	if (r_g_b[0] == NULL || r_g_b[1] == NULL || r_g_b[2] == NULL || \
			ft_check_rgb_range(r_g_b))
	{
		ft_free_all();
		ft_free_vector(id_content);
		ft_free_vector(r_g_b);
		printf("[ERROR] Invalid content format.\n");
		exit(1);
	}
	rgb = (ft_atoi(r_g_b[0]) & 0xFF) << 16;
	rgb += (ft_atoi(r_g_b[1]) & 0xFF) << 8;
	rgb += (ft_atoi(r_g_b[2]) & 0xFF);
	ft_free_vector(r_g_b);
	return (rgb);
}

void	ft_set_floor_ceil(char **id_content)
{
	t_data	*data;
	int		rgb;

	data = ft_data();
	rgb = ft_rgb_cal(id_content);
	if (ft_strcmp(id_content[0], "F") == 0 && !(data->floor.rgb))
		data->floor.rgb = rgb;
	else if (ft_strcmp(id_content[0], "C") == 0 && !(data->ceil.rgb))
		data->ceil.rgb = rgb;
	else
	{
		ft_free_all();
		ft_free_vector(id_content);
		printf("[ERROR] Invalid format.\n");
		exit(1);
	}
	ft_free_vector(id_content);
}

void	ft_set_element(char **id_content)
{
	int	fd;

	fd = open(id_content[1], O_RDWR);
	if (fd != -1)
	{
		close(fd);
		ft_set_texture(id_content);
	}
	else if (ft_strchr(id_content[1], ','))
		ft_set_floor_ceil(id_content);
	else
	{
		ft_free_all();
		ft_free_vector(id_content);
		printf("[ERROR] Invalid content format.\n");
		exit(1);
	}
}
