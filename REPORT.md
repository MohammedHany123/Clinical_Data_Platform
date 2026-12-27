# Design and results

**Answer: 66 patients.** The pipeline and a separate raw-CSV cross-check agree.

**Design.** Four CSVs → in-memory DuckDB → validated, normalized, pseudonymized tables → `clean.duckdb` → count-only API.

| Rule | Rows affected |
|---|---:|
| Exact repeated observations removed | 1,249 |
| Medication STOP before START: STOP blanked, row kept | 70 |
| Equivalent unit labels standardized | 14,670 |
| Globulin unit corrections (g/L label on g/dL values) | 12,773 |
| HbA1c converted from mmol/mol | 0 |

**Why.** Timestamps are cut to the date as written, with no time-zone conversion, because the question uses calendar dates. Repeats are removed only when every column matches, so no information is lost. A blank STOP or death date can mean ongoing or alive, so those rows are kept. A bad STOP does not make the START wrong, so only STOP is blanked. Unknown patients and impossible dates are rejected because they cannot be trusted; this dataset had none.

**Blanks.** Kept: death date 2,000; condition STOP 22,007; medication STOP 11,819; units 51,831 (19 unitless text codes, mostly smoking status; no numeric code mixes blank and non-blank units). Blank identifiers stay blank: encounter 69,531; passport 104; licence 55; maiden name 2,424; suffix 3,477; prefix 60. Not published: reason code and description 83,270 each; ZIP 1,660; marital 292. The pipeline prints the full breakdown.

**Bad inputs tested.** Wrong unit, impossible date, pre-birth date, unknown patient and implausible HbA1c are rejected with a reason. Short or over-long CSV lines are logged. A same-day HbA1c is not counted. Narrow queries and injection text are refused.

**Privacy.** Patient IDs are replaced with stable keyed pseudonyms. Names, addresses, SSN, licence, passport, encounter and payer IDs are replaced with stable keyed IDs; birthplace and other location fields are removed. The API writes no request log. Each patient's dates shift back 1–365 days across all files; age is computed before shifting. Rare text results are blanked. Pseudonymized data is not guaranteed anonymous: rare diagnoses and very old ages may identify someone.

**Combined queries.** Counts below 10, including zero, are refused, but two allowed counts can be subtracted to isolate one person. This is not defended against. Logging and limits alone are not enough; it would take a restricted set of queries plus differential privacy.

**Limits and omissions.** Drug names use text rules and a small brand table, not a full RxNorm lookup. A CSV that mixes line-ending styles or has unreadable quoting stops the run with the file name. Authentication, a UI and differential privacy were left out to keep the system small and testable.

**Own feature.** `crosscheck.py` recalculates the answer from the raw files without using pipeline code. The idea came from wanting a second opinion on the headline number, so that one bug could not quietly decide it.

**AI log.** I used Claude to plan and draft the code, tests and report, and an AI agent to audit and patch them. I ran the code on the real data. What went wrong and what changed:
- The first unit rule rejected 14,680 valid lab rows: changed to unit aliases.
- The first stop-date rule dropped 70 prescriptions: now only the STOP is blanked.
- The first drug-name rule left brand names and product text: added cleanup rules and a brand table.
- The first cross-check crashed on an impossible date: it now skips invalid dates.
- The agent turned off strict CSV parsing, which silently cut extra fields: rejected and reverted.
- The audit marked blank units as a failure: rejected, because those codes are consistently unitless.
- In this final review, the agent found that `--out` could overwrite non-CSV files; it limited output paths to `.duckdb` and added a regression test.