NAME = diamondTrap

CXX = c++
CXXFLAGS = -Wall -Werror -Wextra -std=c++98 -MMD -MP

SRCS = main.cpp ClapTrap.cpp ScavTrap.cpp FragTrap.cpp DiamondTrap.cpp
SRCS_DIR = ./
OBJS = $(SRCS_DIR)$(SRCS:.cpp=.o)
OBJS_DIR = ./

$(NAME): $(OBJS)
	$(CXX) $(CXXFLAGS) -o $(NAME) $(OBJS_DIR)$(OBJS)

%.o: %.cpp
	$(CXX) $(CXXFLAGS) -c $< -o $@

-include $(OBJS:.o=.d)

all: $(NAME)

clean:
			$(RM) $(OBJS_DIR)$(OBJS) $(OBJS_DIR)$(OBJS:.o=.d)

fclean: clean
			$(RM) $(NAME) $(OBJS_DIR)$(OBJS:.o=.d)

re:
	$(MAKE) fclean
	$(MAKE) all

.PHONY:		all clean fclean re
