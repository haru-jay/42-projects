# **************************************************************************** #
#                                                                              #
#                                                         :::      ::::::::    #
#    Makefile                                           :+:      :+:    :+:    #
#                                                     +:+ +:+         +:+      #
#                                                 +#+#+#+#+#+   +#+            #
#                                                                              #
# **************************************************************************** #

NAME_SERVER = server
NAME_CLIENT = client

LIBFTDIR = ./libft
LIBFTFILE = libft.a

SRC_SERVER = server.c
SRC_CLIENT = client.c

BONUS_SRC =

CC = cc
CFLAGS = -Wall -Wextra -Werror

OBJ_SERVER = $(SRC_SERVER:.c=.o)
OBJ_CLIENT = $(SRC_CLIENT:.c=.o)
BONUS_OBJ = $(BONUS_SRC:.c=.o)

ifdef WITH_BONUS
	OBJECTS_SERVER = $(OBJ_SERVER) $(BONUS_OBJ)
	OBJECTS_CLIENT = $(OBJ_CLIENT) $(BONUS_OBJ)
else
	OBJECTS_SERVER = $(OBJ_SERVER)
	OBJECTS_CLIENT = $(OBJ_CLIENT)
endif

%.o: %.c
	$(CC) $(CFLAGS) -c -o $@ $<

all: $(NAME_SERVER) $(NAME_CLIENT)

$(LIBFTDIR)/$(LIBFTFILE):
	$(MAKE) -C $(LIBFTDIR)

$(NAME_SERVER): $(OBJECTS_SERVER) $(LIBFTDIR)/$(LIBFTFILE)
	$(CC) $(OBJECTS_SERVER) -L$(LIBFTDIR) -lft -o $(NAME_SERVER)

$(NAME_CLIENT): $(OBJECTS_CLIENT) $(LIBFTDIR)/$(LIBFTFILE)
	$(CC) $(OBJECTS_CLIENT) -L$(LIBFTDIR) -lft -o $(NAME_CLIENT)

clean:
	make -C $(LIBFTDIR) clean
	$(RM) $(OBJ_SERVER) $(OBJ_CLIENT) $(BONUS_OBJ)

fclean: clean
	make -C $(LIBFTDIR) fclean
	$(RM) $(NAME_SERVER) $(NAME_CLIENT)

re:
	$(MAKE) fclean
	$(MAKE) all

bonus:
	make WITH_BONUS=1 all

.PHONY: all clean fclean re bonus
