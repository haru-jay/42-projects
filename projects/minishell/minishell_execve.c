#include "minishell.h"

char	**ft_make_argv(t_token *tokens)
{
	int			size;
	char		**argv;
	int			index;
	t_token		*now;

	size = ft_token_lstsize(tokens);
	now = tokens;
	while (now)
	{
		if (now->type >= 3)
			size--;
		now = now->next;
	}
	argv = (char **)malloc(sizeof(char *) * (size + 1));
	index = 0;
	while (tokens && index < size)
	{
		if (tokens->type < 3)
			argv[index++] = ft_strdup(tokens->content);
		tokens = tokens -> next;
	}
	argv[index] = NULL;
	return (argv);
}

char	**ft_make_envp(t_env *envp)
{
	int		size;
	char	**envp_arr;
	int		index;
	char	*content;

	size = ft_envsize(envp) - 1;
	envp_arr = (char **)malloc(sizeof(char *) * (size + 1));
	index = 0;
	while (index < size)
	{
		if (ft_strcmp(envp -> key, "?") != 0)
		{
			content = ft_strdup(envp -> key);
			content = ft_strappend(content, "=");
			content = ft_strappend(content, envp -> value);
			envp_arr[index] = content;
			index++;
		}
		envp = envp -> next;
	}
	envp_arr[index] = NULL;
	return (envp_arr);
}

void	ft_find_execve(t_env_vals *env_vals, t_token *tokens)
{
	char	**path;
	int		path_index;
	char	**argv;
	char	**envp;

	path = ft_find_path(env_vals);
	path_index = 0;
	argv = ft_make_argv(tokens);
	envp = ft_make_envp(env_vals -> envp);
	if (argv[0] != NULL)
		execve(argv[0], argv, envp);
	while (argv[0] != NULL && path && path[path_index])
	{
		path[path_index] = ft_strappend(path[path_index], "/");
		path[path_index] = ft_strappend(path[path_index], argv[0]);
		execve(path[path_index], argv, envp);
		path_index++;
	}
	if (path != NULL)
		ft_free_vector(path);
	ft_free_vector(argv);
	ft_free_vector(envp);
}

void	ft_execve(t_env_vals *env_vals, t_token *tokens, int pipe_fd)
{
	pid_t	pid;

	if (tokens == NULL || *tokens -> content == '\0')
		return ;
	pid = fork();
	if (pid == 0)
	{
		ft_signal_chld_init();
		if (pipe_fd != -1)
			close(pipe_fd);
		ft_find_execve(env_vals, tokens);
		ft_move_offset(&tokens);
		ft_error(env_vals, tokens);
	}
}

void	ft_execute_cmd(t_token *tokens, t_env_vals *env_vals, int pipe_fd)
{
	if (tokens == NULL)
		return ;
	if (ft_strcmp(tokens->content, "echo") == 0)
		ft_echo(tokens -> next);
	else if (ft_strcmp(tokens->content, "cd") == 0)
		ft_cd(env_vals, tokens -> next);
	else if (ft_strcmp(tokens->content, "pwd") == 0)
		ft_pwd();
	else if (ft_strcmp(tokens->content, "export") == 0)
		ft_export(env_vals, tokens -> next);
	else if (ft_strcmp(tokens->content, "unset") == 0)
		ft_unset(env_vals, tokens);
	else if (ft_strcmp(tokens->content, "env") == 0)
		ft_env(env_vals);
	else if (ft_strcmp(tokens->content, "exit") == 0)
		ft_exit(env_vals, tokens, pipe_fd);
	else
		ft_execve(env_vals, tokens, pipe_fd);
}
