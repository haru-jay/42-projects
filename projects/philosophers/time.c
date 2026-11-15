/* ************************************************************************** */
/*                                                                            */
/*                                                        :::      ::::::::   */
/*   time.c                                             :+:      :+:    :+:   */
/*                                                    +:+ +:+         +:+     */
/*                                                +#+#+#+#+#+   +#+           */
/*                                                                            */
/* ************************************************************************** */

#include "philo.h"

long long	time_now(void)
{
	struct timeval	now;

	if (gettimeofday(&now, NULL) == -1)
		return (-1);
	return ((now.tv_sec * 1000) + (now.tv_usec / 1000));
}

void	spend_time(long long time, t_arg *arg)
{
	long long	start;
	long long	now;
	int			local_finished;

	local_finished = 0;
	pthread_mutex_lock(&arg->mutex_time);
	start = time_now();
	pthread_mutex_unlock(&arg->mutex_time);
	while (!local_finished)
	{
		pthread_mutex_lock(&arg->mutex_time);
		now = time_now();
		pthread_mutex_unlock(&arg->mutex_time);
		if ((now - start) >= time)
			break ;
		usleep(100);
		pthread_mutex_lock(&arg->mutex_finish);
		local_finished = arg->finished;
		pthread_mutex_unlock(&arg->mutex_finish);
	}
}

void	hold_odd(t_arg *arg)
{
	struct timeval	get_time;
	struct timeval	timestamp;
	long long		hold_time;

	pthread_mutex_lock(&arg->mutex_time);
	gettimeofday(&get_time, NULL);
	pthread_mutex_unlock(&arg->mutex_time);
	while (1)
	{
		pthread_mutex_lock(&arg->mutex_time);
		gettimeofday(&timestamp, NULL);
		pthread_mutex_unlock(&arg->mutex_time);
		hold_time = (timestamp.tv_usec - get_time.tv_usec) + \
			(timestamp.tv_sec - get_time.tv_sec) * 1000000;
		if (hold_time > arg->tte * 950)
			break ;
		usleep(arg->tte);
	}
}

void	ph_printf(t_philo *ph, t_arg *arg, int flag)
{
	long long	now;

	pthread_mutex_lock(&arg->mutex_time);
	now = time_now();
	pthread_mutex_unlock(&arg->mutex_time);
	now -= arg->start_time;
	pthread_mutex_lock(&arg->mutex_printf);
	pthread_mutex_lock(&arg->mutex_finish);
	if (flag == 1 && arg->finished != 1)
		printf("%lld %d has taken a fork\n", now, ph->id + 1);
	else if (flag == 2 && arg->finished != 1)
		printf("%lld %d is eating\n", now, ph->id + 1);
	else if (flag == 3 && arg->finished != 1)
		printf("%lld %d is sleeping\n", now, ph->id + 1);
	else if (flag == 4 && arg->finished != 1)
		printf("%lld %d is thinking\n", now, ph->id + 1);
	else if (flag == 5)
		printf("%lld %d died\n", now, ph->id + 1);
	pthread_mutex_unlock(&arg->mutex_finish);
	pthread_mutex_unlock(&arg->mutex_printf);
}

long long	ph_atoi(const char *str)
{
	long long	i;
	long long	num;

	num = 0;
	i = 0;
	if (!str)
		return (-1);
	while (str[i] == ' ' || (str[i] >= 9 && str[i] <= 13))
		i++;
	if (str[i] == '-')
		return (-1);
	if (str[i] == '+' && str[i])
		i++;
	while (str[i])
	{
		if ('9' < str[i] || '0' > str[i])
			return (-1);
		num *= 10;
		num += str[i] - '0';
		i++;
	}
	if (num > INT_MAX)
		return (-1);
	return (num);
}
