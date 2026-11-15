#include "minishell.h"

int	ft_token_lstsize(t_token *lst)
{
	int	count;

	count = 0;
	while (lst)
	{
		lst = lst->next;
		count++;
	}
	return (count);
}

void	ft_token_lstclear_reverse(t_token *tail, void (*del)(void *))
{
	t_token	*prev;

	while (tail)
	{
		prev = tail->prev;
		if (del && tail->content)
			del(tail->content);
		free(tail);
		tail = prev;
	}
}

void	ft_token_assign_tail(t_token *tokens)
{
	t_token	*tail;

	tail = ft_token_lstlast(tokens);
	while (tokens)
	{
		tokens->tail = tail;
		tokens = tokens->next;
	}
}

int	ft_is_command_token(char *cmd, t_env_vals *env_vals)
{
	struct stat	st;
	char		**paths;

	if (!cmd || !*cmd || ft_getenv(env_vals->envp, "PATH") == NULL)
		return (0);
	if (ft_strchr(cmd, '/'))
		return (stat(cmd, &st) == 0 && S_ISREG(st.st_mode));
	paths = ft_split(ft_getenv(env_vals->envp, "PATH"), ':');
	if (!paths)
		return (0);
	return (ft_is_command_token2(paths, cmd));
}

int	ft_is_command_token2(char **paths, char *cmd)
{
	struct stat	st;
	char		*full;
	int			i;

	i = 0;
	while (paths[i])
	{
		full = ft_strjoin(paths[i], "/");
		full = ft_strappend(full, cmd);
		if (stat(full, &st) == 0 && S_ISREG(st.st_mode))
		{
			free(full);
			ft_free_vector(paths);
			return (1);
		}
		free(full);
		i++;
	}
	ft_free_vector(paths);
	return (0);
}
