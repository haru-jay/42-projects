# **************************************************************************** #
#                                                                              #
#                                                         :::      ::::::::    #
#    Makefile                                           :+:      :+:    :+:    #
#                                                     +:+ +:+         +:+      #
#                                                 +#+#+#+#+#+   +#+            #
#                                                                              #
# **************************************************************************** #

NAME = libftprintf.a
LIBFTDIR	= ./libft
LIBFTFILE	= libft.a

SRC = \
	ft_printf_c.c \
	ft_printf_s.c \
	ft_printf_d.c \
	ft_printf_u.c \
	ft_printf_x.c \
	ft_printf_capx.c \
	ft_printf_p.c \
	ft_printf.c \

BONUS_SRC = \

CC = cc
CFLAGS = -Wall -Wextra -Werror

OBJ = $(SRC:.c=.o)
BONUS_OBJ = $(BONUS_SRC:.c=.o)

ifdef WITH_BONUS
	OBJECTS = $(OBJ) $(BONUS_OBJ)
else
	OBJECTS = $(OBJ)
endif

%.o: %.c
	$(CC) $(CFLAGS) -c -o $@ $<

all:		$(NAME)

$(NAME):	$(OBJECTS)
			make -C $(LIBFTDIR)
			cp $(LIBFTDIR)/$(LIBFTFILE) $(NAME)
			ar rcs $(NAME) $(OBJECTS)

clean:
			make -C $(LIBFTDIR) clean
			$(RM) $(OBJ) $(BONUS_OBJ)

fclean:		clean
			make -C $(LIBFTDIR) fclean
			$(RM) $(NAME)

re:
	$(MAKE) fclean
	$(MAKE) all

bonus:
	make WITH_BONUS=1 all

.PHONY:		all clean fclean re bonus