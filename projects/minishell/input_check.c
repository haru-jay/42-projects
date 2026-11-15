#include "minishell.h"

void	ft_init_list(t_list **list, char **cmd)
{
	t_list	*new_list;
	int		i;

	i = 0;
	new_list = 0;
	while (cmd[i] != NULL)
	{
		new_list = ft_lstnew((void *)cmd[i]);
		if (!new_list)
		{
			if (i > 0)
				ft_lstclear(list, free);
			*list = NULL;
			break ;
		}
		ft_lstadd_back(list, new_list);
		i++;
	}
}

void	ft_init_env(t_env **list, char **envp)
{
	t_env	*new_list;
	int		i;

	i = 0;
	new_list = NULL;
	while (envp[i] != NULL)
	{
		new_list = ft_envnew(envp[i]);
		if (!new_list)
		{
			if (i > 0)
			{
				ft_envclear(list, free);
				*list = NULL;
			}
			break ;
		}
		ft_envadd_back(list, new_list);
		i++;
	}
	new_list = ft_envnew("?=0");
	ft_envadd_back(list, new_list);
}

char	*ft_getenv(t_env *list, char *env_key)
{
	if (env_key == NULL)
		return (NULL);
	while (list != NULL)
	{
		if (ft_strcmp(list -> key, env_key) == 0)
			return (list -> value);
		list = list -> next;
	}
	return (NULL);
}

void	ft_quote_inner_space(char **raw)
{
	int	i;
	int	j;

	i = 0;
	while (raw[i] != NULL)
	{
		j = 0;
		while (raw[i][j] != '\0')
		{
			if (raw[i][j] == 31)
				raw[i][j] = ' ';
			j++;
		}
		i++;
	}
}

int	ft_quote_unclosed(char *cmd)
{
	int	in_single;
	int	in_double;

	in_single = 0;
	in_double = 0;
	while (*cmd)
	{
		if ((*cmd == '\\' && !in_single) || (*cmd == '\\' && !in_double))
		{
			cmd++;
			if (*cmd)
				cmd++;
			continue ;
		}
		if (*cmd == '\'' && !in_double)
			in_single = !in_single;
		else if (*cmd == '\"' && !in_single)
			in_double = !in_double;
		cmd++;
	}
	return (!in_single && !in_double);
}
