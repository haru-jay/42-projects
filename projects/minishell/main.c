#include "minishell.h"

int	main(int argc, char **argv, char **envp)
{
	t_env_vals	env_vals;
	int			wstatus;

	(void)argc;
	argv[0] = NULL;
	env_vals.envp = NULL;
	env_vals.export = NULL;
	env_vals.main_envp = envp;
	ft_std_fd();
	ft_signal_init();
	ft_init_env(&env_vals.envp, envp);
	ft_init_export(&env_vals.export, env_vals.envp);
	*ft_wstatus() = &wstatus;
	wstatus = 0;
	if (env_vals.envp == NULL || env_vals.export == NULL)
		ft_error(&env_vals, NULL);
	ft_sort_export(env_vals.export);
	ft_prompt(&env_vals);
	return (0);
}
