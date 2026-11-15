/* ************************************************************************** */
/*                                                                            */
/*                                                        :::      ::::::::   */
/*   philo.c                                            :+:      :+:    :+:   */
/*                                                    +:+ +:+         +:+     */
/*                                                +#+#+#+#+#+   +#+           */
/*                                                                            */
/* ************************************************************************** */

#include "philo.h"

void	*ph_action(void *data)
{
	t_philo	*ph;
	t_arg	*arg;
	int		local_finished;

	ph = data;
	arg = ph->arg;
	local_finished = 0;
	if (ph->id % 2 == 0)
		hold_odd(arg);
	ph_action2(ph, arg, local_finished);
	return (NULL);
}

void	ph_action2(t_philo *ph, t_arg *arg, int local_finished)
{
	while (!local_finished)
	{
		pthread_mutex_lock(&arg->mutex_finish);
		if (arg->finished == 1)
		{
			pthread_mutex_unlock(&arg->mutex_finish);
			break ;
		}
		else
			local_finished = arg->finished;
		pthread_mutex_unlock(&arg->mutex_finish);
		fork_eat_action(ph, arg);
		if (arg->must_eat == ph->eat_cnt)
		{
			pthread_mutex_lock(&arg->mutex_finish);
			arg->finished_eat++;
			pthread_mutex_unlock(&arg->mutex_finish);
			break ;
		}
		ph_printf(ph, arg, P_SLEEP);
		spend_time(arg->tts, arg);
		usleep(500);
		ph_printf(ph, arg, P_THINK);
	}
}

void	fork_eat_action(t_philo *ph, t_arg *arg)
{
	if (arg->num_ph == ph->id + 1 && ph->eat_cnt == 0)
		usleep(10);
	pthread_mutex_lock(&arg->mutex_fork[ph->left_fork_id]);
	ph_printf(ph, arg, P_FORK);
	if (arg->num_ph != 1)
	{
		pthread_mutex_lock(&arg->mutex_fork[ph->right_fork_id]);
		ph_printf(ph, arg, P_FORK);
		ph_printf(ph, arg, P_EAT);
		pthread_mutex_lock(&arg->mutex_time);
		ph->last_meal = time_now();
		pthread_mutex_unlock(&arg->mutex_time);
		ph->eat_cnt++;
		spend_time(arg->tte, arg);
		pthread_mutex_unlock(&arg->mutex_fork[ph->right_fork_id]);
	}
	pthread_mutex_unlock(&arg->mutex_fork[ph->left_fork_id]);
	if (arg->num_ph == 1)
		spend_time(arg->tts, arg);
}

void	thread_check_finish(t_philo *ph, t_arg *arg)
{
	int			local_finished;

	local_finished = 0;
	while (!local_finished)
	{
		pthread_mutex_lock(&arg->mutex_finish);
		if ((arg->must_eat != 0) && (arg->num_ph == arg->finished_eat))
		{
			arg->finished = 1;
			local_finished = 1;
			pthread_mutex_unlock(&arg->mutex_finish);
			break ;
		}
		pthread_mutex_unlock(&arg->mutex_finish);
		local_finished = thread_check_finish2(ph, arg, local_finished);
		usleep(10);
	}
}

int	thread_check_finish2(t_philo *ph, t_arg *arg, int local_finished)
{
	int			i;
	long long	now;
	long long	res;

	i = -1;
	while (++i < arg->num_ph)
	{
		pthread_mutex_lock(&arg->mutex_time);
		now = time_now();
		res = now - ph[i].last_meal;
		pthread_mutex_unlock(&arg->mutex_time);
		if (res >= arg->ttd)
		{
			ph_printf(ph, arg, P_DIED);
			pthread_mutex_lock(&arg->mutex_finish);
			arg->finished = 1;
			pthread_mutex_unlock(&arg->mutex_finish);
			return (1);
		}
	}
	return (local_finished);
}
