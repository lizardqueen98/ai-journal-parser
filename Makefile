# Makefile for ai-journal-parser
# Shortcuts:
#   make help
#   make install
#   make discover-... / parse-... / sum-...
#   make discover-all / parse-all / sum-all / all

PYTHON ?= python

# Discovery window (used by API calls; not in filenames)
DATE_FROM ?= 2015-01-01
DATE_UNTIL ?= 2025-08-22

# Contact emails
MAILTO ?= you@yourorg.com            # Crossref UA (recommended)
UNPAYWALL_EMAIL ?= $(MAILTO)         # Unpaywall email (can override)

# Filters
EXCLUDE ?= (Editorial|Editor'?s|Introduction to (the )?(Special|This) Issue|Book Review|Foreword|Preface|Retraction|Erratum|Corrigendum|Correction|Commentary|Response|Reply|Discussion|Letter to the Editor|Obituary)
HAS_ABSTRACT_FLAG ?= --has-abstract

# Parser tuning
WORKERS ?= 6
TIMEOUT ?= 40
SLEEP ?= 0.4

# Write Excel too?
WRITE_XLSX ?= 1

# ISSNs (eISSN first, then print ISSN)
MISQ_ISSN   = 2162-9730 0276-7783
ISR_ISSN    = 1526-5536 1047-7047
JOC_ISSN    = 1526-5528 1091-9856
MKSC_ISSN   = 1526-548X 0732-2399
OR_ISSN     = 1526-5463 0030-364X
MSOM_ISSN   = 1526-5498 1523-4614
ORGSCI_ISSN = 1526-5455 1047-7039
MS_ISSN     = 1526-5501 0025-1909

# Files (all in data/, no dates)
OUT_DIR    ?= data
MISQ_META  = $(OUT_DIR)/urls/urls_misq_meta.csv
ISR_META   = $(OUT_DIR)/urls/urls_isr_meta.csv
JOC_META   = $(OUT_DIR)/urls/urls_joc_meta.csv
MKSC_META  = $(OUT_DIR)/urls/urls_mksc_meta.csv
OR_META    = $(OUT_DIR)/urls/urls_or_meta.csv
MSOM_META  = $(OUT_DIR)/urls/urls_msom_meta.csv
ORGSCI_META= $(OUT_DIR)/urls/urls_orgsci_meta.csv
MS_META    = $(OUT_DIR)/urls/urls_ms_meta.csv

MISQ_PARSED_CSV = $(OUT_DIR)/parsed/parsed_misq.csv
ISR_PARSED_CSV  = $(OUT_DIR)/parsed/parsed_isr.csv
JOC_PARSED_CSV  = $(OUT_DIR)/parsed/parsed_joc.csv
MKSC_PARSED_CSV = $(OUT_DIR)/parsed/parsed_mksc.csv
OR_PARSED_CSV   = $(OUT_DIR)/parsed/parsed_or.csv
MSOM_PARSED_CSV = $(OUT_DIR)/parsed/parsed_msom.csv
ORGSCI_PARSED_CSV = $(OUT_DIR)/parsed/parsed_orgsci.csv
MS_PARSED_CSV   = $(OUT_DIR)/parsed/parsed_ms.csv

MISQ_PARSED_XLSX = $(OUT_DIR)/parsed/parsed_misq.xlsx
ISR_PARSED_XLSX  = $(OUT_DIR)/parsed/parsed_isr.xlsx
JOC_PARSED_XLSX  = $(OUT_DIR)/parsed/parsed_joc.xlsx
MKSC_PARSED_XLSX = $(OUT_DIR)/parsed/parsed_mksc.xlsx
OR_PARSED_XLSX   = $(OUT_DIR)/parsed/parsed_or.xlsx
MSOM_PARSED_XLSX = $(OUT_DIR)/parsed/parsed_msom.xlsx
ORGSCI_PARSED_XLSX = $(OUT_DIR)/parsed/parsed_orgsci.xlsx
MS_PARSED_XLSX   = $(OUT_DIR)/parsed/parsed_ms.xlsx

MISQ_EVID = $(OUT_DIR)/parsed/evidence_misq.jsonl
ISR_EVID  = $(OUT_DIR)/parsed/evidence_isr.jsonl
JOC_EVID  = $(OUT_DIR)/parsed/evidence_joc.jsonl
MKSC_EVID = $(OUT_DIR)/parsed/evidence_mksc.jsonl
OR_EVID   = $(OUT_DIR)/parsed/evidence_or.jsonl
MSOM_EVID = $(OUT_DIR)/parsed/evidence_msom.jsonl
ORGSCI_EVID = $(OUT_DIR)/parsed/evidence_orgsci.jsonl
MS_EVID   = $(OUT_DIR)/parsed/evidence_ms.jsonl

# Helper: Excel flags (only if WRITE_XLSX=1)
ifeq ($(WRITE_XLSX),1)
XLSX_FLAGS = --out-xlsx
XLSX_SHEET = --xlsx-sheet parsed --xlsx-include-evidence
else
XLSX_FLAGS =
XLSX_SHEET =
endif

.PHONY: help install dirs \
	discover-misq discover-isr discover-joc discover-mksc discover-or discover-msom discover-orgsci discover-ms discover-all \
	parse-misq parse-isr parse-joc parse-mksc parse-or parse-msom parse-orgsci parse-ms parse-all \
	check-openai \
	sum-misq sum-isr sum-joc sum-mksc sum-or sum-msom sum-orgsci sum-ms sum-all \
	did-baseline did-window did-isr-only did-misq-only did-no-or did-monthly did-placebo did-all-did \
	all clean

help:
	@echo "Targets:"
	@echo "  make install                 # install Python deps into venv (run once)"
	@echo "  make discover-<journal>      # build URLs via Crossref into data/urls_<journal>_meta.csv"
	@echo "  make parse-<journal>         # parse into CSV (+ XLSX if WRITE_XLSX=1) and evidence JSONL"
	@echo "  Journals: misq isr joc mksc or msom orgsci ms"
	@echo "  make all                     # discover + parse + summarize for all"
	@echo ""
	@echo "Variables (override like VAR=value make target):"
	@echo "  DATE_FROM, DATE_UNTIL, MAILTO, UNPAYWALL_EMAIL"
	@echo "  EXCLUDE, HAS_ABSTRACT_FLAG, WORKERS, TIMEOUT, SLEEP, WRITE_XLSX"
	@echo "  OUT_DIR"

install: dirs
	$(PYTHON) -m pip install --upgrade pip
	$(PYTHON) -m pip install -r requirements.txt
	$(PYTHON) -m pip install openpyxl

dirs:
	mkdir -p $(OUT_DIR)

# --------- Discover (Crossref) ---------

discover-misq: dirs
	$(PYTHON) scripts/discover_crossref_urls_enhanced.py \
	  --issn $(word 1,$(MISQ_ISSN)) --issn $(word 2,$(MISQ_ISSN)) \
	  --from $(DATE_FROM) --until $(DATE_UNTIL) \
	  --out $(MISQ_META) $(HAS_ABSTRACT_FLAG) \
	  --title-exclude-regex "$(EXCLUDE)" --mailto $(MAILTO)

discover-isr: dirs
	$(PYTHON) scripts/discover_crossref_urls_enhanced.py \
	  --issn $(word 1,$(ISR_ISSN)) --issn $(word 2,$(ISR_ISSN)) \
	  --from $(DATE_FROM) --until $(DATE_UNTIL) \
	  --out $(ISR_META) $(HAS_ABSTRACT_FLAG) \
	  --title-exclude-regex "$(EXCLUDE)" --mailto $(MAILTO)

discover-joc: dirs
	$(PYTHON) scripts/discover_crossref_urls_enhanced.py \
	  --issn $(word 1,$(JOC_ISSN)) --issn $(word 2,$(JOC_ISSN)) \
	  --from $(DATE_FROM) --until $(DATE_UNTIL) \
	  --out $(JOC_META) $(HAS_ABSTRACT_FLAG) \
	  --title-exclude-regex "$(EXCLUDE)" --mailto $(MAILTO)

discover-mksc: dirs
	$(PYTHON) scripts/discover_crossref_urls_enhanced.py \
	  --issn $(word 1,$(MKSC_ISSN)) --issn $(word 2,$(MKSC_ISSN)) \
	  --from $(DATE_FROM) --until $(DATE_UNTIL) \
	  --out $(MKSC_META) $(HAS_ABSTRACT_FLAG) \
	  --title-exclude-regex "$(EXCLUDE)" --mailto $(MAILTO)

discover-or: dirs
	$(PYTHON) scripts/discover_crossref_urls_enhanced.py \
	  --issn $(word 1,$(OR_ISSN)) --issn $(word 2,$(OR_ISSN)) \
	  --from $(DATE_FROM) --until $(DATE_UNTIL) \
	  --out $(OR_META) $(HAS_ABSTRACT_FLAG) \
	  --title-exclude-regex "$(EXCLUDE)" --mailto $(MAILTO)

discover-msom: dirs
	$(PYTHON) scripts/discover_crossref_urls_enhanced.py \
	  --issn $(word 1,$(MSOM_ISSN)) --issn $(word 2,$(MSOM_ISSN)) \
	  --from $(DATE_FROM) --until $(DATE_UNTIL) \
	  --out $(MSOM_META) $(HAS_ABSTRACT_FLAG) \
	  --title-exclude-regex "$(EXCLUDE)" --mailto $(MAILTO)

discover-orgsci: dirs
	$(PYTHON) scripts/discover_crossref_urls_enhanced.py \
	  --issn $(word 1,$(ORGSCI_ISSN)) --issn $(word 2,$(ORGSCI_ISSN)) \
	  --from $(DATE_FROM) --until $(DATE_UNTIL) \
	  --out $(ORGSCI_META) $(HAS_ABSTRACT_FLAG) \
	  --title-exclude-regex "$(EXCLUDE)" --mailto $(MAILTO)
discover-ms: dirs
	$(PYTHON) scripts/discover_crossref_urls_enhanced.py \
	  --issn $(word 1,$(MS_ISSN)) --issn $(word 2,$(MS_ISSN)) \
	  --from $(DATE_FROM) --until $(DATE_UNTIL) \
	  --out $(MS_META) $(HAS_ABSTRACT_FLAG) \
	  --title-exclude-regex "$(EXCLUDE)" --mailto $(MAILTO)

discover-all: discover-misq discover-isr discover-joc discover-mksc discover-or discover-msom discover-orgsci discover-ms

# --------- Parse (HTML first, Crossref/Unpaywall fallback) ---------

parse-misq: dirs
	$(PYTHON) scripts/run_batch_parse.py --in $(MISQ_META) --out $(MISQ_PARSED_CSV) \
	  $(XLSX_FLAGS) $(MISQ_PARSED_XLSX) $(XLSX_SHEET) \
	  --evidence $(MISQ_EVID) --workers $(WORKERS) --timeout $(TIMEOUT) --sleep $(SLEEP) \
	  --mailto $(MAILTO) --unpaywall-email $(UNPAYWALL_EMAIL) \
	  --force-crossref-domains misq.umn.edu

parse-isr: dirs
	$(PYTHON) scripts/run_batch_parse.py --in $(ISR_META) --out $(ISR_PARSED_CSV) \
	  $(XLSX_FLAGS) $(ISR_PARSED_XLSX) $(XLSX_SHEET) \
	  --evidence $(ISR_EVID) --workers $(WORKERS) --timeout $(TIMEOUT) --sleep $(SLEEP) \
	  --mailto $(MAILTO) --unpaywall-email $(UNPAYWALL_EMAIL) \
	  --force-crossref-domains doi.org,pubsonline.informs.org

parse-joc: dirs
	$(PYTHON) scripts/run_batch_parse.py --in $(JOC_META) --out $(JOC_PARSED_CSV) \
	  $(XLSX_FLAGS) $(JOC_PARSED_XLSX) $(XLSX_SHEET) \
	  --evidence $(JOC_EVID) --workers $(WORKERS) --timeout $(TIMEOUT) --sleep $(SLEEP) \
	  --mailto $(MAILTO) --unpaywall-email $(UNPAYWALL_EMAIL) \
	  --force-crossref-domains doi.org,pubsonline.informs.org

parse-mksc: dirs
	$(PYTHON) scripts/run_batch_parse.py --in $(MKSC_META) --out $(MKSC_PARSED_CSV) \
	  $(XLSX_FLAGS) $(MKSC_PARSED_XLSX) $(XLSX_SHEET) \
	  --evidence $(MKSC_EVID) --workers $(WORKERS) --timeout $(TIMEOUT) --sleep $(SLEEP) \
	  --mailto $(MAILTO) --unpaywall-email $(UNPAYWALL_EMAIL) \
	  --force-crossref-domains doi.org,pubsonline.informs.org

parse-or: dirs
	$(PYTHON) scripts/run_batch_parse.py --in $(OR_META) --out $(OR_PARSED_CSV) \
	  $(XLSX_FLAGS) $(OR_PARSED_XLSX) $(XLSX_SHEET) \
	  --evidence $(OR_EVID) --workers $(WORKERS) --timeout $(TIMEOUT) --sleep $(SLEEP) \
	  --mailto $(MAILTO) --unpaywall-email $(UNPAYWALL_EMAIL) \
	  --force-crossref-domains doi.org,pubsonline.informs.org

parse-msom: dirs
	$(PYTHON) scripts/run_batch_parse.py --in $(MSOM_META) --out $(MSOM_PARSED_CSV) \
	  $(XLSX_FLAGS) $(MSOM_PARSED_XLSX) $(XLSX_SHEET) \
	  --evidence $(MSOM_EVID) --workers $(WORKERS) --timeout $(TIMEOUT) --sleep $(SLEEP) \
	  --mailto $(MAILTO) --unpaywall-email $(UNPAYWALL_EMAIL) \
	  --force-crossref-domains doi.org,pubsonline.informs.org

parse-orgsci: dirs
	$(PYTHON) scripts/run_batch_parse.py --in $(ORGSCI_META) --out $(ORGSCI_PARSED_CSV) \
	  $(XLSX_FLAGS) $(ORGSCI_PARSED_XLSX) $(XLSX_SHEET) \
	  --evidence $(ORGSCI_EVID) --workers $(WORKERS) --timeout $(TIMEOUT) --sleep $(SLEEP) \
	  --mailto $(MAILTO) --unpaywall-email $(UNPAYWALL_EMAIL) \
	  --force-crossref-domains doi.org,pubsonline.informs.org

parse-ms: dirs
	$(PYTHON) scripts/run_batch_parse.py --in $(MS_META) --out $(MS_PARSED_CSV) \
	  $(XLSX_FLAGS) $(MS_PARSED_XLSX) $(XLSX_SHEET) \
	  --evidence $(MS_EVID) --workers $(WORKERS) --timeout $(TIMEOUT) --sleep $(SLEEP) \
	  --mailto $(MAILTO) --unpaywall-email $(UNPAYWALL_EMAIL) \
	  --force-crossref-domains doi.org,pubsonline.informs.org

parse-all: parse-misq parse-isr parse-joc parse-mksc parse-or parse-msom parse-orgsci parse-ms

# ===== Summaries (OpenAI, batched) =====

SUM_SCRIPT     ?= scripts/summarize_abstracts_batched.py

SUM_MODEL      ?= gpt-4o-mini
SUM_BATCH      ?= 6
SUM_WORKERS    ?= 10
SUM_SLEEP      ?= 0.02
SUM_SELF       ?= risky      # none | risky | all

check-openai:
	@if [ -z "$$OPENAI_API_KEY" ]; then \
	  echo "ERROR: Please export OPENAI_API_KEY=sk-..."; exit 1; \
	fi

sum-misq: check-openai
	@if [ ! -f "$(MISQ_PARSED_XLSX)" ]; then echo "Missing: $(MISQ_PARSED_XLSX)"; exit 2; fi; \
	echo "MISQ: $(MISQ_PARSED_XLSX) → $(OUT_DIR)/sum_misq.xlsx"; \
	$(PYTHON) $(SUM_SCRIPT) --in "$(MISQ_PARSED_XLSX)" --out "/dev/null" --out-xlsx "$(OUT_DIR)/sum_misq.xlsx" \
	  --model "$(SUM_MODEL)" --batch-size $(SUM_BATCH) --workers $(SUM_WORKERS) --sleep $(SUM_SLEEP) --self-check $(SUM_SELF)

sum-isr: check-openai
	@if [ ! -f "$(ISR_PARSED_XLSX)" ]; then echo "Missing: $(ISR_PARSED_XLSX)"; exit 2; fi; \
	echo "ISR: $(ISR_PARSED_XLSX) → $(OUT_DIR)/sum_isr.xlsx"; \
	$(PYTHON) $(SUM_SCRIPT) --in "$(ISR_PARSED_XLSX)" --out "/dev/null" --out-xlsx "$(OUT_DIR)/sum_isr.xlsx" \
	  --model "$(SUM_MODEL)" --batch-size $(SUM_BATCH) --workers $(SUM_WORKERS) --sleep $(SUM_SLEEP) --self-check $(SUM_SELF)

sum-joc: check-openai
	@if [ ! -f "$(JOC_PARSED_XLSX)" ]; then echo "Missing: $(JOC_PARSED_XLSX)"; exit 2; fi; \
	echo "JOC: $(JOC_PARSED_XLSX) → $(OUT_DIR)/sum_joc.xlsx"; \
	$(PYTHON) $(SUM_SCRIPT) --in "$(JOC_PARSED_XLSX)" --out "/dev/null" --out-xlsx "$(OUT_DIR)/sum_joc.xlsx" \
	  --model "$(SUM_MODEL)" --batch-size $(SUM_BATCH) --workers $(SUM_WORKERS) --sleep $(SUM_SLEEP) --self-check $(SUM_SELF)

sum-mksc: check-openai
	@if [ ! -f "$(MKSC_PARSED_XLSX)" ]; then echo "Missing: $(MKSC_PARSED_XLSX)"; exit 2; fi; \
	echo "MKSC: $(MKSC_PARSED_XLSX) → $(OUT_DIR)/sum_mksc.xlsx"; \
	$(PYTHON) $(SUM_SCRIPT) --in "$(MKSC_PARSED_XLSX)" --out "/dev/null" --out-xlsx "$(OUT_DIR)/sum_mksc.xlsx" \
	  --model "$(SUM_MODEL)" --batch-size $(SUM_BATCH) --workers $(SUM_WORKERS) --sleep $(SUM_SLEEP) --self-check $(SUM_SELF)

sum-or: check-openai
	@if [ ! -f "$(OR_PARSED_XLSX)" ]; then echo "Missing: $(OR_PARSED_XLSX)"; exit 2; fi; \
	echo "OR: $(OR_PARSED_XLSX) → $(OUT_DIR)/sum_or.xlsx"; \
	$(PYTHON) $(SUM_SCRIPT) --in "$(OR_PARSED_XLSX)" --out "/dev/null" --out-xlsx "$(OUT_DIR)/sum_or.xlsx" \
	  --model "$(SUM_MODEL)" --batch-size $(SUM_BATCH) --workers $(SUM_WORKERS) --sleep $(SUM_SLEEP) --self-check $(SUM_SELF)

sum-msom: check-openai
	@if [ ! -f "$(MSOM_PARSED_XLSX)" ]; then echo "Missing: $(MSOM_PARSED_XLSX)"; exit 2; fi; \
	echo "MSOM: $(MSOM_PARSED_XLSX) → $(OUT_DIR)/sum_msom.xlsx"; \
	$(PYTHON) $(SUM_SCRIPT) --in "$(MSOM_PARSED_XLSX)" --out "/dev/null" --out-xlsx "$(OUT_DIR)/sum_msom.xlsx" \
	  --model "$(SUM_MODEL)" --batch-size $(SUM_BATCH) --workers $(SUM_WORKERS) --sleep $(SUM_SLEEP) --self-check $(SUM_SELF)

sum-orgsci: check-openai
	@if [ ! -f "$(ORGSCI_PARSED_XLSX)" ]; then echo "Missing: $(ORGSCI_PARSED_XLSX)"; exit 2; fi; \
	echo "ORGSCI: $(ORGSCI_PARSED_XLSX) → $(OUT_DIR)/sum_orgsci.xlsx"; \
	$(PYTHON) $(SUM_SCRIPT) --in "$(ORGSCI_PARSED_XLSX)" --out "/dev/null" --out-xlsx "$(OUT_DIR)/sum_orgsci.xlsx" \
	  --model "$(SUM_MODEL)" --batch-size $(SUM_BATCH) --workers $(SUM_WORKERS) --sleep $(SUM_SLEEP) --self-check $(SUM_SELF)

sum-ms: check-openai
	@if [ ! -f "$(MS_PARSED_XLSX)" ]; then echo "Missing: $(MS_PARSED_XLSX)"; exit 2; fi; \
	echo "MS: $(MS_PARSED_XLSX) → $(OUT_DIR)/sum_ms.xlsx"; \
	$(PYTHON) $(SUM_SCRIPT) --in "$(MS_PARSED_XLSX)" --out "/dev/null" --out-xlsx "$(OUT_DIR)/sum_ms.xlsx" \
	  --model "$(SUM_MODEL)" --batch-size $(SUM_BATCH) --workers $(SUM_WORKERS) --sleep $(SUM_SLEEP) --self-check $(SUM_SELF)

sum-all: sum-misq sum-isr sum-joc sum-mksc sum-or sum-msom sum-orgsci sum-ms

# ==== DID / Event-study convenience targets ====

# Script + shared flags
DID_SCRIPT   ?= scripts/did_llm_research_enriched.py
DID_OUTDIR   ?= $(OUT_DIR)
DID_SHARED   ?= --glm ols --min-n 10 --outdir $(DID_OUTDIR)

did-baseline:
	$(PYTHON) $(DID_SCRIPT) \
	  --freq Q --treated ISR,MISQ --event GPT-3 --outcome ai_share \
	  $(DID_SHARED) \
	  --event-study --K 8 --buffer 1 \
	  --start 2018 --end 2022-Q3

did-window:
	$(PYTHON) $(DID_SCRIPT) \
	  --freq Q --treated ISR,MISQ --event GPT-3 --outcome ai_share \
	  $(DID_SHARED) \
	  --event-study --K 8 --buffer 1 \
	  --start 2019 --end 2022-Q2

did-isr-only:
	$(PYTHON) $(DID_SCRIPT) \
	  --freq Q --treated ISR --event GPT-3 --outcome ai_share \
	  $(DID_SHARED) \
	  --event-study --K 8 --buffer 1 \
	  --start 2018 --end 2022-Q3

did-misq-only:
	$(PYTHON) $(DID_SCRIPT) \
	  --freq Q --treated MISQ --event GPT-3 --outcome ai_share \
	  $(DID_SHARED) \
	  --event-study --K 8 --buffer 1 \
	  --start 2018 --end 2022-Q3

# Baseline spec but OR removed from the control set in the script..
did-no-or:
	$(PYTHON) $(DID_SCRIPT) \
	  --freq Q --treated ISR,MISQ --event GPT-3 --outcome ai_share \
	  $(DID_SHARED) \
	  --event-study --K 8 --buffer 1 \
	  --start 2018 --end 2022-Q3

did-monthly:
	$(PYTHON) $(DID_SCRIPT) \
	  --freq M --treated ISR,MISQ --event GPT-3 --outcome ai_share \
	  $(DID_SHARED) \
	  --event-study --K 9 --buffer 3 \
	  --start 2018-01 --end 2022-09

did-placebo:
	$(PYTHON) $(DID_SCRIPT) \
	  --freq Q --treated ISR,MISQ --event BERT --outcome ai_share \
	  $(DID_SHARED) \
	  --event-study --K 8 --buffer 1 \
	  --start 2018 --end 2022-Q3

did-all: did-baseline did-window did-isr-only did-miss-only did-no-or did-monthly did-placebo

all: discover-all parse-all sum-all did-all

clean:
	rm -rf $(OUT_DIR) __pycache__ */__pycache__
