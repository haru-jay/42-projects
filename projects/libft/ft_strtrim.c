/* ************************************************************************** */
/*                                                                            */
/*                                                        :::      ::::::::   */
/*   ft_strtrim.c                                       :+:      :+:    :+:   */
/*                                                    +:+ +:+         +:+     */
/*                                                +#+#+#+#+#+   +#+           */
/*                                                                            */
/* ************************************************************************** */

#include "libft.h"

char	*ft_strtrim(char const *s1, char const *set)
{
	char	*result;
	size_t	s_p;
	size_t	e_p;

	result = NULL;
	if (s1 != NULL && set != NULL)
	{
		s_p = 0;
		e_p = ft_strlen(s1);
		while (s1[s_p] && ft_strchr(set, s1[s_p]))
			s_p++;
		while (s1[e_p - 1] && ft_strchr(set, s1[e_p - 1]) && s_p < e_p)
			e_p--;
		result = (char *)malloc(sizeof(char) * (e_p - s_p + 1));
		if (result)
		{
			ft_memcpy(result, &s1[s_p], e_p - s_p);
			result[e_p - s_p] = '\0';
		}
	}
	return (result);
}
