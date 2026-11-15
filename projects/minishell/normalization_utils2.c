#include "minishell.h"

int	ft_skip_quote(char *cmd, int i)
{
	if (cmd[i] == '\'' && cmd[i + 1] != '\0')
	{
		i++;
		while (cmd[i] != '\0' && cmd[i] != '\'')
		{
			if (cmd[i] == '\\')
				i++;
			i++;
		}
	}
	return (i);
}
