#include "minishell.h"

void	ft_free_vector(char **vector)
{
	int	i;

	i = 0;
	while (vector[i] != NULL)
		free(vector[i++]);
	free(vector);
}

int	**ft_wstatus(void)
{
	static int	*wstatus;

	return (&wstatus);
}

char	*ft_userhost(t_env *envp)
{
	static char	*userhost;

	if (userhost == NULL)
		userhost = ft_prompt_msg_userhost(envp);
	return (userhost);
}

int	ft_is_cmd_empty(char *cmd)
{
	if (*cmd == '\0')
	{
		free(cmd);
		return (1);
	}
	else
		return (0);
}

char	**ft_find_path(t_env_vals *env_vals)
{
	char	**path;

	if (ft_getenv(env_vals -> envp, "PATH") && \
			ft_strchr(ft_getenv(env_vals -> envp, "PATH"), ':'))
		path = ft_split(ft_getenv(env_vals -> envp, "PATH"), ':');
	else if (ft_getenv(env_vals -> envp, "PATH") && \
			!ft_strchr(ft_getenv(env_vals -> envp, "PATH"), ':'))
	{	
		path = (char **)malloc(sizeof(char *) * 2);
		path[0] = ft_strdup(ft_getenv(env_vals -> envp, "PATH"));
		path[1] = NULL;
	}
	else
		path = NULL;
	return (path);
}
