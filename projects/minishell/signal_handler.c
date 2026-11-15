#include "minishell.h"

int	g_signum;

void	ft_int_def_handler(int g_signum)
{
	if (g_signum == SIGINT)
	{
		rl_replace_line("", 0);
		write(1, "\n", 1);
		rl_on_new_line();
		rl_redisplay();
		return ;
	}
}

void	ft_int_chld_handler(int g_signum)
{
	if (g_signum == SIGINT)
	{
		write(1, "\n", 1);
		return ;
	}
}
