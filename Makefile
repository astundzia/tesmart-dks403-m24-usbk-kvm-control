# The Windows Python launcher is normally "py -3". Some installations
# provide only "python". An explicit PYTHON on the make command line wins.
ifeq ($(OS),Windows_NT)
  ifneq ($(shell where.exe py.exe),)
    PYTHON ?= py -3
  else
    PYTHON ?= python
  endif
else
  PYTHON ?= python3
endif

# Pass PREFIX as data so spaces in an installation path survive either shell.
export PREFIX

.PHONY: help install uninstall test

help:
	@echo "make install    - install tesmart-kvm for your account"
	@echo "make uninstall  - remove the installed command"
	@echo "make test       - run the regression suite without hardware"

install uninstall:
	@$(PYTHON) tools/install.py $@

test:
	@$(PYTHON) -B -S -m unittest discover -s tests -t . -v
