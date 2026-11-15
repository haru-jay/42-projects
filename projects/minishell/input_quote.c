#include "minishell.h"

void	ft_quote_delete(char **cmd_list)
{
	char	*str;

	while (*cmd_list != NULL)
	{
		if (ft_check(*cmd_list))
		{
			cmd_list++;
			continue ;
		}
		str = ft_inner_quote_change_del(*cmd_list);
		free(*cmd_list);
		*cmd_list = str;
		ft_quote_return(*cmd_list);
		cmd_list++;
	}
}

char	*ft_inner_quote_change_del(char *cmd_list)
{
	char	*point;
	char	*res;
	char	*re;

	res = ft_strdup(cmd_list);
	while (ft_strnstr(res, "\\\\", ft_strlen(res)) != NULL)
	{
		point = ft_strnstr(res, "\\\\", ft_strlen(res));
		*point = 28;
		*(point + 1) = 29;
	}
	while (ft_strnstr(res, "\\\"", ft_strlen(res)) != NULL)
	{
		point = ft_strnstr(res, "\\\"", ft_strlen(res));
		*point = 28;
		*(point + 1) = 31;
	}
	while (ft_strnstr(res, "\\\'", ft_strlen(res)) != NULL)
	{
		point = ft_strnstr(res, "\\\'", ft_strlen(res));
		*point = 28;
		*(point + 1) = 30;
	}
	re = ft_quote_delete_all(res);
	return (re);
}

void	ft_quote_return(char *cmd_list)
{
	int		i;

	i = 0;
	while (cmd_list[i] != '\0')
	{
		if (cmd_list[i] == 31)
			cmd_list[i] = '\"';
		if (cmd_list[i] == 30)
			cmd_list[i] = '\'';
		if (cmd_list[i] == 29)
			cmd_list[i] = '\\';
		i++;
	}
}

char	*ft_quote_delete_all(char *cmd)
{
	char	*res;
	int		len;
	int		i;

	i = 0;
	len = 0;
	while (cmd[i] != '\0')
	{
		if (cmd[i] != '\'' || cmd[i] != '\"' || cmd[i] != 28)
			len++;
		i++;
	}
	res = (char *)malloc(sizeof(char) * (len + 1));
	i = 0;
	len = 0;
	while (cmd[len] != '\0')
	{
		if (cmd[len] != '\'' && cmd[len] != '\"' && cmd[len] != 28)
			res[i++] = cmd[len];
		len++;
	}
	res[i] = '\0';
	free(cmd);
	return (res);
}

int	ft_check(char *cmd)
{
	if (ft_strnstr(cmd, "\"|\"", 3) == NULL \
		|| ft_strnstr(cmd, "\'|\'", 3) == NULL)
		return (1);
	if (ft_strnstr(cmd, "\">\"", 3) == NULL \
		|| ft_strnstr(cmd, "\'>\'", 3) == NULL)
		return (1);
	if (ft_strnstr(cmd, "\"<\"", 3) == NULL \
		|| ft_strnstr(cmd, "\'<\'", 3) == NULL)
		return (1);
	if (ft_strnstr(cmd, "\">>\"", 4) == NULL \
		|| ft_strnstr(cmd, "\'>>\'", 4) == NULL)
		return (1);
	if (ft_strnstr(cmd, "\"<<\"", 4) == NULL \
		|| ft_strnstr(cmd, "\'<<\'", 4) == NULL)
		return (1);
	return (0);
}
