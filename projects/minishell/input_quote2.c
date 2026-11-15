#include "minishell.h"

int	ft_unprintable(char *cmd)
{
	if (cmd == NULL)
		return (0);
	while (*cmd)
	{
		if (*cmd < 32 || *cmd >= 127)
			return (0);
		cmd++;
	}
	return (1);
}
