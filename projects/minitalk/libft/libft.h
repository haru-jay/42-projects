/* ************************************************************************** */
/*                                                                            */
/*                                                        :::      ::::::::   */
/*   libft.h                                            :+:      :+:    :+:   */
/*                                                    +:+ +:+         +:+     */
/*                                                +#+#+#+#+#+   +#+           */
/*                                                                            */
/* ************************************************************************** */

#ifndef LIBFT_H
# define LIBFT_H

# include <string.h>
# include <stdlib.h>
# include <unistd.h>
# include <stdint.h>
# include <stdarg.h>

typedef struct s_list
{
	void			*content;
	struct s_list	*next;
}					t_list;

int				ft_atoi(const char *str);
void			ft_bzero(void *dest, size_t count);
void			*ft_calloc(size_t nmemb, size_t size);
int				ft_isalnum(int in_num);
int				ft_isalpha(int c);
int				ft_isascii(int c);
int				ft_isdigit(int c);
int				ft_isprint(int num);
char			*ft_itoa(int n);
void			*ft_memchr(const void *buf, int c, size_t count);
int				ft_memcmp(const void *s1, const void *s2, size_t n);
void			*ft_memmove(void *dest, const void *src, size_t len);
void			*ft_memset(void *s, int c, size_t n);
void			*ft_memcpy(void *dest, const void *src, size_t n);
void			ft_putchar_fd(char c, int fd);
void			ft_putendl_fd(char *s, int fd);
void			ft_putnbr_fd(int n, int fd);
void			ft_putstr_fd(char *s, int fd);
char			**ft_split(char const *s, char c);
char			*ft_strchr(const char *s, int c)__attribute__((nonnull));
char			*ft_strdup(const char *src)__attribute__((nonnull));
void			ft_striteri(char *s, \
						void (*f)(unsigned int, char*))__attribute__((nonnull));
char			*ft_strmapi(char const *s, char (*f)(unsigned int, char));
char			*ft_strjoin(char const *s1, \
						char const *s2)__attribute__((nonnull));
size_t			ft_strlcat(char *dest, const char *src, size_t size);
size_t			ft_strlcpy(char *dest, const char *src, size_t size);
size_t			ft_strlen(const char *s)__attribute__((nonnull));
int				ft_strncmp(const char *s1, const char *s2, size_t n);
char			*ft_strnstr(const char *big, const char *little, size_t len);
char			*ft_strrchr(const char *s, int c);
char			*ft_strtrim(char const *s1, char const *set);
char			*ft_substr(char const *s, unsigned int start, size_t len);
int				ft_tolower(int c);
int				ft_toupper(int c);
t_list			*ft_lstnew(void *content);
void			ft_lstadd_front(t_list **lst, t_list *new);
int				ft_lstsize(t_list *lst);
t_list			*ft_lstlast(t_list *lst);
void			ft_lstadd_back(t_list **lst, t_list *new);
void			ft_lstdelone(t_list *lst, void (*del)(void*));
void			ft_lstclear(t_list **lst, void (*del)(void *));
void			ft_lstiter(t_list *lst, void (*f)(void *));
t_list			*ft_lstmap(t_list *lst, void *(*f)(void *), \
void (*del)(void *));

// printf
int				ft_printf_d(int d);
int				ft_printf_c(int c);
int				ft_printf_p(void *str);
int				ft_printf_s(char *str);
int				ft_printf_u(unsigned int n);
int				ft_printf_capx(int x);
int				ft_printf_x(int x);
int				ft_printf(const char *format, ...);

// get_next_line
char			*get_next_line(int fd);
char			*gnl_strjoin(char const *s1, char const *s2);
size_t			gnl_strlen(const char *s);
void			*gnl_memcpy(void *dest, const void *src, size_t n);
char			*gnl_strchr(const char *s, int c);
char			*gnl_strdup(const char *src);

#endif
