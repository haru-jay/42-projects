#include "minishell.h"

void	ft_printf_env(t_env *envp)
{
	while (envp != NULL)
	{
		if (ft_strcmp(envp -> key, "?") != 0)
		{
			write(1, envp -> key, ft_strlen(envp -> key));
			write(1, "=", 1);
			write(1, envp -> value, ft_strlen(envp -> value));
			write(1, "\n", 1);
		}
		envp = envp -> next;
	}
}

void	ft_update_env(t_env *envp, char *content)
{
	t_env	*now_list;
	char	**key_value;

	if (envp == NULL)
		return ;
	key_value = ft_assign_op_split(content);
	if (key_value == NULL)
		return ;
	now_list = envp;
	while (now_list != NULL)
	{
		if (ft_strcmp(now_list -> key, key_value[0]) == 0)
		{
			free(now_list -> value);
			now_list -> value = ft_strdup(key_value[1]);
			ft_free_vector(key_value);
			return ;
		}
		now_list = now_list -> next;
	}
	ft_free_vector(key_value);
	ft_envadd_back(&envp, ft_envnew(content));
}

void	ft_delete_env(t_env **envp, char *key)
{
	t_env	*now_list;
	t_env	*next_list;

	if (envp == NULL || key == NULL)
		return ;
	now_list = *envp;
	next_list = (*envp)->next;
	if (ft_strcmp((*envp)->key, key) == 0)
	{
		ft_envdelone(*envp, free);
		*envp = next_list;
		return ;
	}
	while (next_list != NULL)
	{
		if (ft_strcmp(next_list -> key, key) == 0)
		{
			now_list -> next = next_list -> next;
			ft_envdelone(next_list, free);
			return ;
		}
		now_list = next_list;
		next_list = next_list -> next;
	}
}

int	ft_envsize(t_env *lst)
{
	size_t	count;

	count = 0;
	while (lst)
	{
		lst = lst->next;
		count++;
	}
	return (count);
}
