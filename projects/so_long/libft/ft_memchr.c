/* ************************************************************************** */
/*                                                                            */
/*                                                        :::      ::::::::   */
/*   ft_memchr.c                                        :+:      :+:    :+:   */
/*                                                    +:+ +:+         +:+     */
/*                                                +#+#+#+#+#+   +#+           */
/*                                                                            */
/* ************************************************************************** */

#include <stdlib.h>

void	*ft_memchr(const void *buf, int c, size_t count)
{
	unsigned char	*s;

	s = (unsigned char *)buf;
	while (count-- > 0)
	{
		if (*s == (unsigned char)c)
			return (s);
		s++;
	}
	return (0);
}
