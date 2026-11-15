#include "minishell.h"

void	ft_image(void)
{
	printf("\n\n");
	printf("███████╗██╗  ██╗███████╗██╗     ██╗       \t  ██╗  ██╗██████╗ \n");
	printf("██╔════╝██║  ██║██╔════╝██║     ██║       \t  ██║  ██║╚════██╗\n");
	printf("███████╗███████║█████╗  ██║     ██║       \t  ███████║ █████╔╝\n");
	printf("╚════██║██╔══██║██╔══╝  ██║     ██║       \t  ╚════██║██╔═══╝ \n");
	printf("███████║██║  ██║███████╗███████╗███████╗  \t       ██║███████╗\n");
	printf("╚══════╝╚═╝  ╚═╝╚══════╝╚══════╝╚══════╝  \t       ╚═╝╚══════╝\n");
	printf("                                                              \n");
	printf("██╗    ██╗███████╗\t██████╗  █████╗ ███╗   ██╗ ██████╗███████╗\n");
	printf("██║    ██║██╔════╝\t██╔══██╗██╔══██╗████╗  ██║██╔════╝██╔════╝\n");
	printf("██║ █╗ ██║█████╗  \t██║  ██║███████║██╔██╗ ██║██║     █████╗  \n");
	printf("██║███╗██║██╔══╝  \t██║  ██║██╔══██║██║╚██╗██║██║     ██╔══╝  \n");
	printf("╚███╔███╔╝███████╗\t██████╔╝██║  ██║██║ ╚████║╚██████╗███████╗\n");
	printf(" ╚══╝╚══╝ ╚══════╝\t╚═════╝ ╚═╝  ╚═╝╚═╝  ╚═══╝ ╚═════╝╚══════╝\n");
	printf("                  \t                                  \n  ······");
	printf("······································>>  42 MINISHELL\n\n\n");
}

void	ft_prompt_msg_host(char *value, char **prompt_msg)
{
	char	**str_split_slash;
	char	**str_split_dot;

	if (value == NULL)
	{
		value = "minishell";
		*prompt_msg = ft_strappend(*prompt_msg, value);
		*prompt_msg = ft_strappend(*prompt_msg, \
				"\001\033[0m:\033[1;37;42m\002");
	}
	else
	{
		str_split_slash = ft_split(value, '/');
		str_split_dot = ft_split(str_split_slash[1], '.');
		value = str_split_dot[0];
		*prompt_msg = ft_strappend(*prompt_msg, value);
		*prompt_msg = ft_strappend(*prompt_msg, \
				"\001\033[0m:\033[1;37;42m\002");
		ft_free_vector(str_split_slash);
		ft_free_vector(str_split_dot);
	}
}

char	*ft_prompt_msg_userhost(t_env *envp)
{
	char		*value;
	char		*prompt_msg;
	static char	*userhost;

	if (userhost == NULL)
	{
		prompt_msg = ft_strdup("\001\033[1;37;41m\002");
		value = ft_getenv(envp, "USER");
		prompt_msg = ft_strappend(prompt_msg, value);
		prompt_msg = ft_strappend(prompt_msg, "\001\033[0m@\033[1;37;44m\002");
		value = ft_getenv(envp, "SESSION_MANAGER");
		ft_prompt_msg_host(value, &prompt_msg);
		userhost = prompt_msg;
	}
	return (userhost);
}

char	*ft_prompt_msg_pwd(char *user_host)
{
	char	*value;
	char	*prompt_msg;

	prompt_msg = ft_strdup(user_host);
	value = ft_calloc(PATH_MAX, sizeof(char));
	if (value == NULL)
		return (NULL);
	getcwd(value, PATH_MAX);
	prompt_msg = ft_strappend(prompt_msg, value);
	prompt_msg = ft_strappend(prompt_msg, "\001$\033[0m\002 ");
	free(value);
	return (prompt_msg);
}

void	ft_prompt(t_env_vals *env_vals)
{
	t_token	*token_list;
	char	*prompt_msg;
	char	*user_host;
	char	*cmd;

	ft_image();
	user_host = ft_userhost(env_vals -> envp);
	while (1)
	{
		token_list = NULL;
		prompt_msg = ft_prompt_msg_pwd(user_host);
		cmd = readline(prompt_msg);
		free(prompt_msg);
		if (cmd == NULL)
			break ;
		if (ft_is_cmd_empty(cmd))
			continue ;
		add_history(cmd);
		if (ft_quote_unclosed(cmd) && ft_unprintable(cmd))
			ft_parsing(&token_list, env_vals, cmd);
	}
	ft_exportclear(&env_vals -> export, free);
	ft_envclear(&env_vals -> envp, free);
	ft_destory_std();
	free(user_host);
}
