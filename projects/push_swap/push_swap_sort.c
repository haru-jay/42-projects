/* ************************************************************************** */
/*                                                                            */
/*                                                        :::      ::::::::   */
/*   push_swap_sort.c                                   :+:      :+:    :+:   */
/*                                                    +:+ +:+         +:+     */
/*                                                +#+#+#+#+#+   +#+           */
/*                                                                            */
/* ************************************************************************** */

#include "push_swap.h"

void	ps_sort(int cnt, t_stack **list_a, t_stack **list_b)
{
	if (sort_flag(list_a) == 0 && cnt <= 3)
		sort_three(list_a);
	else if (sort_flag(list_a) == 0 && cnt <= 5)
		sort_five(list_a, list_b, cnt);
	else if (sort_flag(list_a) == 0 && cnt > 5)
		radix_sort(list_a, list_b);
	else
	{
		ps_lstclear(list_a);
		ps_lstclear(list_b);
	}
}

void	sort_three(t_stack **head)
{
	int	biggest;

	biggest = find_biggest(*head);
	if ((*head)->index == biggest)
		rotate_a(head);
	else if ((*head)->next->index == biggest)
		r_rotate_a(head);
	if ((*head)->index > (*head)->next->index)
		swap_a(head);
}

void	sort_five(t_stack **list_a, t_stack **list_b, int cnt)
{
	while (cnt--)
	{
		if ((*list_a)->index == 0 || (*list_a)->index == 1)
			push_b(list_a, list_b);
		else
			rotate_a(list_a);
	}
	sort_three(list_a);
	push_a(list_a, list_b);
	push_a(list_a, list_b);
	if ((*list_a)->index > (*list_a)->next->index)
		swap_a(list_a);
}

void	radix_sort(t_stack **list_a, t_stack **list_b)
{
	int	biggest_nbr;
	int	max_bits;
	int	i;
	int	j;

	biggest_nbr = find_biggest(*list_a);
	max_bits = find_bits(biggest_nbr);
	i = 0;
	while (i < max_bits)
	{
		j = 0;
		while (j <= biggest_nbr)
		{
			if (((*list_a)->index >> i) & 1)
				rotate_a (list_a);
			else
				push_b(list_a, list_b);
			j++;
		}
		while (*list_b)
			push_a(list_a, list_b);
		i++;
	}
}
