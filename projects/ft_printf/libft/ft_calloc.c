/* ************************************************************************** */
/*                                                                            */
/*                                                        :::      ::::::::   */
/*   ft_calloc.c                                        :+:      :+:    :+:   */
/*                                                    +:+ +:+         +:+     */
/*                                                +#+#+#+#+#+   +#+           */
/*                                                                            */
/* ************************************************************************** */

#include "libft.h"
#define _MAX -1

void	*ft_calloc(size_t nmemb, size_t size)
{
	void	*tmp;

	if (nmemb == 0 || size == 0)
		return (malloc(0));
	if (nmemb > _MAX / size)
		return (NULL);
	tmp = (void *)malloc(nmemb * size);
	if (tmp == 0)
		return (NULL);
	ft_bzero(tmp, (nmemb * size));
	return (tmp);
}
