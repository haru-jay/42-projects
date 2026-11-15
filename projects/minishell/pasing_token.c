#include "minishell.h"

void	ft_parsing(t_token **token, t_env_vals *env_vals, char *cmd)
{
	ft_normalization(token, cmd, env_vals->envp);
	if (*token == NULL)
		return ;
	ft_token_type(*token, env_vals);
	ft_token_quote_del(*token);
	ft_token_assign_tail(*token);
	ft_signal_change();
	ft_pipe_order(*token, env_vals, -1);
	ft_token_lstclear_reverse((*token)->tail, free);
	ft_signal_init();
}

void	ft_pipe_order(t_token *token, t_env_vals *env_vals, int pipe_fd)
{
	t_token		*local_left;
	t_token		*local_right;
	int			idx;

	if (ft_token_s_type(token, TOKEN_PIPE) != 0)
	{
		idx = ft_token_s_type(token, TOKEN_PIPE);
		ft_token_div(token, &local_left, &local_right, idx);
		if (idx == 1)
		{
			ft_check_pathname(token);
			return ;
		}
		ft_pipe(local_left, local_right, env_vals);
	}
	else
	{
		ft_redir_order(token, env_vals, pipe_fd);
		ft_wait(env_vals);
	}
}

void	ft_move_offset(t_token **head)
{
	while (*head && (*head)->type > 2)
		*head = (*head)->next;
}

void	ft_redir_loop(t_token *token, t_env_vals *env_vals, int pipe_fd)
{
	t_token	*head;
	int		*fds;

	head = token;
	ft_init_fds(&fds);
	if (ft_redir_loop_heredoc(token, fds, env_vals) == 1)
	{
		ft_repair_redir(fds);
		return ;
	}
	else if (ft_redir_loop_input(token, fds) == 1)
	{
		ft_repair_redir(fds);
		return ;
	}
	else if (ft_redir_loop_output(token, fds) == 1)
	{
		ft_repair_redir(fds);
		return ;
	}
	ft_init_redir(head, fds);
	if (WIFEXITED(**ft_wstatus()))
		ft_execute_cmd(head, env_vals, pipe_fd);
	ft_repair_redir(fds);
}

void	ft_redir_order(t_token *token, t_env_vals *env_vals, int pipe_fd)
{
	if (ft_token_isredir(token))
		ft_redir_loop(token, env_vals, pipe_fd);
	else
		ft_execute_cmd(token, env_vals, pipe_fd);
}
