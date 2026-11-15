#include "minishell.h"

int	ft_exportsize(t_export *lst)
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

void	ft_swap_export(t_export *now_list, t_export *next_list)
{
	char	*swap_str;

	swap_str = now_list -> key;
	now_list -> key = next_list -> key;
	next_list -> key = swap_str;
	swap_str = now_list -> value;
	now_list -> value = next_list -> value;
	next_list -> value = swap_str;
}

void	ft_sort_export(t_export *export)
{
	t_export	*now_list;
	t_export	*next_list;
	int			list_size;

	now_list = export;
	list_size = ft_exportsize(export);
	while (0 < list_size)
	{
		now_list = export;
		next_list = now_list -> next;
		while (next_list != NULL)
		{
			if (ft_strcmp(now_list -> key, next_list -> key) > 0)
				ft_swap_export(now_list, next_list);
			now_list = next_list;
			next_list = now_list -> next;
		}
		list_size--;
	}
}

void	ft_init_export(t_export **export, t_env *envp)
{
	t_export	*now_list;
	t_export	*new_list;

	while (envp != NULL)
	{
		if (ft_strcmp(envp -> key, "?") != 0)
		{
			new_list = (t_export *)malloc(sizeof(t_export));
			if (new_list == NULL)
			{
				ft_exportclear(export, free);
				*export = NULL;
				return ;
			}
			new_list -> key = ft_strdup(envp -> key);
			new_list -> value = ft_strdup(envp -> value);
			new_list -> next = NULL;
			if (*export == NULL)
				*export = new_list;
			else
				now_list -> next = new_list;
			now_list = new_list;
		}
		envp = envp -> next;
	}
}
