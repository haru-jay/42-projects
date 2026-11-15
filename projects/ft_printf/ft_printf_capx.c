/* ************************************************************************** */
/*                                                                            */
/*                                                        :::      ::::::::   */
/*   ft_printf_X.c                                      :+:      :+:    :+:   */
/*                                                    +:+ +:+         +:+     */
/*                                                +#+#+#+#+#+   +#+           */
/*                                                                            */
/* ************************************************************************** */

#include "ft_printf.h"

static void	ft_putnbr_hex(unsigned int n)
{
	char	*hex_digits;

	hex_digits = "0123456789ABCDEF";
	if (n >= 16)
		ft_putnbr_hex(n / 16);
	write(1, &hex_digits[n % 16], 1);
}

static int	count_len(unsigned int x)
{
	int	len;

	len = 0;
	if (x == 0)
		return (1);
	while (x)
	{
		x /= 16;
		len++;
	}
	return (len);
}

int	ft_printf_capx(int x)
{
	unsigned int	unsigned_num;
	int				len;

	unsigned_num = (unsigned int)x;
	ft_putnbr_hex((unsigned_num));
	len = count_len(unsigned_num);
	return (len);
}
