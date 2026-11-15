/* ************************************************************************** */
/*                                                                            */
/*                                                        :::      ::::::::   */
/*   philo_error.c                                      :+:      :+:    :+:   */
/*                                                    +:+ +:+         +:+     */
/*                                                +#+#+#+#+#+   +#+           */
/*                                                                            */
/* ************************************************************************** */

#include "philo.h"

int	print_error(t_arg *arg, int flag, int i)
{
	if (flag == 1)
	{
		return (-1);
	}
	if (flag == 11)
	{
		free(arg->mutex_fork);
		pthread_mutex_destroy(&arg->mutex_printf);
		pthread_mutex_destroy(&arg->mutex_time);
		while (i < 0)
		{
			pthread_mutex_destroy(&arg->mutex_fork[i]);
			i--;
		}
		return (-1);
	}
	return (0);
}

int	free_philo(t_philo *ph, t_arg *arg, int flag)
{
	int	i;

	i = arg->num_ph;
	free(ph);
	pthread_mutex_destroy(&arg->mutex_printf);
	pthread_mutex_destroy(&arg->mutex_time);
	pthread_mutex_destroy(&arg->mutex_finish);
	while (i < 0)
	{
		pthread_mutex_destroy(&arg->mutex_fork[i]);
		i--;
	}
	free(arg->mutex_fork);
	if (flag == -1)
	{
		printf("PTHREAD CREATE ERROR\n");
		return (-1);
	}
	return (0);
}
