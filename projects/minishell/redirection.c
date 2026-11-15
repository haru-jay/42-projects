#include "minishell.h"

int	ft_input(t_token *token, int *fds)
{
	if (ft_check_pathname(token->next))
		return (1);
	if (fds[0] != -1)
		close(fds[0]);
	fds[0] = open(token->next->content, O_RDONLY);
	if (ft_check_fd(token->next->content, fds[0]))
		return (1);
	return (0);
}

int	ft_output(t_token *token, int *fds)
{
	if (ft_check_pathname(token->next))
		return (1);
	if (fds[1] != -1)
		close(fds[1]);
	fds[1] = open(token->next->content, O_WRONLY | O_CREAT | O_TRUNC, 0644);
	if (ft_check_fd(token->next->content, fds[1]))
		return (1);
	return (0);
}

int	ft_append(t_token *token, int *fds)
{
	if (ft_check_pathname(token->next))
		return (1);
	if (fds[1] != -1)
		close(fds[1]);
	fds[1] = open(token->next->content, O_WRONLY | O_CREAT | O_APPEND, 0644);
	if (ft_check_fd(token->next->content, fds[1]))
		return (1);
	return (0);
}

int	ft_heredoc(t_token *token, int *fds, t_env_vals *env_vals)
{
	int		pipe_fd[2];
	int		tmp_fd;
	int		*std;

	if (ft_check_pathname(token->next))
		return (1);
	if (fds[2] != -1)
		close(fds[2]);
	if (token->next->content == NULL)
		return (1);
	std = ft_std_fd();
	pipe(pipe_fd);
	dup2(std[0], 0);
	tmp_fd = dup(1);
	dup2(std[1], 1);
	ft_heredoc_input(token, pipe_fd, env_vals);
	dup2(tmp_fd, 1);
	close(tmp_fd);
	close(pipe_fd[1]);
	fds[2] = pipe_fd[0];
	return (0);
}

void	ft_pipe(t_token *left, t_token *right, t_env_vals *env_vals)
{
	int		pipe_fd[2];
	int		*std;

	if (pipe(pipe_fd) == -1)
	{
		write(1, "pipe is not allow", 17);
		return ;
	}
	std = ft_std_fd();
	dup2(pipe_fd[1], 1);
	close(pipe_fd[1]);
	ft_redir_order(left, env_vals, pipe_fd[0]);
	dup2(std[1], 1);
	dup2(pipe_fd[0], 0);
	close(pipe_fd[0]);
	if (right != NULL)
		ft_pipe_order(right, env_vals, pipe_fd[1]);
	dup2(std[0], 0);
	ft_wait(env_vals);
}
