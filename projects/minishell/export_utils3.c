#include "minishell.h"

void	ft_printf_export(t_export *export)
{
	while (export != NULL)
	{
		if (export -> value == NULL)
		{
			write(1, "declare -x ", 11);
			write(1, export -> key, ft_strlen(export -> key));
			write(1, "\n", 1);
		}
		else
		{
			write(1, "declare -x ", 11);
			write(1, export -> key, ft_strlen(export -> key));
			write(1, "=\"", 2);
			write(1, export -> value, ft_strlen(export -> value));
			write(1, "\"\n", 2);
		}
		export = export -> next;
	}
}

void	ft_exportdelone(t_export *lst, void (*del)(void*))
{
	if (!del)
		return ;
	if (lst)
	{
		del(lst -> key);
		if (lst -> value != NULL)
			del(lst -> value);
		del(lst);
	}
}

void	ft_exportclear(t_export **lst, void (*del)(void*))
{
	t_export	*tmp;

	if (!lst || !del || !*lst)
		return ;
	while (*lst)
	{
		tmp = (*lst)->next;
		ft_exportdelone(*lst, del);
		*lst = tmp;
	}
}

void	ft_delete_export(t_export **export, char *key)
{
	t_export	*now_list;
	t_export	*next_list;

	if (export == NULL || key == NULL)
		return ;
	now_list = *export;
	next_list = (*export)->next;
	if (ft_strcmp((*export)->key, key) == 0)
	{
		ft_exportdelone(*export, free);
		*export = next_list;
		return ;
	}
	while (next_list != NULL)
	{
		if (ft_strcmp(next_list -> key, key) == 0)
		{
			now_list -> next = next_list -> next;
			ft_exportdelone(next_list, free);
			return ;
		}
		now_list = next_list;
		next_list = next_list -> next;
	}
}
