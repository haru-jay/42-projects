#include "minishell.h"

void	ft_init_redir(t_token *head, int *fds)
{
	if (ft_token_last_redir_idx(head, TOKEN_REDIR_HEREDOC) > \
	ft_token_last_redir_idx(head, TOKEN_REDIR_IN) && fds[2] > 2)
		dup2(fds[2], 0);
	else if (ft_token_last_redir_idx(head, TOKEN_REDIR_HEREDOC) < \
	ft_token_last_redir_idx(head, TOKEN_REDIR_IN) && fds[0] > 2)
		dup2(fds[0], 0);
	if (fds[1] > 2)
		dup2(fds[1], 1);
}

void	ft_repair_redir(int *fds)
{
	int	*std;

	std = ft_std_fd();
	if (fds[2] != -1)
	{
		dup2(std[0], 0);
		close(fds[2]);
	}
	if (fds[0] != -1)
	{
		dup2(std[0], 0);
		close(fds[0]);
	}
	if (fds[1] != -1)
	{
		dup2(std[1], 1);
		close(fds[1]);
	}
	free(fds);
}

void	ft_repair_std(int *fds, int *std)
{
	if (fds[0] != -1)
	{
		dup2(std[0], 0);
		close(fds[0]);
	}
	if (fds[1] != -1)
	{
		dup2(std[1], 1);
		close(fds[1]);
	}
	free(fds);
}

int	ft_check_fd(char *pathname, int fd)
{
	if (fd < 0)
	{
		**ft_wstatus() = 256;
		perror(pathname);
		return (1);
	}
	else
		return (0);
}

int	ft_check_pathname(t_token *token)
{
	char	*pathname;

	if (token == NULL)
		pathname = NULL;
	else
		pathname = token->content;
	if (pathname == NULL)
	{
		write(1, "bash: syntax error near unexpected token `newline'\n", 51);
		**ft_wstatus() = 256 * 2;
		return (1);
	}
	else if (token->type > 3)
	{
		write(1, "bash: syntax error near unexpected token `", 42);
		write(1, pathname, ft_strlen(pathname));
		write(1, "'\n", 2);
		**ft_wstatus() = 256 * 2;
		return (1);
	}
	return (0);
}
