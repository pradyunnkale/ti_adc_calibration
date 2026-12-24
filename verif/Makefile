# Verification entry points. SEEDS=1,2,3 LENGTH=20000 TRIALS=100 JOBS=4 are optional.
PYTHON    ?= $(abspath ../.venv)/bin/python
VERILATOR_BIN_DIR ?= $(firstword $(wildcard $(HOME)/.local/share/ti-adc-tools/verilator/bin))
export PATH := $(if $(VERILATOR_BIN_DIR),$(VERILATOR_BIN_DIR):)$(PATH)
# the user's shell may export these for another Verilator
unexport VERILATOR_ROOT

MODULES := gain_offset sample_buffer fir_differentiator timing_correction correction_top
OPTIONS := $(if $(SEEDS),--seeds $(SEEDS)) $(if $(LENGTH),--length $(LENGTH)) \
           $(if $(TRIALS),--trials $(TRIALS)) $(if $(JOBS),--jobs $(JOBS))
TEST    ?= correction_top

.PHONY: help lint $(MODULES) modules quick full sfdr faults coverage waves clean
help:
	@echo "make <module>    one of: $(MODULES)"
	@echo "make quick       all suites, 1 seed, 8 Monte Carlo ADCs, 10 tones"
	@echo "make full        all suites, 8 seeds x 20000 vectors, 1000 ADCs, 49 tones"
	@echo "make sfdr        frequency sweep and Monte Carlo only"
	@echo "make coverage    functional and structural coverage report"
	@echo "make faults      fault injection on copies of the RTL"
	@echo "make waves       VCD of TEST=$(TEST) (optional CASE=<test name>)"
	@echo "make lint | clean"
	@echo "options: SEEDS=1,2 LENGTH=n TRIALS=n JOBS=n"

$(MODULES) quick full sfdr faults coverage:
	$(PYTHON) run.py $@ $(OPTIONS)

modules: $(MODULES)

waves:
	$(PYTHON) run.py $(TEST) --waves $(if $(CASE),--testcase $(CASE)) $(or $(OPTIONS),--length 200)

lint:
	verilator --lint-only -Wall -Wno-WIDTHEXPAND -Wno-UNUSEDSIGNAL --top-module correction_top ../rtl/*.sv

clean:
	rm -rf build
