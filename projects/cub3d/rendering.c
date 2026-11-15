#include "cub3d.h"

int	ft_mk_screen(t_image img, t_data data, t_player player)
{
	t_hit	hit;
	int		x;

	ft_screen_back_color(data.ceil.rgb, data.floor.rgb, img);
	x = 0;
	while (x < WIDTH)
	{
		img.ray = player.angle - (player.fov / 2.0) + x * (player.fov / WIDTH);
		hit = ft_shortest_wall_distance_hit(player.x, player.y, img.ray);
		if (hit.distance < 0.001)
			hit.distance = 0.001;
		ft_cal(&img, &hit, &player);
		if (hit.wall_dir == 'E')
			ft_pixel_line(x, img, data.east, hit);
		else if (hit.wall_dir == 'N')
			ft_pixel_line(x, img, data.north, hit);
		else if (hit.wall_dir == 'W')
			ft_pixel_line(x, img, data.west, hit);
		else if (hit.wall_dir == 'S')
			ft_pixel_line(x, img, data.south, hit);
		x++;
	}
	mlx_put_image_to_window(img.mlx_ptr, img.win_ptr, img.img_ptr, 0, 0);
	return (0);
}

double	ft_zero(double x)
{
	if (x == 0)
		x = 0.000001;
	return (x);
}

void	ft_cast_ray_hor_hit(t_hit *hit, double px, double py, double angle)
{
	hit->hit_y = floor(py);
	if (0 < sin(angle))
		hit->hit_y += 1;
	hit->hit_x = px + (hit->hit_y - py) / ft_zero(tan(angle));
	while (ft_in_range(hit->hit_x, hit->hit_y))
	{
		if (ft_iswall(hit->hit_x, hit->hit_y))
		{
			hit->distance = sqrt(pow((hit->hit_x - px), 2.0) \
			+ pow((hit->hit_y - py), 2.0));
			return ;
		}
		if (0 < sin(angle))
			hit->hit_y += 1;
		else
			hit->hit_y -= 1;
		if (0 < cos(angle))
			hit->hit_x += fabs(1 / ft_zero(tan(angle)));
		else
			hit->hit_x -= fabs(1 / ft_zero(tan(angle)));
	}
	hit->distance = 99999;
}

void	ft_cast_ray_ver_hit(t_hit *hit, double px, double py, double angle)
{
	hit->hit_x = floor(px);
	if (0 < cos(angle))
		hit->hit_x += 1;
	hit->hit_y = py + (hit->hit_x - px) * tan(angle);
	while (ft_in_range(hit->hit_x, hit->hit_y))
	{
		if (ft_iswall(hit->hit_x, hit->hit_y))
		{
			hit->distance = sqrt(pow((hit->hit_x - px), 2.0) \
			+ pow((hit->hit_y - py), 2.0));
			return ;
		}
		if (0 < cos(angle))
			hit->hit_x += 1;
		else
			hit->hit_x -= 1;
		if (0 < sin(angle))
			hit->hit_y += fabs(tan(angle));
		else
			hit->hit_y -= fabs(tan(angle));
	}
	hit->distance = 99999;
}

t_hit	ft_shortest_wall_distance_hit(double px, double py, double angle)
{
	t_hit	hor_hit;
	t_hit	ver_hit;

	hor_hit = (t_hit){0};
	ver_hit = (t_hit){0};
	ft_cast_ray_hor_hit(&hor_hit, px, py, angle);
	ft_cast_ray_ver_hit(&ver_hit, px, py, angle);
	if (hor_hit.distance < ver_hit.distance)
	{
		hor_hit.is_vertical = 0;
		if (sin(angle) < 0)
			hor_hit.wall_dir = 'N';
		else
			hor_hit.wall_dir = 'S';
		return (hor_hit);
	}
	else
	{
		ver_hit.is_vertical = 1;
		if (cos(angle) < 0)
			ver_hit.wall_dir = 'W';
		else
			ver_hit.wall_dir = 'E';
		return (ver_hit);
	}
}
