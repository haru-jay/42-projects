/* ************************************************************************** */
/*                                                                            */
/*                                                        :::      ::::::::   */
/*   get_next_line.c                                    :+:      :+:    :+:   */
/*                                                    +:+ +:+         +:+     */
/*                                                +#+#+#+#+#+   +#+           */
/*                                                                            */
/* ************************************************************************** */

#include "libft.h"
#ifndef BUFFER_SIZE
# define BUFFER_SIZE 1
#endif

char	*ft_get_line(char *backup)
{
	int		i;
	int		n;
	char	*line;

	i = 0;
	if (*backup == '\0')
		return (NULL);
	n = 0;
	while (backup[n] != '\n' && backup[n] != '\0')
		n++;
	line = (char *)malloc(sizeof(char) * (n + 2));
	if (!line)
	{
		free(backup);
		return (NULL);
	}
	while (backup[i] != '\n' && backup[i] != '\0')
	{
		line[i] = backup[i];
		i++;
	}
	if (backup[i] == '\n')
		line[i++] = '\n';
	line[i] = '\0';
	return (line);
}

char	*ft_get_backup(char *backup)
{
	int		n;
	int		len;
	char	*new;

	n = 0;
	while (backup[n] != '\n' && backup[n] != '\0')
		n++;
	if (backup[n] == '\0')
	{
		free(backup);
		return (NULL);
	}
	len = gnl_strlen(backup);
	new = (char *)malloc(sizeof(char) * (len - n + 1));
	if (!new)
	{
		free(backup);
		return (NULL);
	}
	len = 0;
	while (backup[++n] != '\0')
		new[len++] = backup[n];
	new[len] = '\0';
	free(backup);
	return (new);
}

char	*ft_get_read_file(int fd, char *backup, char *buf, int n)
{
	char	*tmp;

	while (n != 0)
	{
		n = read(fd, buf, BUFFER_SIZE);
		if (n == -1)
		{
			free(backup);
			return (NULL);
		}
		buf[n] = '\0';
		tmp = backup;
		if (!tmp)
			tmp = gnl_strdup("");
		backup = gnl_strjoin(tmp, buf);
		if (!backup)
		{
			free(tmp);
			return (NULL);
		}
		free(tmp);
		if (gnl_strchr(backup, '\n') != NULL)
			break ;
	}
	return (backup);
}

char	*get_next_line(int fd)
{
	static char	*backup;
	char		*buf;
	char		*line;
	int			n;

	if (fd < 0 || BUFFER_SIZE <= 0)
	{
		if (backup)
			free(backup);
		return (NULL);
	}
	buf = (char *)malloc(sizeof(char) * (BUFFER_SIZE + 1));
	if (!buf)
		return (NULL);
	n = 1;
	backup = ft_get_read_file(fd, backup, buf, n);
	free(buf);
	if (!backup)
		return (NULL);
	line = ft_get_line(backup);
	backup = ft_get_backup(backup);
	return (line);
}
