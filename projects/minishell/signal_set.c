#include "minishell.h"

void	ft_signal_change(void)
{
	struct sigaction	act1;
	struct sigaction	act2;

	act1.sa_handler = ft_int_chld_handler;
	act2.sa_handler = SIG_IGN;
	act1.sa_flags = 0;
	act2.sa_flags = 0;
	sigemptyset(&act1.sa_mask);
	sigemptyset(&act2.sa_mask);
	sigaddset(&act1.sa_mask, SIGQUIT);
	sigaddset(&act2.sa_mask, SIGINT);
	sigaction(SIGINT, &act1, NULL);
	sigaction(SIGQUIT, &act2, NULL);
}

void	ft_signal_init(void)
{
	struct sigaction	act1;
	struct sigaction	act2;

	act1.sa_handler = ft_int_def_handler;
	act2.sa_handler = SIG_IGN;
	act1.sa_flags = 0;
	act2.sa_flags = 0;
	sigemptyset(&act1.sa_mask);
	sigemptyset(&act2.sa_mask);
	sigaddset(&act1.sa_mask, SIGQUIT);
	sigaddset(&act2.sa_mask, SIGINT);
	sigaction(SIGINT, &act1, NULL);
	sigaction(SIGQUIT, &act2, NULL);
}

void	ft_signal_chld_init(void)
{
	struct sigaction	act1;
	struct sigaction	act2;

	act1.sa_handler = SIG_DFL;
	act2.sa_handler = SIG_DFL;
	act1.sa_flags = 0;
	act2.sa_flags = 0;
	sigemptyset(&act1.sa_mask);
	sigemptyset(&act2.sa_mask);
	sigaddset(&act1.sa_mask, SIGQUIT);
	sigaddset(&act2.sa_mask, SIGINT);
	sigaction(SIGINT, &act1, NULL);
	sigaction(SIGQUIT, &act2, NULL);
}
