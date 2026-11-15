#include "minishell.h"

int	ft_isalnum_under(int c)
{
	if ((c <= 'Z' && c >= 'A') || (c <= 'z' && c >= 'a') \
		|| (c <= '9' && c >= '0') || (c == '_') || (c == '?'))
		return (1);
	return (0);
}

char	*ft_env_checker(t_env *envp, char *cmd, int start, int end)
{
	char	*value;
	char	*key;
	char	*tmp;

	if (end == start)
		return (ft_strdup("$"));
	key = ft_substr(cmd, start, end - start);
	if (*key == '?')
	{
		value = ft_getenv(envp, "?");
		tmp = ft_substr(cmd, start + 1, end - start);
		value = ft_strjoin(value, tmp);
		free(tmp);
		free(key);
		return (value);
	}
	else
		value = ft_getenv(envp, key);
	if (value == NULL)
		value = ft_strdup("");
	else
		value = ft_strdup(value);
	free(key);
	return (value);
}

char	*ft_append_str(char *left, char *append, char *right)
{
	char	*new_str;

	new_str = ft_strjoin(left, append);
	new_str = ft_strappend(new_str, right);
	free(left);
	free(append);
	free(right);
	return (new_str);
}

char	*ft_div_str(char *str, int start, int end, t_env *envp)
{
	char	**str_split;
	char	*new_str;
	int		len;

	len = 0;
	str_split = (char **)malloc(sizeof(char *) * 3);
	if (!str_split)
		return (NULL);
	len = ft_strlen(str);
	str_split[0] = ft_substr(str, 0, start - 1);
	str_split[1] = ft_env_checker(envp, str, start, end);
	str_split[2] = ft_substr(str, end, len - end);
	new_str = ft_append_str(str_split[0], str_split[1], str_split[2]);
	free(str_split);
	free(str);
	return (new_str);
}

char	*ft_replace_env(char *cmd, t_env *envp, int i, int start)
{
	int		len;
	char	*value;

	len = 0;
	while (cmd[i] != '\0')
	{
		i = ft_skip_quote(cmd, i);
		if (cmd[i] == '$')
		{
			start = ++i;
			while (cmd[i] != '\0' && ft_isalnum_under(cmd[i]))
				i++;
			value = ft_env_checker(envp, cmd, start, i);
			if (value != NULL)
			{
				len = ft_strlen(value);
				free(value);
			}
			cmd = ft_div_str(cmd, start, i, envp);
			i = start + len - 2;
		}
		i++;
	}
	return (cmd);
}
