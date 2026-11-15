#include "minishell.h"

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

char	*ft_strappend(char *s1, char *s2)
{
	char	*append;

	append = ft_strjoin(s1, s2);
	free(s1);
	return (append);
}

char	**ft_assign_op_split(char *content)
{
	char	*assign_op;
	char	**key_value;
	int		len;

	assign_op = ft_strchr(content, '=');
	if (content == NULL || assign_op == NULL)
		return (NULL);
	len = ft_strlen(content);
	key_value = (char **)malloc(sizeof(char *) * 3);
	key_value[0] = ft_substr(content, 0, assign_op - content);
	key_value[1] = ft_substr(content, assign_op - content + 1, \
						len - (content - assign_op + 1));
	key_value[2] = NULL;
	return (key_value);
}
