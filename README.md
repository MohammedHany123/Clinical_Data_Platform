# Mini Clinical Data Platform

## Setup
    python3 -m venv .venv
    source .venv/bin/activate
    pip install -r requirements.txt
Put the four CSV files in `data/` (not included in this repo).

## Run
    python pipeline.py --data data --out clean.duckdb   # build, report, answer
    python crosscheck.py data                           # independent recalculation
    pytest -v                                           # bad-input tests
    python api.py clean.duckdb                          # count API on 127.0.0.1:8000

The pipeline output path must end in `.duckdb`; it cannot be a CSV or be inside the input folder.

## Short terminal demo
Run the pipeline to show the answer, `pytest -v` to show the bad-input cases,
and `python crosscheck.py data` to independently confirm the answer.

## API
    /count?diagnosis=44054006
    /count?drug=metformin&lab=4548-4&above=5.7&gender=F
Counts only. Results under 10 (including 0) are refused. Filters are not ordered in time.

## Live demo (made-up data)
https://clinical-data-platform.onrender.com/count?diagnosis=44054006
The answer of 66 comes from the hackathon dataset, run locally.