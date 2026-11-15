/* ************************************************************************** */
/*                                                                            */
/*                                                        :::      ::::::::   */
/*   push_swap_fc2.c                                    :+:      :+:    :+:   */
/*                                                    +:+ +:+         +:+     */
/*                                                +#+#+#+#+#+   +#+           */
/*                                                                            */
/* ************************************************************************** */

#include "push_swap.h"

void	rotate(t_stack **head)
{
	t_stack	*tail;

	if (*head == NULL || (*head)->next == NULL)
		return ;
	tail = *head;
	while (tail->next != NULL)
		tail = tail->next;
	tail->next = *head;
	*head = (*head)->next;
	tail->next->next = NULL;
}

void	rotate_a(t_stack **head)
{
	rotate(head);
	write (1, "ra\n", 3);
}

void	rotate_b(t_stack **head)
{
	rotate(head);
	write (1, "rb\n", 3);
}

void	rotate_ab(t_stack **list_a, t_stack **list_b)
{
	rotate(list_a);
	rotate(list_b);
	write(1, "rr\n", 3);
}
