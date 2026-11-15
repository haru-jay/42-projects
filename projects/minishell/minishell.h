#ifndef MINISHELL_H
# define MINISHELL_H

# define TOKEN_CHUNK 1
# define TOKEN_ARGV 2
# define TOKEN_FLAG 3
# define TOKEN_PIPE 4
# define TOKEN_REDIR_IN 5
# define TOKEN_REDIR_OUT 6
# define TOKEN_REDIR_HEREDOC 7
# define TOKEN_REDIR_APPEND 8

# define _XOPEN_SOURCE 900
# define PATH_MAX 4096
# define LONG_LONG_MAX "9223372036854775807"
# define LONG_LONG_MIN "9223372036854775808"

# include "./libft/libft.h"
# include <stdio.h>
# include <unistd.h>
# include <stdlib.h>
# include <string.h>
# include <sys/wait.h>
# include <errno.h>
# include <fcntl.h>
# include <readline/readline.h>
# include <readline/history.h>
# include <dirent.h>
# include <sys/wait.h>
# include <signal.h>
# include <sys/types.h>
# include <termios.h>
# include <sys/stat.h>

typedef struct s_env
{
	struct s_env	*next;
	char			*key;
	char			*value;
}				t_env;

typedef struct s_export
{
	struct s_export	*next;
	char			*key;
	char			*value;
}				t_export;

typedef struct s_env_vals
{
	struct s_env	*envp;
	struct s_export	*export;
	char			**main_envp;
}	t_env_vals;

typedef struct s_tokens
{
	int				idx;
	char			*content;
	int				type;
	int				masking;
	struct s_tokens	*next;
	struct s_tokens	*prev;
	struct s_tokens	*tail;
}	t_token;

//token_utils.c
t_token		*ft_token_lstnew(char *content);
void		ft_token_lstadd_back(t_token **lst, t_token *new);
t_token		*ft_token_lstlast(t_token *lst);
int			ft_token_s_type(t_token *lst, int type);
void		ft_token_lstclear(t_token **lst, void (*del)(void*));

//token_utils2.c
void		ft_token_reidx(t_token *tokens);
void		ft_token_div(t_token *tokens, t_token **left, \
				t_token **right, int i);
void		ft_init_tokens(t_token **tokens, char **cmd);
void		ft_token_type(t_token *tokens, t_env_vals *env_vals);
void		ft_token_quote_del(t_token *tokens);

//token_utils3.c
int			ft_token_lstsize(t_token *lst);
void		ft_token_lstclear_reverse(t_token *tail, void (*del)(void *));
void		ft_token_assign_tail(t_token *tokens);
int			ft_is_command_token(char *cmd, t_env_vals *env_vals);
int			ft_is_command_token2(char **paths, char *cmd);

//token_utils4.c
int			ft_token_isredir(t_token *tokens);
int			ft_token_last_redir_idx(t_token *tokens, int type);

//pasing_token.c
void		ft_parsing(t_token **tokens, t_env_vals *env_vals, char *cmd);
void		ft_pipe_order(t_token *token, t_env_vals *env_vals, int pipe_fd);
void		ft_redir_order(t_token *tokens, t_env_vals *env_vals, int pipe_fd);
void		ft_redir_loop(t_token *token, t_env_vals *env_vals, int pipe_fd);
void		ft_move_offset(t_token **head);

// input_check.c
void		ft_init_tokens(t_token **list, char **cmd);
void		ft_init_env(t_env **list, char **envp);
char		*ft_getenv(t_env *list, char *env_key);
void		ft_quote_inner_space(char **raw);
int			ft_quote_unclosed(char *cmd);

//input_quote.c
void		ft_quote_delete(char **cmd_list);
char		*ft_inner_quote_change_del(char *cmd_list);
void		ft_quote_return(char *cmd_list);
char		*ft_quote_delete_all(char *cmd_list);
int			ft_check(char *cmd);

//input_quote2.c
int			ft_unprintable(char *cmd);

// normalization.c
void		ft_normalization(t_token **tokens, char *cmd, t_env *env_list);
void		ft_normalization_trans_space(char *cmd, int i);
char		*ft_normalization_add_space(char *cmd, int i, char q);
char		*ft_add_space_one(char *str, size_t index);
char		*ft_add_space_two(char *str, size_t index);

// normalization_utils.c
char		*ft_replace_env(char *cmd, t_env *envp, int i, int start);
int			ft_skip_quote(char *cmd, int i);

