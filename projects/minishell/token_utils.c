#include "minishell.h"

t_token	*ft_token_lstnew(char *content)
{
	t_token	*new_list;

	new_list = NULL;
	new_list = (t_token *)malloc(sizeof(t_token));
	if (!new_list)
		return (NULL);
	new_list->content = ft_strdup(content);
	new_list->type = 1;
	new_list->idx = 1;
	new_list->masking = 0;
	new_list->prev = NULL;
	new_list->next = NULL;
	new_list->tail = NULL;
	return (new_list);
}

void	ft_token_lstadd_back(t_token **lst, t_token *new)
{
	t_token	*last;

	if (lst)
	{
		if (*lst)
		{
			last = ft_token_lstlast(*lst);
			last->next = new;
			new->prev = last;
		}
		else
			*lst = new;
	}
}

t_token	*ft_token_lstlast(t_token *lst)
{
	while (lst)
	{
		if (!lst->next)
			return (lst);
		lst = lst->next;
	}
	return (lst);
}

int	ft_token_s_type(t_token *lst, int type)
{
	while (lst)
	{
		if (lst->type == type)
			return (lst->idx);
		lst = lst->next;
	}
	return (0);
}

void	ft_token_lstclear(t_token **lst, void (*del)(void*))
{
	t_token	*tmp;

	if (!lst || !*lst)
		return ;
	while (*lst)
	{
		tmp = (*lst)->next;
		if (del)
			del((*lst)->content);
		free(*lst);
		*lst = tmp;
	}
}
