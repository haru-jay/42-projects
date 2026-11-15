#include "minishell.h"

void	ft_normalization(t_token **tokens, char *cmd, t_env *envp)
{
	char	**cmd_list;
	char	*cmd_copy;
	char	*cmd_copy2;

	cmd_copy = ft_strdup(cmd);
	free(cmd);
	cmd_copy = ft_replace_env(cmd_copy, envp, 0, 0);
	if (cmd_copy == NULL)
		return ;
	if (cmd_copy[0] == '\0')
	{
		free(cmd_copy);
		return ;
	}
	ft_normalization_trans_space(cmd_copy, 0);
	cmd_copy2 = ft_normalization_add_space(cmd_copy, 0, 0);
	cmd_list = ft_split(cmd_copy2, ' ');
	free(cmd_copy2);
	ft_quote_inner_space(cmd_list);
	ft_quote_delete(cmd_list);
	ft_init_tokens(tokens, cmd_list);
	ft_free_vector(cmd_list);
}

void	ft_normalization_trans_space(char *cmd, int i)
{
	char	q;

	while (cmd[i] != '\0')
	{
		if ((cmd[i] == '\'' || cmd[i] == '\"') && cmd[i + 1] != '\0')
		{
			q = cmd[i];
			i++;
			while (cmd[i] != '\0' && cmd[i] != q)
			{
				if (cmd[i] == ' ')
					cmd[i] = 31;
				else if (cmd[i] == '\\')
					i += 2;
				else
					i++;
			}
		}
		i++;
	}
}

char	*ft_normalization_add_space(char *cmd, int i, char q)
{
	while (cmd[i] != '\0')
	{
		if ((cmd[i] == '\'' || cmd[i] == '\"') && cmd[i + 1] != '\0')
		{
			q = cmd[i++];
			while (cmd[i] != '\0' && cmd[i] != q)
			{
				if (cmd[i] == '\\')
					i++;
				i++;
			}
		}
		else if (cmd[i] == '|' || cmd[i] == '>' || cmd[i] == '<')
		{
			if (cmd[i + 1] != '\0' && (cmd[i + 1] == '>' || cmd[i + 1] == '<'))
				cmd = ft_add_space_two(cmd, i++);
			else
				cmd = ft_add_space_one(cmd, i);
			i += 2;
		}
		else
			i++;
	}
	return (cmd);
}

char	*ft_add_space_one(char *str, size_t index)
{
	char	*new_str;
	size_t	i;
	size_t	j;

	new_str = (char *)malloc(sizeof(char) * (ft_strlen(str) + 3));
	if (!new_str)
		return (NULL);
	i = 0;
	j = 0;
	while (str[j] != '\0')
	{
		if (j == index)
		{
			new_str[i++] = ' ';
			new_str[i++] = str[j++];
			new_str[i++] = ' ';
		}
		else
			new_str[i++] = str[j++];
	}
	new_str[i] = '\0';
	free(str);
	return (new_str);
}

char	*ft_add_space_two(char *str, size_t index)
{
	char	*new_str;
	size_t	i;
	size_t	j;

	new_str = (char *)malloc(sizeof(char) * (ft_strlen(str) + 3));
	if (!new_str)
		return (NULL);
	i = 0;
	j = 0;
	while (str[j] != '\0')
	{
		if (j == index)
		{
			new_str[i++] = ' ';
			new_str[i++] = str[j++];
			new_str[i++] = str[j++];
			new_str[i++] = ' ';
		}
		else
			new_str[i++] = str[j++];
	}
	new_str[i] = '\0';
	free(str);
	return (new_str);
}
