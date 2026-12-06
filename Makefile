PY ?= python
PACK ?= recon

.PHONY: help doctor run score ablate sweep test examples server clean

help:
	@echo "make doctor    - environment self-check (8 checks)"
	@echo "make run       - run PACK=recon and write artifacts"
	@echo "make score     - honest scoreboard for PACK"
	@echo "make ablate    - mechanism ablation table"
	@echo "make sweep     - vary a knob (KNOB=skill)"
	@echo "make test      - full unittest suite"
	@echo "make examples  - run all runnable examples"
	@echo "make server    - HTTP control plane on :8686"

doctor:
	$(PY) -m nestbase doctor

run:
	$(PY) -m nestbase run --pack $(PACK)

score:
	$(PY) -m nestbase score --pack $(PACK)

ablate:
	$(PY) -m nestbase ablate --pack $(PACK)

sweep:
	$(PY) -m nestbase sweep --pack $(PACK) --knob skill \
		--out artifacts/sweep.json

test:
	$(PY) tests/run_all.py

examples:
	$(PY) scripts/run_examples.py

server:
	$(PY) -m nestbase serve --host 127.0.0.1 --port 8686

clean:
	rm -rf artifacts/**/__pycache__ artifacts/_doctor
	find . -name '__pycache__' -type d -prune -exec rm -rf {} +
