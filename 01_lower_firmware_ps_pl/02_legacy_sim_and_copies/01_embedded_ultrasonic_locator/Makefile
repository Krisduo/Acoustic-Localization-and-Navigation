# 四基站超声定位主机侧严格编译和一致性回归入口。
# 测试高度由测试代码在运行时设置，不再通过编译宏固化。

CC ?= gcc
PYTHON ?= ../../.venv/bin/python
CFLAGS ?= -std=c11 -O2 -Wall -Wextra -Wpedantic -Werror
CPPFLAGS ?= -Iinc
LDLIBS ?= -lm

C_HEADERS := $(wildcard inc/*.h)
HOST_SUPPORT_SOURCES := \
	src/us_ls_core.c \
	src/us_locator.c \
	src/us_locator_runtime.c \
	src/sound_speed.c \
	src/bs_group.c \
	src/lora_control.c \
	src/lora_send.c \
	src/xil_printf.c

LOCALIZATION_TEST_BINARY := build/test_us_localization
RELIABILITY_TEST_BINARY := build/test_locator_reliability
FAILURE_ROBUST_TEST_BINARY := build/test_failure_and_robustness
RUNTIME_INTEGRATION_TEST_BINARY := build/test_runtime_integration
HEIGHT_DIAG_BINARY := build/diagnose_height_model
PARITY_RUNNER_BINARY := build/c_parity_runner

.PHONY: test c-test c-height-diagnostic c-parity-test c-clean

test: c-test c-height-diagnostic c-parity-test

c-test: \
	$(LOCALIZATION_TEST_BINARY) \
	$(RELIABILITY_TEST_BINARY) \
	$(FAILURE_ROBUST_TEST_BINARY) \
	$(RUNTIME_INTEGRATION_TEST_BINARY)
	./$(LOCALIZATION_TEST_BINARY)
	./$(RELIABILITY_TEST_BINARY)
	./$(FAILURE_ROBUST_TEST_BINARY)
	./$(RUNTIME_INTEGRATION_TEST_BINARY)

c-height-diagnostic: $(HEIGHT_DIAG_BINARY)
	./$(HEIGHT_DIAG_BINARY)

c-parity-test: $(PARITY_RUNNER_BINARY)
	env PYTHONPYCACHEPREFIX=/tmp/codex_ultrasonic_parity_pycache \
		MPLCONFIGDIR=/tmp/codex_ultrasonic_parity_matplotlib \
		$(PYTHON) tests/test_c_python_parity.py

$(LOCALIZATION_TEST_BINARY): \
	$(HOST_SUPPORT_SOURCES) \
	tests/test_us_localization.c \
	$(C_HEADERS)
	mkdir -p build
	$(CC) $(CPPFLAGS) $(CFLAGS) \
		$(HOST_SUPPORT_SOURCES) tests/test_us_localization.c \
		$(LDLIBS) -o $(LOCALIZATION_TEST_BINARY)

$(RELIABILITY_TEST_BINARY): \
	$(HOST_SUPPORT_SOURCES) \
	tests/test_locator_reliability.c \
	$(C_HEADERS)
	mkdir -p build
	$(CC) $(CPPFLAGS) $(CFLAGS) \
		$(HOST_SUPPORT_SOURCES) tests/test_locator_reliability.c \
		$(LDLIBS) -o $(RELIABILITY_TEST_BINARY)

$(FAILURE_ROBUST_TEST_BINARY): \
	$(HOST_SUPPORT_SOURCES) \
	tests/test_failure_and_robustness.c \
	$(C_HEADERS)
	mkdir -p build
	$(CC) $(CPPFLAGS) $(CFLAGS) \
		$(HOST_SUPPORT_SOURCES) tests/test_failure_and_robustness.c \
		$(LDLIBS) -o $(FAILURE_ROBUST_TEST_BINARY)

$(RUNTIME_INTEGRATION_TEST_BINARY): \
	$(HOST_SUPPORT_SOURCES) \
	tests/test_runtime_integration.c \
	$(C_HEADERS)
	mkdir -p build
	$(CC) $(CPPFLAGS) $(CFLAGS) \
		$(HOST_SUPPORT_SOURCES) tests/test_runtime_integration.c \
		$(LDLIBS) -o $(RUNTIME_INTEGRATION_TEST_BINARY)

$(HEIGHT_DIAG_BINARY): \
	src/us_ls_core.c \
	src/sound_speed.c \
	tests/diagnose_height_model.c \
	$(C_HEADERS)
	mkdir -p build
	$(CC) $(CPPFLAGS) $(CFLAGS) \
		src/us_ls_core.c src/sound_speed.c \
		tests/diagnose_height_model.c \
		$(LDLIBS) -o $(HEIGHT_DIAG_BINARY)

$(PARITY_RUNNER_BINARY): \
	src/us_ls_core.c \
	src/sound_speed.c \
	tests/c_parity_runner.c \
	$(C_HEADERS)
	mkdir -p build
	$(CC) $(CPPFLAGS) $(CFLAGS) \
		src/us_ls_core.c src/sound_speed.c \
		tests/c_parity_runner.c \
		$(LDLIBS) -o $(PARITY_RUNNER_BINARY)

c-clean:
	rm -f \
		$(LOCALIZATION_TEST_BINARY) \
		$(RELIABILITY_TEST_BINARY) \
		$(FAILURE_ROBUST_TEST_BINARY) \
		$(RUNTIME_INTEGRATION_TEST_BINARY) \
		$(HEIGHT_DIAG_BINARY) \
		$(PARITY_RUNNER_BINARY)
