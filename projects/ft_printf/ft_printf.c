/* ************************************************************************** */
/*                                                                            */
/*                                                        :::      ::::::::   */
/*   ft_printf.c                                        :+:      :+:    :+:   */
/*                                                    +:+ +:+         +:+     */
/*                                                +#+#+#+#+#+   +#+           */
/*                                                                            */
/* ************************************************************************** */

#include "ft_printf.h"

int	ft_printf_define(va_list ap, const char *format)
{
	int	len;

	len = -1;
	if (*format == 'c')
		len = ft_printf_c(va_arg(ap, int));
	else if (*format == 's')
		len = ft_printf_s(va_arg(ap, char *));
	else if (*format == 'p')
		len = ft_printf_p(va_arg(ap, void *));
	else if (*format == 'd' || *format == 'i')
		len = ft_printf_d(va_arg(ap, int));
	else if (*format == 'u')
		len = ft_printf_u(va_arg(ap, unsigned int));
	else if (*format == 'x')
		len = ft_printf_x(va_arg(ap, int));
	else if (*format == 'X')
		len = ft_printf_capx(va_arg(ap, int));
	else if (*format == '%')
	{
		write(1, "%", 1);
		len = 1;
	}
	if (len == -1)
		va_end(ap);
	return (len);
}

int	ft_printf(const char *format, ...)
{
	va_list	ap;
	int		len;
	int		i;

	len = 0;
	va_start(ap, format);
	while (format && *format)
	{
		if (*format == '%')
		{
			format++;
			i = ft_printf_define(ap, format);
			if (i == -1)
				return (-1);
			len += i;
		}
		else
		{
			write(1, format, 1);
			len++;
		}
		format++;
	}
	va_end(ap);
	return (len);
}
