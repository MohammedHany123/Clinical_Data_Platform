# Design and results

**Answer: 66 patients.** Same result from the pipeline and from an independent script on the raw files.

**Design.** CSVs → in-memory DuckDB → cleaning → pseudonymizing and date shifting → `clean.duckdb` → count-only API.

| Rule | Rows affected |
|---|---|
| Exact repeated rows removed (observations) | 1,249 |
| STOP 2–6 days before START: STOP blanked, row kept | 70 |
| Equivalent unit labels standardized (ALT, AST, ALP, eGFR) | 14,670 |
| Globulin values 2.0–3.5 labeled g/L relabeled g/dL | 12,773 |
| HbA1c converted from mmol/mol | 0 |

Blank STOP and death dates are kept. Unknown patients, impossible dates and unexpected units are rejected and logged without identifiers.

**Privacy.** Patient IDs are replaced with keyed hashes. Names, ID numbers, addresses, location, race and encounter IDs are not published. Each patient's dates shift back 1–365 days; age is calculated before shifting. Text results seen in fewer than 10 patients are blanked.

**Combined queries.** Two allowed counts can be subtracted to isolate one person. Defenses would be logins, query logs and limits, fixed thresholds and age bands, and rounding or differential privacy. None is implemented.

**Limits.** The data is pseudonymized, not guaranteed anonymous: rare diagnoses and very old ages may identify someone. Generic drug names come from a text rule, not an RxNorm lookup. Unit rules cover what this dataset showed.

**Left out, to keep it small and reliable:** authentication, a user interface, RxNorm mapping, differential privacy.

**Own feature.** `crosscheck.py` recalculates the answer from raw data, to catch errors introduced by cleaning or date shifting. The idea came from wanting proof that the headline number did not depend on one piece of code.

**AI log.** I used Claude to choose the problem, plan, write the pipeline, API, tests, cross-check and this draft. I ran them on the real data and reported the output.
- Wrong: its first unit rule rejected 14,680 valid lab rows. Changed to unit aliases after inspecting the units.
- Wrong: its first stop-date rule dropped 70 whole prescriptions. Changed to blank only the STOP.
- Wrong: the first cross-check crashed on an impossible date. Changed to skip invalid dates.
- Wrong: its first drug-name rule left brand names, product codes and a truncated "vitamin b". Found by listing all names; fixed with cleanup rules and a brand table.