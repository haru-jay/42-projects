/* ************************************************************************** */
/*                                                                            */
/*                                                        :::      ::::::::   */
/*   push_swap.h                                        :+:      :+:    :+:   */
/*                                                    +:+ +:+         +:+     */
/*                                                +#+#+#+#+#+   +#+           */
/*                                                                            */
/* ************************************************************************** */

#ifndef PUSH_SWAP_H
# define PUSH_SWAP_H

# include <unistd.h>
# include <stdlib.h>
# include <limits.h>
# include "./libft/libft.h"

typedef struct s_main
{
	char		**tmp;
	char		*str;
	char		*str_tmp;
	int			value;
	int			idx;
	int			j;
	int			k;
	int			cnt;
	long long	error;
	int			*arr;
}	t_main;

typedef struct s_atol
{
	long long	i;
	long long	num;
	long long	resl;
	int			minus;
	int			res;
	size_t		flag;
}	t_atol;

typedef struct s_stack
{
	int				content;
	int				index;
	struct s_stack	*next;
}					t_stack;

void		swap(t_stack **head);
void		swap_a(t_stack **a);
void		swap_b(t_stack **b);
void		swap_ab(t_stack **a, t_stack **b);

void		rotate(t_stack **head);
void		rotate_a(t_stack **head);
void		rotate_b(t_stack **head);
void		rotate_ab(t_stack **list_a, t_stack **list_b);

void		r_rotate(t_stack **head);
void		r_rotate_a(t_stack **head);
void		r_rotate_b(t_stack **head);
void		r_rotate_ab(t_stack **list_a, t_stack **list_b);

void		push(t_stack **stack_from, t_stack **stack_to);
void		push_a(t_stack **stack_a, t_stack **stack_b);
void		push_b(t_stack **stack_a, t_stack **stack_b);

long long	ft_atol(const char *str);

//push_swap_util.c
void		error_flag(int error);
void		error_checker(char **argv, t_main *main);
void		ft_sp_wd(t_main *main);
void		error_checker_same_digit(t_main *main);
void		free_str(char **str);

//ps_node_tool.c
t_stack		*ps_lstnew(int content);
void		ps_lstadd_back(t_stack **lst, t_stack *new);
t_stack		*ps_lstlast(t_stack *lst);
void		ps_lstclear(t_stack **lst);
t_stack		*lst_input(t_main *main, t_stack *list_a);

//push_swap_sort_util.c
int			sort_flag(t_stack **head);
int			find_biggest(t_stack *head);
int			find_bits(int biggest_nbr);
void		set_index(t_stack *head, int link_size);

//push_swap_sort.c
void		ps_sort(int cnt, t_stack **list_a, t_stack **list_b);
void		sort_three(t_stack **head);
void		sort_five(t_stack **list_a, t_stack **list_b, int cnt);
void		radix_sort(t_stack **stack_a, t_stack **stack_b);
#endif
