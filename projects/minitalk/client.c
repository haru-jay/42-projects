/* ************************************************************************** */
/*                                                                            */
/*                                                        :::      ::::::::   */
/*   client.c                                           :+:      :+:    :+:   */
/*                                                    +:+ +:+         +:+     */
/*                                                +#+#+#+#+#+   +#+           */
/*                                                                            */
/* ************************************************************************** */

#include "minitalk.h"
#define _MAX_PID 4194304

void	str_encode(pid_t server_pid, char	*str)
{
	size_t			idx;
	int				bit;
	unsigned char	n;
	int				j;

	idx = 0;
	while (str[idx] != '\0')
	{
		n = str[idx];
		j = 7;
		while (j >= 0)
		{
			bit = (n >> j) & 1;
			j--;
			if (bit == 0)
				kill(server_pid, SIGUSR1);
			else if (bit == 1)
				kill(server_pid, SIGUSR2);
			usleep(400);
		}
		idx++;
	}
}

int	main(int argc, char **argv)
{
	pid_t	server_pid;

	server_pid = (pid_t)ft_atoi(argv[1]);
	if (server_pid > 0 && argc == 3 && argv[2] != NULL \
	&& server_pid <= _MAX_PID)
	{
		str_encode(server_pid, argv[2]);
	}
	else
		ft_printf("Check PID or str\nError\n");
}
