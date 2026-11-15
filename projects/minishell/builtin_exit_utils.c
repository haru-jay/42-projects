#include "minishell.h"

int	ft_exit_code_check(char *content)
{
	while (*content)
	{
		if (!ft_isdigit(*content))
			return (1);
		content++;
	}
	return (0);
}

long long	ft_atoll(const char *str, int minus)
{
	int			i;
	long long	num;

	num = 0;
	i = 0;
	if (str == NULL)
		return (0);
	while (str[i] && str[i] >= '0' && str[i] <= '9')
	{
		num *= 10;
		num += str[i] - '0';
		i++;
	}
	return (minus * num);
}

char	*ft_too_long_exit_code(char *str)
{
	write(1, "exit: ", 6);
	write(1, str, ft_strlen(str));
	write(1, ": numeric argument required\n", 28);
	return (NULL);
}

char	*ft_atoll_pasing(char *str, int *minus)
{
	int		i;

	i = 0;
	while (str[i] == ' ' || (str[i] >= 9 && str[i] <= 13))
		i++;
	if (str[i] && (str[i] == '+' || str[i] == '-'))
	{
		if (str[i] == '-')
			*minus *= -1;
		i++;
	}
	if (ft_exit_code_check(str + i))
		return (ft_too_long_exit_code(str + i));
	if (ft_strlen(str + i) > 19)
		return (ft_too_long_exit_code(str + i));
	else if (ft_strlen(str + i) == 19)
	{
		if (*minus == 1 && ft_strcmp(LONG_LONG_MAX, str + i) < 0)
			return (ft_too_long_exit_code(str + i));
		else if (*minus == -1 && ft_strcmp(LONG_LONG_MIN, str + i) < 0)
			return (ft_too_long_exit_code(str + i));
	}
	return (str + i);
}

int	ft_arg_cnt_check(t_token *tokens)
{
	if (ft_token_lstsize(tokens) > 2)
	{
		write(1, "exit: too many arguments\n", 25);
		**ft_wstatus() = 256;
		return (1);
	}
	return (0);
}
