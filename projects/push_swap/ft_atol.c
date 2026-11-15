/* ************************************************************************** */
/*                                                                            */
/*                                                        :::      ::::::::   */
/*   ft_atol.c                                          :+:      :+:    :+:   */
/*                                                    +:+ +:+         +:+     */
/*                                                +#+#+#+#+#+   +#+           */
/*                                                                            */
/* ************************************************************************** */

#include "push_swap.h"

long long	ft_atol(const char *str)
{
	t_atol	at;

	at = (t_atol){0, 0, 0, 1, 0, 0};
	while (str[at.i] == 32 || (str[at.i] >= 9 && str[at.i] <= 13))
		at.i++;
	if ((str[at.i] == 43 || str[at.i] == 45) && str[at.i])
	{
		if (str[at.i] == 45)
			at.minus *= -1;
		at.i++;
	}
	if ((str[at.i] == 43 || str[at.i] == 45) && str[at.i])
		return (2147483648);
	while (str[at.i] && str[at.i] >= 48 && str[at.i] <= 57)
	{
		at.num *= 10;
		at.num += str[at.i] - 48;
		at.i++;
	}
	at.resl = at.minus * at.num;
	if (at.resl > INT_MAX || at.resl < INT_MIN)
		return (2147483648);
	at.res = (int)at.resl;
	return (at.res);
}
