#include "minishell.h"

void	ft_pirntf_contents(t_token *tokens)
{
	while (tokens != NULL)
	{
		if (tokens->type > 3)
			break ;
		write(1, tokens->content, ft_strlen(tokens->content));
		if (tokens->next != NULL && tokens->next->type <= 3)
			write(1, " ", 1);
		tokens = tokens -> next;
	}
	**ft_wstatus() = 0;
}

void	ft_echo(t_token *tokens)
{
	if (tokens == NULL)
	{
		write(1, "\n", 1);
		return ;
	}
	if (ft_strcmp(tokens->content, "-n") != 0)
	{
		ft_pirntf_contents(tokens);
		write(1, "\n", 1);
	}
	else
		ft_pirntf_contents(tokens -> next);
	**ft_wstatus() = 0;
}

void	ft_pwd(void)
{
	char	*buffer;

	buffer = ft_calloc(PATH_MAX, sizeof(char));
	getcwd(buffer, PATH_MAX);
	write(1, buffer, ft_strlen(buffer));
	write(1, "\n", 1);
	free(buffer);
	**ft_wstatus() = 0;
}

void	ft_export(t_env_vals *env_vals, t_token *tokens)
{
	if (tokens == NULL)
		ft_printf_export(env_vals -> export);
	else
	{
		while (tokens != NULL)
		{
			ft_update_export(&env_vals -> export, \
				env_vals -> envp, tokens -> content);
			tokens = tokens -> next;
		}
	}
	**ft_wstatus() = 0;
}
