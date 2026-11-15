#include "cub3d.h"

t_data	*ft_data(void)
{
	static t_data	data;

	return (&data);
}

t_player	*ft_player(void)
{
	static t_player	player;

	return (&player);
}

int	**ft_key(void)
{
	static int	*key;

	if (key == NULL)
		key = (int *)ft_calloc(65536, sizeof(int));
	return (&key);
}
