#include "cub3d.h"

int	ft_key_press(int keycode)
{
	int	*key;

	key = *ft_key();
	key[keycode] = 1;
	return (0);
}

int	ft_key_release(int keycode)
{
	int	*key;

	key = *ft_key();
	key[keycode] = 0;
	return (0);
}

int	ft_key_loop(t_image *img)
{
	int	*key;

	key = *ft_key();
	if (key[KEY_W])
		ft_press_w();
	if (key[KEY_A])
		ft_press_a();
	if (key[KEY_S])
		ft_press_s();
	if (key[KEY_D])
		ft_press_d();
	if (key[KEY_LEFT])
		ft_press_left();
	if (key[KEY_RIGHT])
		ft_press_right();
	if (key[KEY_ESC])
		ft_destroy_win_x(img);
	ft_mk_screen(*img, *ft_data(), *ft_player());
	return (0);
}
