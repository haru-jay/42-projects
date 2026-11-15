/* ************************************************************************** */
/*                                                                            */
/*                                                        :::      ::::::::   */
/*   ft_split2.c                                        :+:      :+:    :+:   */
/*                                                    +:+ +:+         +:+     */
/*                                                +#+#+#+#+#+   +#+           */
/*                                                                            */
/* ************************************************************************** */

#include "libft.h"

static void	free_all(char **res, int i)
{
	while (i >= 0)
	{
		free(res[i]);
		i--;
	}
	free(res);
}

static size_t	ft_countword(char const *str, char c)
{
	size_t	count;

	if (!*str)
		return (0);
	count = 0;
	while (*str)
	{
		while (*str == c)
			str++;
		if (*str)
			count++;
		while (*str != c && *str)
			str++;
	}
	return (count);
}

static char	*ft_substr_free(char const *s, unsigned int start, size_t len)
{
	char	*res;
	size_t	i;

	i = 0;
	if (s == 0)
		return (0);
	if (start >= ft_strlen(s))
		start = ft_strlen(s);
	while (s[start + i] && i < len)
		i++;
	res = (char *)malloc(sizeof(char) * (i + 1));
	if (!res)
		return (NULL);
	res[i] = '\0';
	while (i--)
		res[i] = s[start + i];
	return (res);
}

static char	**ft_split2(char const *str, char c, int i, char **res)
{
	size_t	len;

	while (*str)
	{
		while (*str == c && *str)
			str++;
		if (*str)
		{
			if (!ft_strchr(str, c))
				len = ft_strlen(str);
			else
				len = ft_strchr(str, c) - str;
			res[i] = ft_substr_free(str, 0, len);
			if (res[i] == 0)
			{
				free_all(res, i);
				return (0);
			}
			str += len;
			i++;
		}
	}
	res[i] = NULL;
	return (res);
}

char	**ft_split(char const *str, char c)
{
	char	**res;
	int		i;

	res = (char **)malloc(sizeof(char *) * (ft_countword(str, c) + 1));
	if (!res || !str)
		return (0);
	i = 0;
	res = ft_split2(str, c, i, res);
	return (res);
}
