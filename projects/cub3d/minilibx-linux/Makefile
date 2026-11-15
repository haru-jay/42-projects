##
## Makefile for MiniLibX
## 
## Made by Olivier Crouzet
## 
## Started on  Tue Oct  5 15:56:43 2004 Olivier Crouzet
## Last update Tue May 15 15:44:41 2007 Olivier Crouzet
##

## Please use configure script


all	: do_configure

do_configure	:
	$(SHELL) ./configure

clean	:
	@if [ -f Makefile.gen ]; then $(SHELL) ./configure clean; fi

re	: clean all
