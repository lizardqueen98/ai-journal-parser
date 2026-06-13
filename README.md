# ai-journal-parser (UTD venues)

Automated pipeline to **discover article DOIs via Crossref** and **parse publisher pages** into a clean CSV:

`author, title, year, publication, volume, issue, DOI, link, abstract, keyword, open_access`

Supported journals:
- **MIS Quarterly (MISQ)**
- **Information Systems Research (ISR)**
- **INFORMS Journal on Computing (JOC)**
- **Marketing Science (MKSC)**
- **Operations Research (OR)**
- **Manufacturing & Service Operations Management (MSOM)**
- **Organization Science (ORGSCI)**
- **Management Science (MS)**

All outputs are written to `data/`.

---

## Prereqs

- Python 3.10+ (venv recommended)
- Install deps:
  ```bash
  python -m pip install --upgrade pip
  pip install -r requirements.txt

## Quick Start

make install

# Discover URLs
make discover-misq MAILTO=name.last@mail.com
make discover-isr  MAILTO=name.last@mail.com
make discover-joc  MAILTO=name.last@mail.com
make discover-mksc MAILTO=name.last@mail.com

# Parse to get abstracts (if not working adjust workers, timeout & sleep; for me TIMEOUT=15 SLEEP=0 worked)
make parse-misq  WORKERS=6 TIMEOUT=40 SLEEP=0.4 MAILTO=name.last@mail.com UNPAYWALL_EMAIL=name.last@mail.com
make parse-isr   WORKERS=6 TIMEOUT=40 SLEEP=0.4 MAILTO=name.last@mail.com UNPAYWALL_EMAIL=name.last@mail.com
make parse-joc   WORKERS=6 TIMEOUT=40 SLEEP=0.4 MAILTO=name.last@mail.com UNPAYWALL_EMAIL=name.last@mail.com
make parse-mksc  WORKERS=6 TIMEOUT=40 SLEEP=0.4 MAILTO=name.last@mail.com UNPAYWALL_EMAIL=name.last@mail.com

# Extract summaries & AI Tags
make sum-or sum-msom sum-orgsci sum-misq sum-ist sum-joc sum-mksc

# Run DID and Event Study (baseline + robustness/sensitivity checks)
make did-baseline did-window did-isr-only did-miss-only did-no-or did-monthly did-placebo

