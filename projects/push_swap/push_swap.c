/* ************************************************************************** */
/*                                                                            */
/*                                                        :::      ::::::::   */
/*   push_swap.c                                        :+:      :+:    :+:   */
/*                                                    +:+ +:+         +:+     */
/*                                                +#+#+#+#+#+   +#+           */
/*                                                                            */
/* ************************************************************************** */

#include "push_swap.h"

int	main(int argc, char **argv)
{
	t_main	main;
	t_stack	*list_a;
	t_stack	*list_b;

	list_a = NULL;
	list_b = NULL;
	main = (t_main){NULL, NULL, NULL, 0, 1, 0, 0, 0, 0, 0};
	if (argc < 2)
		error_flag(1);
	error_checker(argv, &main);
	ft_sp_wd(&main);
	list_a = lst_input(&main, list_a);
	set_index(list_a, main.cnt);
	ps_sort(main.cnt, &list_a, &list_b);
	ps_lstclear(&list_a);
	ps_lstclear(&list_b);
	return (0);
}
