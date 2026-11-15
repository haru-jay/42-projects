/* Portfolio demo entry point; the original get_next_line API is unchanged. */
#include "get_next_line.h"
#include <fcntl.h>
#include <stdio.h>

int main(int argc, char **argv)
{
	int fd;
	char *line;

	if (argc > 2)
	{
		fprintf(stderr, "Usage: %s [file]\n", argv[0]);
		return (1);
	}
	fd = STDIN_FILENO;
	if (argc == 2)
		fd = open(argv[1], O_RDONLY);
	if (fd < 0)
	{
		perror("open");
		return (1);
	}
	line = get_next_line(fd);
	while (line)
	{
		if (fputs(line, stdout) == EOF)
		{
			free(line);
			if (fd != STDIN_FILENO)
				close(fd);
			return (1);
		}
		free(line);
		line = get_next_line(fd);
	}
	if (fd != STDIN_FILENO)
		close(fd);
	return (fflush(stdout) == EOF);
}