// prompt.c
char		*ft_prompt_msg_userhost(t_env *envp);
char		*ft_prompt_msg_pwd(char *user_host);
void		ft_prompt(t_env_vals *env_vals);

// builtin.c
void		ft_pirntf_contents(t_token *tokens);
void		ft_echo(t_token *tokens);
void		ft_pwd(void);
void		ft_export(t_env_vals *env_vals, t_token *tokens);

// builtin2.c
void		ft_unset(t_env_vals *env_vals, t_token *tokens);
void		ft_env(t_env_vals *env_vals);
void		ft_exit(t_env_vals *env_vals, t_token *tokens, int pipe_fd);
void		ft_cd(t_env_vals *env_vals, t_token *tokens);

// builtin_exit_utils.c
int			ft_exit_code_check(char *content);
long long	ft_atoll(const char *str, int minus);
char		*ft_too_long_exit_code(char *str);
char		*ft_atoll_pasing(char *str, int *minus);
int			ft_arg_cnt_check(t_token *tokens);

// signalhandler.c
void		ft_int_def_handler(int g_signum);
void		ft_int_chld_handler(int g_signum);
void		ft_signal_chld_init(void);

// signalhandler_set.c
void		ft_signal_init(void);
void		ft_signal_change(void);

// redirection.c
int			ft_input(t_token *token, int *fds);
int			ft_output(t_token *token, int *fds);
int			ft_append(t_token *token, int *fds);
int			ft_heredoc(t_token *token, int *fds, t_env_vals *env_vals);
void		ft_pipe(t_token *left, t_token *right, t_env_vals *env_vals);

// redirection_utils.c
int			ft_check_pathname(t_token *token);
int			ft_check_fd(char *pathname, int fd);
void		ft_init_redir(t_token *head, int *fds);
void		ft_repair_redir(int *fds);

// redirection_utils2.c
void		ft_init_fds(int **fds);
int			*ft_std_fd(void);
void		ft_destory_std(void);
void		ft_heredoc_input(t_token *token, int *pipe_fd, \
				t_env_vals *env_vals);

// redirection_utils3.c
int			ft_redir_loop_heredoc(t_token *token, int *fds, \
				t_env_vals *env_vals);
int			ft_redir_loop_input(t_token *token, int *fds);
int			ft_redir_loop_output(t_token *token, int *fds);

// str_utils.c
int			ft_strcmp(const char *s1, const char *s2);
char		*ft_strappend(char *s1, char *s2);
char		*ft_strappend(char *s1, char *s2);
char		**ft_assign_op_split(char *content);

// minishell_execve.c
void		ft_execve(t_env_vals *env_vals, t_token *tokens, int pipe_fd);
void		ft_execute_cmd(t_token *tokens, t_env_vals *env_vals, int pipe_fd);

// minishell_utils.c
void		ft_free_vector(char **vector);
int			**ft_wstatus(void);
char		*ft_userhost(t_env *envp);
int			ft_is_cmd_empty(char *cmd);
char		**ft_find_path(t_env_vals *env_vals);

// env_utils.c
t_env		*ft_envnew(char *content);
void		ft_envdelone(t_env *lst, void (*del)(void*));
void		ft_envclear(t_env **lst, void (*del)(void*));
void		ft_envadd_back(t_env **lst, t_env *new);
void		ft_init_env(t_env **list, char **envp);

// env_utils2.c
void		ft_printf_env(t_env *envp);
void		ft_update_env(t_env *envp, char *content);
int			ft_envsize(t_env *lst);
void		ft_delete_env(t_env **envp, char *key);

// export_utils.c
void		ft_sort_export(t_export *export);

// export_utils2.c
void		ft_init_export(t_export **export, t_env *envp);
void		ft_add_export(t_export **export, t_env *envp, char *content);
void		ft_delete_export(t_export **export, char *key);

// export_utils3.c
void		ft_update_export(t_export **export, t_env *envp, char *content);
void		ft_printf_export(t_export *export);
void		ft_exportclear(t_export **lst, void (*del)(void*));
void		ft_exportdelone(t_export *lst, void (*del)(void*));

// exit_error.c
void		ft_error(t_env_vals	*env_vals, t_token *token);
void		ft_receive(t_env_vals *env_vals);
void		ft_wait(t_env_vals *env_vals);

#endif
