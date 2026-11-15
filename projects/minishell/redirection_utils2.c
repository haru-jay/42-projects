#include "minishell.h"

void	ft_init_fds(int **fds)
{
	*fds = (int *)malloc(sizeof(int) * 3);
	(*fds)[0] = -1;
	(*fds)[1] = -1;
	(*fds)[2] = -1;
}

int	*ft_std_fd(void)
{
	static int	*std_fd;

	if (std_fd == NULL)
	{
		std_fd = (int *)malloc(sizeof(int) * 2);
		std_fd[0] = dup(0);
		std_fd[1] = dup(1);
	}
	return (std_fd);
}

void	ft_destory_std(void)
{
	int	*std;

	std = ft_std_fd();
	close(std[0]);
	close(std[1]);
	free(std);
}

void	ft_heredoc_input(t_token *token, int *pipe_fd, t_env_vals *env_vals)
{
	char	*line;
	int		pid;

	pid = fork();
	if (pid == 0)
	{
		signal(SIGINT, SIG_DFL);
		while (1)
		{
			line = readline(">");
			if (!line || ft_strcmp(line, token->next->content) == 0)
			{
				free(line);
				break ;
			}
			write(pipe_fd[1], line, ft_strlen(line));
			write(pipe_fd[1], "\n", 1);
			free(line);
		}
		exit(0);
	}
	ft_wait(env_vals);
}
