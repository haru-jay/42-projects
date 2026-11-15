#include "cub3d.h"

char	*ft_get_next_line(int fd)
{
	char	*line;
	char	*line_rid_n;
	char	*n_ptr;

	line = get_next_line(fd);
	if (line == NULL)
		return (NULL);
	n_ptr = ft_strchr(line, '\n');
	if (n_ptr)
	{
		line_rid_n = ft_substr(line, 0, ft_strlen(line) - 1);
		free(line);
		return (line_rid_n);
	}
	else
		return (line);
}

int	ft_strcmp(const char *s1, const char *s2)
{
	size_t	idx;

	idx = 0;
	while (s1[idx] != '\0' && s2[idx] != '\0')
	{
		if (s1[idx] != s2[idx])
			return ((unsigned char) s1[idx] - (unsigned char) s2[idx]);
		idx++;
	}
	if (s1[idx] == '\0' && s2[idx] == '\0')
		return (0);
	else
		return ((unsigned char) s1[idx] - (unsigned char) s2[idx]);
}

int	ft_strptrlen(char **strptr)
{
	int	len;

	len = 0;
	while (strptr[len])
		len++;
	return (len);
}
