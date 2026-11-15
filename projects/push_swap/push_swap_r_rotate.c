/* ************************************************************************** */
/*                                                                            */
/*                                                        :::      ::::::::   */
/*   push_swap_r_rotate.c                               :+:      :+:    :+:   */
/*                                                    +:+ +:+         +:+     */
/*                                                +#+#+#+#+#+   +#+           */
/*                                                                            */
/* ************************************************************************** */

#include "push_swap.h"

void	r_rotate(t_stack **head)
{
	t_stack	*prev_tail;
	t_stack	*new_tail;

	if (*head == NULL || (*head)->next == NULL)
		return ;
	prev_tail = *head;
	while (prev_tail->next != NULL)
	{
		new_tail = prev_tail;
		prev_tail = prev_tail->next;
	}
	prev_tail->next = *head;
	new_tail->next = NULL;
	*head = prev_tail;
}

void	r_rotate_a(t_stack **head)
{
	r_rotate(head);
	write(1, "rra\n", 4);
}

void	r_rotate_b(t_stack **head)
{
	r_rotate(head);
	write(1, "rrb\n", 4);
}

void	r_rotate_ab(t_stack **list_a, t_stack **list_b)
{
	r_rotate(list_a);
	r_rotate(list_b);
	write(1, "rrr\n", 4);
}
