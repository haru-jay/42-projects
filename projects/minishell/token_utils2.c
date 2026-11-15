#include "minishell.h"

void	ft_token_reidx(t_token *tokens)
{
	int	idx;

	idx = 1;
	while (tokens)
	{
		tokens->idx = idx++;
		tokens = tokens->next;
	}
}

void	ft_token_div(t_token *tokens, t_token **left, t_token **right, int i)
{
	int		j;

	j = 1;
	*left = tokens;
	*right = NULL;
	if (i == 0)
		return ;
	while (tokens != NULL)
	{
		if (i == j)
		{
			*right = tokens->next;
			if (tokens->prev == NULL)
				break ;
			tokens->prev->next = NULL;
			break ;
		}
		j++;
		tokens = tokens->next;
	}
	ft_token_reidx(*left);
	ft_token_reidx(*right);
}

void	ft_init_tokens(t_token **tokens, char **cmd)
{
	t_token	*new_token;
	int		i;

	i = 0;
	new_token = 0;
	while (cmd[i] != NULL)
	{
		new_token = ft_token_lstnew(cmd[i]);
		if (!new_token)
		{
			if (i > 0)
				ft_token_lstclear(tokens, free);
			*tokens = NULL;
			break ;
		}
		ft_token_lstadd_back(tokens, new_token);
		i++;
	}
}

void	ft_token_type(t_token *tokens, t_env_vals *env_vals)
{
	int	i;

	i = 1;
	while (tokens != NULL)
	{
		if (ft_strnstr(tokens->content, "<<", 2) != NULL)
			tokens->type = TOKEN_REDIR_HEREDOC;
		else if (ft_strnstr(tokens->content, ">>", 2) != NULL)
			tokens->type = TOKEN_REDIR_APPEND;
		else if (ft_strnstr(tokens->content, "<", 1) != NULL)
			tokens->type = TOKEN_REDIR_IN;
		else if (ft_strnstr(tokens->content, ">", 1) != NULL)
			tokens->type = TOKEN_REDIR_OUT;
		else if (ft_strnstr(tokens->content, "|", 1) != NULL)
			tokens->type = TOKEN_PIPE;
		else if (i != 1 && (tokens->prev->type > 4))
			tokens->type = TOKEN_FLAG;
		else if (ft_is_command_token(tokens->content, env_vals) && \
		(i == 1 || !(tokens->prev->type > 4)))
			tokens->type = TOKEN_ARGV;
		else
			tokens->type = TOKEN_CHUNK;
		tokens->idx = i++;
		tokens = tokens->next;
	}
}

void	ft_token_quote_del(t_token *tokens)
{
	while (tokens)
	{
		if (ft_check(tokens->content))
		{
			tokens->content = ft_quote_delete_all(tokens->content);
		}
		tokens = tokens->next;
	}
}
