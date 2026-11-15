#include "cub3d.h"

void	ft_argc_check(int argc, char *argv[])
{
	if (argc != 2)
	{
		printf("[ERROR] Invalid arguments count.\n");
		exit(1);
	}
	else if (ft_strlen(argv[1]) < 4)
	{
		printf("[ERROR] Invalid arguments extension.\n");
		exit(1);
	}
	else if (ft_strcmp(argv[1] + ft_strlen(argv[1]) - 4, ".cub") != 0)
	{
		printf("[ERROR] Invalid arguments extension.\n");
		exit(1);
	}
}

int	main(int argc, char *argv[])
{
	t_image	img;

	ft_argc_check(argc, argv);
	ft_init_data(argv[1]);
	ft_check_map();
	ft_init_player();
	ft_check_data();
	img = (t_image){0};
	img.mlx_ptr = mlx_init();
	img.win_ptr = mlx_new_window(img.mlx_ptr, WIDTH, HEIGHT, "cub3D");
	img.img_ptr = mlx_new_image(img.mlx_ptr, WIDTH, HEIGHT);
	img.screen.data = mlx_get_data_addr(img.img_ptr, \
	&img.screen.bpp, &img.screen.size_line, &img.screen.endian);
	ft_init_tex(img);
	ft_mk_screen(img, *ft_data(), *ft_player());
	mlx_hook(img.win_ptr, KEYPRESS, 1L << 0, &ft_key_press, &img);
	mlx_hook(img.win_ptr, KEYRELEASE, 1L << 1, &ft_key_release, NULL);
	mlx_loop_hook(img.mlx_ptr, &ft_key_loop, &img);
	mlx_hook(img.win_ptr, 17, 0, ft_destroy_win_x, &img);
	mlx_loop(img.mlx_ptr);
	return (0);
}
