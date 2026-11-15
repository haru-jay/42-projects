/* ************************************************************************** */
/*                                                                            */
/*                                                        :::      ::::::::   */
/*   ft_printf_p.c                                      :+:      :+:    :+:   */
/*                                                    +:+ +:+         +:+     */
/*                                                +#+#+#+#+#+   +#+           */
/*                                                                            */
/* ************************************************************************** */

#include "ft_printf.h"

static void	ft_puthex(unsigned long long num)
{
	char	*hex;

	hex = "0123456789abcdef";
	if (num >= 16)
		ft_puthex(num / 16);
	ft_putchar_fd(hex[num % 16], 1);
}

int	ft_printf_p(void *str)
{
	int					len;
	unsigned long long	add;
	unsigned long long	tmp;

	if (str == 0)
	{
		write(1, "(nil)", 5);
		return (5);
	}
	len = 2;
	add = (unsigned long long)str;
	write(1, "0x", 2);
	ft_puthex(add);
	tmp = add;
	while (tmp)
	{
		tmp /= 16;
		len++;
	}
	return (len);
}
