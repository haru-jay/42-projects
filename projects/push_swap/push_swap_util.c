/* ************************************************************************** */
/*                                                                            */
/*                                                        :::      ::::::::   */
/*   push_swap_util.c                                   :+:      :+:    :+:   */
/*                                                    +:+ +:+         +:+     */
/*                                                +#+#+#+#+#+   +#+           */
/*                                                                            */
/* ************************************************************************** */

#include "push_swap.h"

void	error_flag(int error)
{
	if (error == 1)
	{
		ft_printf("Error\n");
		exit(1);
	}
	if (error == 2)
	{
		ft_printf("Error\n");
		exit(1);
	}
	if (error == 3)
	{
		ft_printf("Error\n");
		exit(1);
	}
}

void	error_checker(char **argv, t_main *main)
{
	while (argv[main->idx] != NULL)
	{
		while (argv[main->idx][main->k] != '\0')
		{
			if (ft_isdigit(argv[main->idx][main->k]) == 1)
				main->error++;
			if (ft_isdigit(argv[main->idx][main->k]) != 1 && \
			argv[main->idx][main->k] != ' ' && argv[main->idx][main->k] != '-' \
			&& argv[main->idx][main->k] != '+')
				error_flag(3);
			main->k++;
		}
		if (main->error == 0)
			error_flag(3);
		if (main->str == NULL)
			main->str = ft_strdup("");
		main->str_tmp = ft_strjoin(main->str, " ");
		free(main->str);
		main->str = main->str_tmp;
		main->str_tmp = ft_strjoin(main->str, argv[main->idx]);
		free(main->str);
		main->str = main->str_tmp;
		main->k = 0;
		main->idx++;
	}
}

void	ft_sp_wd(t_main *main)
{
	main->tmp = ft_split(main->str, ' ');
	if (!main->tmp)
	{
		free(main->str);
		free_str(main->tmp);
		error_flag(1);
	}
	while (main->tmp[main->cnt] != NULL)
		main->cnt++;
	main->arr = (int *)malloc(sizeof(int) * main->cnt);
	while (main->cnt > main->j)
	{
		main->error = ft_atol(main->tmp[main->j]);
		if (main->error == 2147483648)
		{
			free(main->str);
			free_str(main->tmp);
			free(main->arr);
			error_flag(3);
		}
		main->arr[main->j] = main->error;
		main->j++;
	}
	free_str(main->tmp);
	error_checker_same_digit(main);
}

void	error_checker_same_digit(t_main *main)
{
	main->j = 0;
	while (main->j < main->cnt - 1)
	{
		main->k = main->j;
		while (main->k < main->cnt - 1)
		{
			main->k++;
			if (main->arr[main->j] == main->arr[main->k])
			{
				free(main->str);
				free(main->arr);
				error_flag(3);
			}
		}
		main->j++;
	}
	main->k = 0;
	free(main->str);
}

void	free_str(char **str)
{
	int	i;

	i = 0;
	while (str[i])
	{
		free(str[i]);
		i++;
	}
	free(str);
}
