.DEFAULT_GOAL := help
CLI_PROJECTS := libft ft_printf get_next_line push_swap minitalk philosophers minishell
GRAPHICS_PROJECTS := cub3d so_long

help:
	@printf '%s\n' 'make cli       - C libraries and terminal programs' 'make cpp       - C++00-09 exercises' 'make graphics  - cub3D and so_long (X11 required)' 'make all       - all C/C++ projects' 'make inception-init - prepare local configuration and secrets' 'make inception - start Docker services' 'make <project> - build a single C project' 'make clean     - remove C/C++ build products'

all: cli cpp graphics
cli: $(CLI_PROJECTS)
graphics: $(GRAPHICS_PROJECTS)

$(CLI_PROJECTS) $(GRAPHICS_PROJECTS):
	$(MAKE) -C projects/$@

cpp:
	@set -e; for exercise in projects/cpp_modules/cpp*/ex*; do \
		if [ -f "$$exercise/Makefile" ]; then $(MAKE) -C "$$exercise"; fi; \
	done

inception-init:
	$(MAKE) -C projects/inception init

inception:
	$(MAKE) -C projects/inception

clean:
	@set -e; for project in $(CLI_PROJECTS) $(GRAPHICS_PROJECTS); do \
		$(MAKE) -C "projects/$$project" fclean; \
	done; \
	for exercise in projects/cpp_modules/cpp*/ex*; do \
		if [ -f "$$exercise/Makefile" ]; then $(MAKE) -C "$$exercise" fclean; fi; \
	done

.PHONY: help all cli cpp graphics inception-init inception clean $(CLI_PROJECTS) $(GRAPHICS_PROJECTS)
