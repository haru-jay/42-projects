#include "minishell.h"

void	ft_error(t_env_vals	*env_vals, t_token *token)
{
	if (errno == 0 && token != NULL)
	{
		write(1, token->content, ft_strlen(token->content));
		write(1, ": command not found", 19);
		write(1, "\n", 1);
	}
	else if (errno != 0 && token != NULL)
		perror(token->content);
	free(ft_prompt_msg_userhost(env_vals -> envp));
	ft_envclear(&env_vals -> envp, free);
	ft_exportclear(&env_vals -> export, free);
	errno = 127;
	exit(errno);
}

void	ft_receive(t_env_vals *env_vals)
{
	char	*content;
	char	*str_err;

	str_err = ft_itoa(errno);
	content = ft_strjoin("?=", str_err);
	ft_update_env(env_vals -> envp, content);
	free(str_err);
	free(content);
}

void	ft_wait(t_env_vals *env_vals)
{
	if (wait(*ft_wstatus()) == -1)
		wait(*ft_wstatus());
	if (WIFEXITED(**ft_wstatus()))
		errno = WEXITSTATUS(**ft_wstatus());
	else if (WIFSIGNALED(**ft_wstatus()))
		errno = WTERMSIG(**ft_wstatus()) + 128;
	ft_receive(env_vals);
}
