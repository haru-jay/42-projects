/* ************************************************************************** */
/*                                                                            */
/*                                                        :::      ::::::::   */
/*   ft_printf.h                                        :+:      :+:    :+:   */
/*                                                    +:+ +:+         +:+     */
/*                                                +#+#+#+#+#+   +#+           */
/*                                                                            */
/* ************************************************************************** */

#ifndef FT_PRINTF_H
# define FT_PRINTF_H

# include <string.h>
# include <stdint.h>
# include <stdlib.h>
# include <unistd.h>
# include <stdarg.h>
# include "./libft/libft.h"

int	ft_printf_d(int d);
int	ft_printf_c(int c);
int	ft_printf_p(void *str);
int	ft_printf_s(char *str);
int	ft_printf_u(unsigned int n);
int	ft_printf_capx(int x);
int	ft_printf_x(int x);
int	ft_printf(const char *format, ...);

#endif