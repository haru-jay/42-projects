#include "cub3d.h"

void	ft_check_data(void)
{
	t_data		*data;

	data = ft_data();
	if (data->east.file_path == NULL || data->west.file_path == NULL || \
		data->south.file_path == NULL || data->north.file_path == NULL || \
		data->floor.rgb == 0 || data->ceil.rgb == 0)
	{
		ft_free_all();
		printf("[ERROR] The following elements are required.\n");
		printf("Texture: East, West, North, South\n");
		printf("Color: Floor, Ceil\n");
		exit(1);
	}
}

void	ft_free_vector(char **vector)
{
	int	i;

	i = 0;
	if (vector == NULL)
		return ;
	while (vector[i] != NULL)
		free(vector[i++]);
	free(vector);
}

void	ft_free_all(void)
{
	t_data		*data;

	data = ft_data();
	ft_get_next_line(-1);
	ft_free_vector((*data).map);
	if (*ft_key())
		free(*ft_key());
	if (data->start)
		free(data->start);
	if (data->east.file_path)
		free(data->east.file_path);
	if (data->west.file_path)
		free(data->west.file_path);
	if (data->south.file_path)
		free(data->south.file_path);
	if (data->north.file_path)
		free(data->north.file_path);
	close(data->fd);
}
