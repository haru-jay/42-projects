#include "minishell.h"

t_export	*ft_exportnew(char *content)
{
	t_export	*export_new;
	char		**key_value;

	export_new = (t_export *)malloc(sizeof(t_export));
	if (export_new == NULL)
		return (NULL);
	key_value = ft_assign_op_split(content);
	if (key_value != NULL)
	{
		export_new -> key = ft_strdup(key_value[0]);
		export_new -> value = ft_strdup(key_value[1]);
		export_new -> next = NULL;
		ft_free_vector(key_value);
	}
	else
	{
		export_new -> key = ft_strdup(content);
		export_new -> value = NULL;
		export_new -> next = NULL;
	}
	return (export_new);
}

int	ft_connect_list(t_export *now_list, t_export *new_list)
{
	if (ft_strcmp(now_list -> next -> key, new_list -> key) > 0)
	{
		new_list -> next = now_list -> next;
		now_list -> next = new_list;
		return (1);
	}
	else if (ft_strcmp(now_list -> next -> key, new_list -> key) == 0)
	{
		if (new_list -> value == NULL)
		{
			ft_exportdelone(new_list, free);
			return (1);
		}
		free(now_list -> next -> value);
		now_list -> next -> value = ft_strdup(new_list -> value);
		ft_exportdelone(new_list, free);
		return (1);
	}
	return (0);
}

int	ft_head_add(t_export **export, t_export *new_list)
{
	if (ft_strcmp((*export)->key, new_list -> key) > 0)
	{
		new_list -> next = *export;
		*export = new_list;
		return (1);
	}
	else if (ft_strcmp((*export)->key, new_list -> key) == 0)
	{
		if (new_list -> value == NULL)
		{
			ft_exportdelone(new_list, free);
			return (1);
		}
		free((*export)->value);
		(*export)->value = ft_strdup(new_list -> value);
		ft_exportdelone(new_list, free);
		return (1);
	}
	return (0);
}

void	ft_add_export(t_export **export, t_env *envp, char *content)
{
	t_export	*now_list;
	t_export	*new_list;

	if (export == NULL || envp == NULL)
		return ;
	new_list = ft_exportnew(content);
	now_list = *export;
	if (ft_head_add(export, new_list) == 1)
		return ;
	while (now_list -> next != NULL)
	{
		if (ft_connect_list(now_list, new_list) == 1)
			return ;
		now_list = now_list -> next;
	}
	if (now_list != NULL)
		now_list -> next = new_list;
}

void	ft_update_export(t_export **export, t_env *envp, char *content)
{
	char		*assign_op;

	if (export == NULL || envp == NULL)
		return ;
	assign_op = ft_strchr(content, '=');
	ft_add_export(export, envp, content);
	if (assign_op != NULL)
		ft_update_env(envp, content);
}
