#include "minishell.h"

t_env	*ft_envnew(char *content)
{
	t_env	*new_list;
	char	**key_value;

	new_list = (t_env *)malloc(sizeof(t_env));
	if (!new_list)
		return (NULL);
	key_value = ft_assign_op_split(content);
	new_list -> key = ft_strdup(key_value[0]);
	new_list -> value = ft_strdup(key_value[1]);
	new_list -> next = NULL;
	ft_free_vector(key_value);
	return (new_list);
}

void	ft_envdelone(t_env *lst, void (*del)(void*))
{
	if (!del)
		return ;
	if (lst)
	{
		del(lst -> key);
		del(lst -> value);
		del(lst);
	}
}

void	ft_envclear(t_env **lst, void (*del)(void*))
{
	t_env	*tmp;

	if (!lst || !del || !*lst)
		return ;
	while (*lst)
	{
		tmp = (*lst)->next;
		ft_envdelone(*lst, del);
		*lst = tmp;
	}
}

t_env	*ft_envlast(t_env *lst)
{
	while (lst)
	{
		if (!lst->next)
			return (lst);
		lst = lst->next;
	}
	return (lst);
}

void	ft_envadd_back(t_env **lst, t_env *new)
{
	t_env	*last;

	if (lst)
	{
		if (*lst)
		{
			last = ft_envlast(*lst);
			last->next = new;
		}
		else
			*lst = new;
	}
}
