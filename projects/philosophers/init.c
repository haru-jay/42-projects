/* ************************************************************************** */
/*                                                                            */
/*                                                        :::      ::::::::   */
/*   init.c                                             :+:      :+:    :+:   */
/*                                                    +:+ +:+         +:+     */
/*                                                +#+#+#+#+#+   +#+           */
/*                                                                            */
/* ************************************************************************** */

#include "philo.h"

int	thread_make(t_philo *ph, t_arg *arg)
{
	int	i;

	i = 0;
	while (i < arg->num_ph)
	{
		pthread_mutex_lock(&arg->mutex_time);
		ph[i].last_meal = time_now();
		pthread_mutex_unlock(&arg->mutex_time);
		if (pthread_create(&ph[i].thread_id, NULL, ph_action, &ph[i]))
			return (free_philo(ph, arg, -1));
		i++;
	}
	thread_check_finish(ph, arg);
	i = 0;
	while (i < arg->num_ph)
		pthread_join(ph[i++].thread_id, NULL);
	return (free_philo(ph, arg, 0));
}

int	mutex_init(t_arg *arg, int i)
{
	i = 0;
	if (pthread_mutex_init(&arg->mutex_printf, NULL))
		return (print_error(arg, 1, 0));
	if (pthread_mutex_init(&arg->mutex_time, NULL))
	{
		pthread_mutex_destroy(&arg->mutex_printf);
		return (print_error(arg, 1, 0));
	}
	arg->mutex_fork = malloc(arg->num_ph * sizeof(pthread_mutex_t));
	if (!arg->mutex_fork)
	{
		pthread_mutex_destroy(&arg->mutex_printf);
		pthread_mutex_destroy(&arg->mutex_time);
		return (print_error(arg, 1, 0));
	}
	while (i < arg->num_ph)
	{
		if (pthread_mutex_init(&arg->mutex_fork[i], NULL))
			return (print_error(arg, 11, i));
		i++;
	}
	if (pthread_mutex_init(&arg->mutex_finish, NULL))
		return (print_error(arg, 11, arg->num_ph));
	return (1);
}

int	philo_init(t_philo **ph, t_arg *arg)
{
	int	i;

	i = 0;
	*ph = malloc(sizeof(t_philo) * (arg->num_ph));
	if (!*ph)
		return (print_error(arg, 11, arg->num_ph));
	while (i < arg->num_ph)
	{
		(*ph)[i].id = i;
		(*ph)[i].eat_cnt = 0;
		if (i % 2 == 1)
		{
			(*ph)[i].left_fork_id = i;
			(*ph)[i].right_fork_id = (i + 1) % arg->num_ph;
		}
		else
		{
			(*ph)[i].left_fork_id = (i + 1) % arg->num_ph;
			(*ph)[i].right_fork_id = i;
		}
		(*ph)[i].arg = arg;
		(*ph)[i].last_meal = time_now();
		i++;
	}
	return (1);
}
