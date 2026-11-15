/* ************************************************************************** */
/*                                                                            */
/*                                                        :::      ::::::::   */
/*   server.c                                           :+:      :+:    :+:   */
/*                                                    +:+ +:+         +:+     */
/*                                                +#+#+#+#+#+   +#+           */
/*                                                                            */
/* ************************************************************************** */

#include "minitalk.h"
#define MAX_BITS 8

void	bit_decode(int sig)
{
	static int				bit_count;
	static unsigned char	received_char;

	if (sig == SIGUSR1)
	{
		received_char = received_char << 1;
	}
	if (sig == SIGUSR2)
	{
		received_char = received_char << 1 | 1;
	}
	bit_count++;
	if (bit_count == MAX_BITS)
	{
		ft_printf("%c", received_char);
		bit_count = 0;
		received_char = 0;
	}
}

int	main(void)
{
	pid_t	server_pid;

	server_pid = getpid();
	ft_printf("Server PID : %d\n", server_pid);
	signal (10, bit_decode);
	signal (12, bit_decode);
	while (1)
	{
		pause();
	}
	return (0);
}
