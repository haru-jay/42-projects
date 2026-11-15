#include "cub3d.h"

int	ft_destroy_win_x(t_image *img)
{
	t_data	*data;

	data = ft_data();
	mlx_destroy_image(img->mlx_ptr, data->east.img_ptr);
	mlx_destroy_image(img->mlx_ptr, data->west.img_ptr);
	mlx_destroy_image(img->mlx_ptr, data->south.img_ptr);
	mlx_destroy_image(img->mlx_ptr, data->north.img_ptr);
	mlx_destroy_window(img->mlx_ptr, img->win_ptr);
	mlx_destroy_image(img->mlx_ptr, img->img_ptr);
	mlx_destroy_display(img->mlx_ptr);
	ft_free_all();
	free(img->mlx_ptr);
	exit(0);
	return (0);
}
