/* ************************************************************************** */
/*                                                                            */
/*                                                        :::      ::::::::   */
/*   philo.h                                            :+:      :+:    :+:   */
/*                                                    +:+ +:+         +:+     */
/*                                                +#+#+#+#+#+   +#+           */
/*                                                                            */
/* ************************************************************************** */

#ifndef PHILO_H
# define PHILO_H

# include <stdio.h>
# include <stdlib.h>
# include <string.h>
# include <unistd.h>
# include <sys/time.h>
# include <pthread.h>
# include <stdint.h>
# include <limits.h>
# include <stdbool.h>

# define P_FORK 1
# define P_EAT 2
# define P_SLEEP 3
# define P_THINK 4
# define P_DIED 5

typedef struct s_arg
{
	pthread_mutex_t	*mutex_fork;
	pthread_mutex_t	mutex_printf;
	pthread_mutex_t	mutex_time;
	pthread_mutex_t	mutex_finish;
	long long		num_ph;
	long long		ttd;
	long long		tte;
	long long		tts;
	long long		must_eat;
	long long		start_time;
	int				finished;
	int				finished_eat;
}				t_arg;

typedef struct s_philo
{
	struct s_arg	*arg;
	pthread_t		thread_id;
	long long		die_time;
	long long		last_meal;
	long long		eat_cnt;
	int				id;
	int				left_fork_id;
	int				right_fork_id;
	bool			died;
}				t_philo;

//philo.c
void		*ph_action(void *data);
void		fork_eat_action(t_philo *ph, t_arg *arg);
void		thread_check_finish(t_philo *ph, t_arg *arg);
int			thread_check_finish2(t_philo *ph, t_arg *arg, int local_finished);
void		ph_action2(t_philo *ph, t_arg *arg, int local_finished);

//time.c
long long	time_now(void);
void		spend_time(long long time, t_arg *arg);
void		hold_odd(t_arg *arg);
void		ph_printf(t_philo *ph, t_arg *arg, int flag);
long long	ph_atoi(const char *str);

//main.c
int			input_check(int argc, char **argv, t_arg *arg);

//philo_error.c
int			print_error(t_arg *arg, int flag, int i);
int			free_philo(t_philo *ph, t_arg *arg, int flag);

//init.c
int			thread_make(t_philo *ph, t_arg *arg);
int			philo_init(t_philo **ph, t_arg *arg);
int			mutex_init(t_arg *arg, int i);

#endif
