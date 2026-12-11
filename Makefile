# Host tests. The factory test needs the ESP-IDF python env (IDF_PY), the rest run on any Python 3.
CC ?= gcc
CFLAGS = -std=c99 -Wall -Wextra -Wconversion -Werror
PY ?= python
IDF_PY ?= $(PY)

test: test-c test-py

test-c:
	$(CC) $(CFLAGS) -o tests/test_halo.exe tests/test_halo.c firmware/main/halo.c
	./tests/test_halo.exe
	$(CC) $(CFLAGS) -Ifirmware/main -o tests/test_selftest.exe tests/test_selftest.c
	./tests/test_selftest.exe

test-py:
	$(PY) -m unittest hub.test_hub vision.test_fall_logic
	$(IDF_PY) -m unittest tools.test_factory_provision

clean:
	rm -f tests/*.exe

.PHONY: test test-c test-py clean
