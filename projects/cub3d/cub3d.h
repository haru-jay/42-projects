#ifndef CUB3D_H
# define CUB3D_H

# define __USE_XOPEN
# define KEY_ESC		65307
# define KEY_W			119
# define KEY_A			97
# define KEY_S			115
# define KEY_D			100
# define KEY_LEFT		65361
# define KEY_RIGHT		65363
# define KEYPRESS		2
# define KEYRELEASE		3
# define WIDTH			1920.0
# define HEIGHT			1080.0

# include "./libft/libft.h"
# include <stdio.h>
# include <unistd.h>
# include <stdlib.h>
# include <sys/types.h>
# include <sys/stat.h>
# include <fcntl.h>
# include "./minilibx-linux/mlx.h"
# include <math.h>
# include <sys/time.h>

typedef struct s_element
{
	void	*img_ptr;
	char	*file_path;
	char	*data;
	int		rgb;
	int		bpp;
	int		size_line;
	int		endian;
	int		width;
	int		height;
}	t_element;

typedef struct s_val
{
	int		wall_top;
	int		wall_bottom;
	double	poj;
	double	wall_height;
}				t_val;

typedef struct s_image
{
	void		*mlx_ptr;
	void		*win_ptr;
	void		*img_ptr;
	void		*img_addr;
	double		ray;
	t_val		val;
	t_element	screen;
}				t_image;

typedef struct s_data
{
	char		**map;
	int			*start;
	int			fd;
	t_element	east;
	t_element	west;
	t_element	south;
	t_element	north;
	t_element	floor;
	t_element	ceil;
}	t_data;

typedef struct s_player
{
	double	x;
	double	y;
	double	dir_x;
	double	dir_y;
	double	angle;
	double	fov;
	double	speed;
}	t_player;

typedef struct s_hit
{
	double	distance;
	double	hit_x;
	double	hit_y;
	int		is_vertical;
	int		wall_dir;
}				t_hit;

// init_data.c
void		ft_init_data(char *map_path);

// init_data2.c
void		ft_set_element(char **id_content);
void		ft_set_map(char **map);

// init_data_utils.c
int			ft_open(char *map_path);
void		ft_check_row_count(int row);
int			ft_is_map_format(char *line);
int			ft_is_emptyline(char *line);
int			ft_check_rgb_range(char **r_g_b);

// static_vals.c
t_data		*ft_data(void);
t_player	*ft_player(void);
int			**ft_key(void);

// str_utils.c
int			ft_strcmp(const char *s1, const char *s2);
char		*ft_get_next_line(int fd);
int			ft_strptrlen(char **strptr);

// memory_utils.c
void		ft_free_vector(char **vector);
void		ft_free_all(void);
void		ft_check_data(void);

// check_map.c
void		ft_check_map(void);

// check_map_utils.c
int			ft_is_map_element(char c);
int			ft_is_start(char c);
void		ft_init_start(int row, int col);

// init_player.c
void		ft_init_player(void);

// window_ctl.c
int			ft_destroy_win_x(t_image *img);

// move_player.c
void		ft_press_w(void);
void		ft_press_a(void);
void		ft_press_s(void);
void		ft_press_d(void);
int			ft_in_range(double ax, double ay);

// move_player_utils.c
int			ft_is_movable(double ax, double ay);
int			ft_in_range(double ax, double ay);

// move_camera.c
void		ft_press_left(void);
void		ft_press_right(void);

// ctl_key.c
int			ft_key_press(int keycode);
int			ft_key_release(int keycode);
int			ft_key_loop(t_image *img);

// rendering.c
int			ft_mk_screen(t_image img, t_data data, t_player player);
void		ft_cast_ray_ver_hit(t_hit *hit, double px, double py, double angle);
void		ft_cast_ray_hor_hit(t_hit *hit, double px, double py, double angle);
t_hit		ft_shortest_wall_distance_hit(double px, double py, double angle);

// rendering_utils.c
int			ft_iswall(double ax, double ay);
int			ft_range(int x, int range);
void		ft_init_tex(t_image img);
void		ft_cal(t_image *img, t_hit *hit, t_player *player);

// pixel.c
void		ft_pixel_line(int x, t_image img, t_element dir, t_hit hit);
int			ft_get_pixel_color(int x, int y, t_element dir);
void		ft_draw_pixel(int x, int y, int color, t_image img);
void		ft_screen_back_color(int ceil, int floor, t_image img);

#endif
