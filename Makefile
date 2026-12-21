# Quick reference. Assumes the pip packages in requirements.txt (see docs/STATUS.md for the tool setup used).
PY ?= python3
.PHONY: test lint formal-tiny formal-tiny3 crosscheck proof-int8 campaigns campaigns-quick synth cnn

test:
	$(PY) -m pytest -q tests

lint:
	for c in "4 4 8 32 0 0" "4 4 8 32 1 0" "4 4 8 32 2 1" "2 2 4 8 1 0"; do set -- $$c; \
	  verilator-cli --lint-only -Wall -Wno-WIDTHEXPAND -Wno-WIDTHTRUNC -Wno-UNUSEDSIGNAL -Wno-UNUSEDPARAM \
	    -Irtl --top-module sdc_tile -GN=$$1 -GK=$$2 -GDW=$$3 -GAW=$$4 -GCHK=$$5 -GWM=$$6 rtl/sdc_tile.v || exit 1; done

formal-tiny:       ; $(PY) formal/run_formal.py --suite tiny  --timeout 150
formal-tiny3:      ; $(PY) formal/run_formal.py --suite tiny3 --timeout 60
crosscheck:        ; $(PY) formal/exhaustive_crosscheck.py
# week 3: full-width proof (about 1.5 h + 20 min on 2 cores); see docs/FORMAL_PROOF.md
proof-int8:        ; $(PY) formal/run_errform.py --cfg 4 4 8 32 --wm 3 --perreg --allcyc --tlimit 1800 && $(PY) formal/lemma_radix.py

campaigns-quick:   ; $(PY) -m sdcbench.run_campaigns tile --quick && $(PY) -m sdcbench.run_campaigns ai --quick
campaigns:         ; $(PY) -m sdcbench.run_campaigns tile && $(PY) -m sdcbench.run_campaigns ai

synth:             ; $(PY) synth/gate_counts.py

# week 8: INT8 CNN on Fashion-MNIST (fetches the data; the trained INT8 model is committed in results/cnn/)
cnn:               ; sh tools/get_fashion_mnist.sh && $(PY) -m sdcbench.cnn_campaign
