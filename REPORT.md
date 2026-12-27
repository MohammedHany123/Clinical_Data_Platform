# Design and results

**Answer: 66 patients.** The pipeline, an independent raw-CSV query, and `crosscheck.py` agree.

**Design.** Four CSVs → in-memory DuckDB → validated, normalized, pseudonymized tables → `clean.duckdb` → count-only API.

| Rule | Rows affected |
|---|---:|
| Exact repeated observations removed | 1,249 |
| Medication STOP before START: STOP blanked, row kept | 70 |
| Generic drug names normalized | 371,210 |
| Unit labels standardized / globulin values normalized to g/dL | 14,670 / 12,773 |
| HbA1c mmol/mol conversions | 0 |

**Query and rules.** Use earliest metformin START; age is measured on that calendar date; diagnosis code 44054006 may be from any date; HbA1c code 4548-4 must be >5.7 on a strictly later calendar day. Dates are output as DATE for 3,539 patients, 35,874 conditions, 371,210 medications and 1,479,160 observations; timestamp rows whose time is discarded: 0, 0, 371,210 and 1,479,160. No time-zone conversion is applied. Exact repeats are removed only when every field matches. Globulin is standardized to g/dL: values labeled g/L below 10 are treated as already g/dL; larger values are divided by 10. A blank STOP or death date can mean ongoing or alive, so it remains NULL; a bad STOP is blanked without discarding its valid START.

**Blanks and invalid rows.** Blank required IDs, dates, codes and values are rejected if present; they were all zero in this input. Kept: death date 2,000; condition STOP 22,007; medication STOP 11,819. All 51,831 blank-unit observations across 19 codes are text/categorical, not numeric; no numeric code mixes blank and nonblank units, so they remain unitless. Empty IDs are left NULL, not given invented tokens: encounter 69,531; passport 104; driver licence 55; maiden name 2,424; suffix 3,477; prefix 60. Blank unused fields are not published: reason code/description 83,270 each, ZIP 1,660, marital status 292. Those fields are unnecessary for this query; other unused location, financial and demographic columns are also omitted. The pipeline prints every blank-column count and disposition.

**Bad inputs tested.** Wrong unit, impossible/pre-birth date, unknown patient and implausible HbA1c are rejected with a reason. Short/extra-field lines are logged once; unparseable quoting stops with only the filename. A same-day HbA1c is not counted. Small/single-person queries and SQL-injection text are refused. In the supplied data, the only rejected rows are the 1,249 exact repeats; other rejection rules affected zero rows.

**Privacy.** Patient IDs are replaced with stable keyed pseudonyms. Names, addresses, SSN, licence, passport, encounter and payer IDs are replaced with stable keyed IDs; birthplace and other location fields are removed. Empty identifiers remain NULL. The API writes no request log. Each patient's dates shift back 1–365 days across all files; age is computed before shifting. Rare text results are blanked. Pseudonymized data is not guaranteed anonymous: rare diagnoses and very old ages may identify someone.

**Combined queries.** Counts below 10, including zero, are refused, but two allowed counts can be subtracted to isolate one person. This is not defended against. Logging and limits alone are not enough; it would take a restricted set of queries plus differential privacy.

**Limits and omissions.** Drug names use text rules and a small brand table, not a full RxNorm lookup. Authentication, a UI and differential privacy were left out to keep the system small and testable.

**Own feature.** `crosscheck.py` recalculates the answer from the raw files without using pipeline code. The idea came from wanting a second opinion on the headline number, so that one bug could not quietly decide it.

**AI log.** I used Claude to plan and draft the code, tests and report, and an AI agent to audit and patch them. I ran the code on the real data. What went wrong and what changed:
- The first unit rule rejected 14,680 valid lab rows: changed to unit aliases.
- The first stop-date rule dropped 70 prescriptions: now only the STOP is blanked.
- The first drug-name rule left brand names and product text: added cleanup rules and a brand table.
- The first cross-check crashed on an impossible date: it now skips invalid dates.
- The agent turned off strict CSV parsing, which silently cut extra fields: rejected and reverted.
- The audit marked blank units as a failure: rejected, because those codes are consistently unitless.
- In this final review, the agent found that `--out` could overwrite non-CSV files; it limited output paths to `.duckdb` and added a regression test.
- This review found drug/date normalization counts missing from the run log and report; it added aggregate counts only, explained blank-field dispositions, and documented a short terminal demo.