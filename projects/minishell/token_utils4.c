#include "minishell.h"

int	ft_token_isredir(t_token *tokens)
{
	while (tokens)
	{
		if ((5 <= tokens->type) && (tokens->type <= 8))
			return (1);
		tokens = tokens->next;
	}
	return (0);
}

int	ft_token_last_redir_idx(t_token *token, int type)
{
	int	idx;

	idx = 0;
	while (token)
	{
		if (token->type == type)
			idx = token->idx;
		token = token->next;
	}
	return (idx);
}
