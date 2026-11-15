/* ************************************************************************** */
/*                                                                            */
/*                                                        :::      ::::::::   */
/*   main.c                                             :+:      :+:    :+:   */
/*                                                    +:+ +:+         +:+     */
/*                                                +#+#+#+#+#+   +#+           */
/*                                                                            */
/* ************************************************************************** */

#include "philo.h"

int	input_check(int argc, char **argv, t_arg *arg)
{
	if (argc != 5 && argc != 6)
		return (-1);
	arg->num_ph = ph_atoi(argv[1]);
	if (arg->num_ph <= 0)
		return (-1);
	arg->ttd = ph_atoi(argv[2]);
	arg->tte = ph_atoi(argv[3]);
	arg->tts = ph_atoi(argv[4]);
	arg->start_time = time_now();
	if (arg->ttd <= 0 || arg->tte <= 0 || \
		arg->tts <= 0 || arg->num_ph <= 0 || arg->start_time == -1)
		return (-1);
	if (argv[5] != NULL)
	{
		arg->must_eat = ph_atoi(argv[5]);
		if (arg->must_eat <= 0)
			return (-1);
		if (arg->num_ph == 1)
			arg->must_eat = 0;
	}
	return (1);
}

int	main(int argc, char **argv)
{
	t_philo	*ph;
	t_arg	arg;

	memset(&arg, 0, sizeof(t_arg));
	if (input_check(argc, argv, &arg) == -1)
	{
		printf("INPUT_ERROR\n");
		return (-1);
	}
	if (mutex_init(&arg, 0) == -1)
	{
		printf("INIT_ERROR\n");
		return (-1);
	}
	if (philo_init(&ph, &arg) == -1)
	{
		printf("PHILO_INIT_ERROR\n");
		return (-1);
	}
	if (thread_make(ph, &arg) == -1)
		return (-1);
	return (0);
}
