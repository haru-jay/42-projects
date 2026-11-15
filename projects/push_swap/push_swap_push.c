/* ************************************************************************** */
/*                                                                            */
/*                                                        :::      ::::::::   */
/*   push_swap_push.c                                   :+:      :+:    :+:   */
/*                                                    +:+ +:+         +:+     */
/*                                                +#+#+#+#+#+   +#+           */
/*                                                                            */
/* ************************************************************************** */

#include "push_swap.h"

void	push(t_stack **list_from, t_stack **list_to)
{
	t_stack	*tmp;

	if (list_from == NULL || *list_from == NULL)
		return ;
	tmp = *list_from;
	*list_from = (*list_from)->next;
	if (list_to == NULL)
		*list_to = tmp;
	else
	{
		tmp->next = *list_to;
		*list_to = tmp;
	}
}

void	push_a(t_stack **list_a, t_stack **list_b)
{
	push(list_b, list_a);
	write(1, "pa\n", 3);
}

void	push_b(t_stack **list_a, t_stack **list_b)
{
	push(list_a, list_b);
	write(1, "pb\n", 3);
}
