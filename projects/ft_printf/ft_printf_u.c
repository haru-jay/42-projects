/* ************************************************************************** */
/*                                                                            */
/*                                                        :::      ::::::::   */
/*   ft_printf_u.c                                      :+:      :+:    :+:   */
/*                                                    +:+ +:+         +:+     */
/*                                                +#+#+#+#+#+   +#+           */
/*                                                                            */
/* ************************************************************************** */

#include "ft_printf.h"

static void	ft_putnbr_fdu(unsigned long long t, int fd)
{
	if (t > 9)
	{
		ft_putnbr_fdu((t / 10), fd);
		ft_putchar_fd((t % 10 + '0'), fd);
	}
	else
		ft_putchar_fd((t + '0'), fd);
}

int	ft_printf_u(unsigned int n)
{
	unsigned long long	nb;
	unsigned long long	tmp;
	int					len;

	nb = (unsigned long long)n;
	tmp = nb;
	len = 0;
	ft_putnbr_fdu(nb, 1);
	if (tmp == 0)
		return (1);
	while (tmp)
	{
		tmp /= 10;
		len++;
	}
	return (len);
}
