#include "minishell.h"

int	ft_redir_loop_heredoc(t_token *token, int *fds, t_env_vals *env_vals)
{
	while (token)
	{
		if (token->type == TOKEN_REDIR_HEREDOC && \
			ft_heredoc(token, fds, env_vals))
			return (1);
		token = token->next;
	}
	return (0);
}

int	ft_redir_loop_input(t_token *token, int *fds)
{
	while (token)
	{
		if (token->type == TOKEN_REDIR_IN && ft_input(token, fds))
			return (1);
		token = token->next;
	}
	return (0);
}

int	ft_redir_loop_output(t_token *token, int *fds)
{
	while (token)
	{
		if (token->type == TOKEN_REDIR_OUT && ft_output(token, fds))
			return (1);
		else if (token->type == TOKEN_REDIR_APPEND && ft_append(token, fds))
			return (1);
		token = token->next;
	}
	return (0);
}
