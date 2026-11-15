/* ************************************************************************** */
/*                                                                            */
/*                                                        :::      ::::::::   */
/*   ps_node_tool.c                                     :+:      :+:    :+:   */
/*                                                    +:+ +:+         +:+     */
/*                                                +#+#+#+#+#+   +#+           */
/*                                                                            */
/* ************************************************************************** */

#include "push_swap.h"

t_stack	*ps_lstnew(int content)
{
	t_stack	*new_stack;

	new_stack = NULL;
	new_stack = (t_stack *)malloc(sizeof(t_stack));
	if (!new_stack)
		return (NULL);
	new_stack->content = content;
	new_stack->index = 0;
	new_stack->next = NULL;
	return (new_stack);
}

void	ps_lstadd_back(t_stack **lst, t_stack *new)
{
	t_stack	*last;

	if (lst)
	{
		if (*lst)
		{
			last = ps_lstlast(*lst);
			last->next = new;
		}
		else
			*lst = new;
	}
}

t_stack	*ps_lstlast(t_stack *lst)
{
	while (lst)
	{
		if (!lst->next)
			return (lst);
		lst = lst->next;
	}
	return (lst);
}

void	ps_lstclear(t_stack **lst)
{
	t_stack	*tmp;

	if (!lst || !*lst)
		return ;
	while (*lst)
	{
		tmp = *lst;
		*lst = (*lst)->next;
		free(tmp);
	}
}

t_stack	*lst_input(t_main *main, t_stack *list_a)
{
	t_stack	*tmp;

	tmp = 0;
	while (main->cnt > main->k)
	{
		tmp = ps_lstnew((int)(intptr_t)main->arr[main->k]);
		if (!tmp)
		{
			if (main->k > 0)
				ps_lstclear(&list_a);
			free(main->arr);
			error_flag(2);
		}
		ps_lstadd_back(&list_a, tmp);
		main->k++;
	}
	free(main->arr);
	return (list_a);
}
