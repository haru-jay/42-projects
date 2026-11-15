#include "cub3d.h"

int	ft_get_pixel_color(int x, int y, t_element dir)
{
	int	offset;
	int	color;

	offset = y * dir.size_line + x * (dir.bpp / 8);
	color = *(unsigned int *)(dir.data + offset);
	return (color);
}

void	ft_draw_pixel(int x, int y, int color, t_image img)
{
	int	offset;

	offset = y * img.screen.size_line + x * (img.screen.bpp / 8);
	*(unsigned int *)(img.screen.data + offset) = color;
}

void	ft_pixel_line(int x, t_image img, t_element dir, t_hit hit)
{
	double	hit_pos;
	int		tex_x;
	int		tex_y;
	int		y;
	int		color;

	if (!hit.is_vertical)
		hit_pos = hit.hit_x - floor(hit.hit_x);
	else
		hit_pos = hit.hit_y - floor(hit.hit_y);
	tex_x = (int)(hit_pos * dir.size_line / 4);
	if (tex_x < 0 || tex_x > dir.size_line / 4)
		tex_x = ft_range(tex_x, dir.size_line / 4);
	y = img.val.wall_top;
	while (y < img.val.wall_bottom)
	{
		tex_y = (int)((y - (HEIGHT / 2) + img.val.wall_height / 2.0) \
		* (32.0 / img.val.wall_height));
		if (tex_y < 0 || tex_y > dir.size_line / 4)
			tex_y = ft_range(tex_y, dir.size_line / 4);
		color = ft_get_pixel_color(tex_x, tex_y, dir);
		ft_draw_pixel(x, y, color, img);
		y++;
	}
}

void	ft_screen_back_color(int ceil, int floor, t_image img)
{
	int	x;
	int	y;
	int	offset;

	y = 0;
	while (y < HEIGHT)
	{
		x = 0;
		while (x < WIDTH)
		{
			offset = y * img.screen.size_line + x * (img.screen.bpp / 8);
			if (y < HEIGHT / 2)
				*(unsigned int *)(img.screen.data + offset) = ceil;
			else
				*(unsigned int *)(img.screen.data + offset) = floor;
			x++;
		}
		y++;
	}
}
