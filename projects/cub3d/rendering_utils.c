#include "cub3d.h"

int	ft_iswall(double ax, double ay)
{
	t_data		*data;
	t_player	*player;
	int			row;
	int			col;

	data = ft_data();
	player = ft_player();
	col = (int)floor(ax);
	row = (int)floor(ay);
	if (ay == (int)floor(ay) && ay < player->y)
		row -= 1;
	else if (ax == (int)floor(ax) && ax < player->x)
		col -= 1;
	if (0 <= row && row < ft_strptrlen(data->map) && \
	0 <= col && col < (int)ft_strlen(data->map[row]) \
	&& data->map[row][col] == '1')
		return (1);
	else
		return (0);
}

int	ft_range(int x, int range)
{
	if (x < 0)
		x = 0;
	if (x > range)
		x = range;
	return (x);
}

void	ft_init_tex(t_image img)
{
	t_data	*data;

	data = ft_data();
	data->east.img_ptr = mlx_xpm_file_to_image(img.mlx_ptr, \
	data->east.file_path, &data->east.width, &data->east.height);
	data->east.data = mlx_get_data_addr(data->east.img_ptr, \
	&data->east.bpp, &data->east.size_line, &data->east.endian);
	data->west.img_ptr = mlx_xpm_file_to_image(img.mlx_ptr, \
	data->west.file_path, &data->west.width, &data->west.height);
	data->west.data = mlx_get_data_addr(data->west.img_ptr, \
	&data->west.bpp, &data->west.size_line, &data->west.endian);
	data->south.img_ptr = mlx_xpm_file_to_image(img.mlx_ptr, \
	data->south.file_path, &data->south.width, &data->south.height);
	data->south.data = mlx_get_data_addr(data->south.img_ptr, \
	&data->south.bpp, &data->south.size_line, &data->south.endian);
	data->north.img_ptr = mlx_xpm_file_to_image(img.mlx_ptr, \
	data->north.file_path, &data->north.width, &data->north.height);
	data->north.data = mlx_get_data_addr(data->north.img_ptr, \
	&data->north.bpp, &data->north.size_line, &data->north.endian);
}

void	ft_cal(t_image *img, t_hit *hit, t_player *player)
{
	double	corrected_distance;

	corrected_distance = hit->distance * cos(img->ray - player->angle);
	if (corrected_distance < 0.001)
		corrected_distance = 0.001;
	img->val.poj = (WIDTH / 2.0) / tan(player->fov / 2.0);
	img->val.wall_height = (1.0 / corrected_distance) * img->val.poj;
	img->val.wall_top = (HEIGHT / 2) - (img->val.wall_height / 2);
	img->val.wall_bottom = (HEIGHT / 2) + (img->val.wall_height / 2);
	if (img->val.wall_top < 0)
		img->val.wall_top = 0;
	if (img->val.wall_bottom > HEIGHT)
		img->val.wall_bottom = HEIGHT;
}
