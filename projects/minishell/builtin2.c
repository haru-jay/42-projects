#include "minishell.h"

void	ft_unset(t_env_vals *env_vals, t_token *tokens)
{
	char	*key;

	while (tokens != NULL)
	{
		key = (char *)tokens -> content;
		ft_delete_export(&env_vals -> export, key);
		ft_delete_env(&env_vals -> envp, key);
		tokens = tokens -> next;
	}
}

void	ft_env(t_env_vals *env_vals)
{
	ft_printf_env(env_vals -> envp);
}

void	ft_exit(t_env_vals *env_vals, t_token *tokens, int pipe_fd)
{
	int		exit_code;
	int		minus;
	char	*str;

	if (pipe_fd != -1)
		return ;
	exit_code = 0;
	minus = 1;
	str = NULL;
	write(1, "exit\n", 5);
	if (tokens->next != NULL)
		str = ft_atoll_pasing(tokens->next->content, &minus);
	exit_code = ft_atoll(str, minus);
	if (str != NULL && ft_arg_cnt_check(tokens))
		return ;
	else if (str == NULL)
		exit_code = 2;
	ft_destory_std();
	ft_token_lstclear_reverse(tokens->tail, free);
	free(ft_userhost(env_vals->envp));
	ft_envclear(&env_vals->envp, free);
	ft_exportclear(&env_vals->export, free);
	exit(exit_code);
}

void	ft_fail_cd(t_env_vals *env_vals, char *path)
{
	**ft_wstatus() = 256 * 2;
	ft_wait(env_vals);
	write(1, "cd: ", 4);
	perror(path);
	**ft_wstatus() = 256;
}

void	ft_cd(t_env_vals *env_vals, t_token *tokens)
{
	char	*path;

	if (tokens == NULL || (ft_strcmp((char *)tokens -> content, "~") == 0 \
			&& ft_getenv(env_vals -> envp, "HOME")))
		path = ft_getenv(env_vals -> envp, "HOME");
	else
		path = (char *)tokens -> content;
	if (chdir(path) == -1)
		return (ft_fail_cd(env_vals, path));
	**ft_wstatus() = 0;
}
