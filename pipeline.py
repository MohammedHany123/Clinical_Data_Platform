"""Raw CSVs -> cleaned, pseudonymized, date-shifted DuckDB file.

Usage: python pipeline.py --data data --out clean.duckdb
"""
import argparse, hashlib, hmac, re, secrets
from pathlib import Path
import duckdb

REQUIRED = {
    "patients": ["Id", "BIRTHDATE", "DEATHDATE", "GENDER"],
    "conditions": ["START", "STOP", "PATIENT", "CODE", "DESCRIPTION"],
    "medications": ["START", "STOP", "PATIENT", "CODE", "DESCRIPTION"],
    "observations": ["DATE", "PATIENT", "CODE", "DESCRIPTION", "VALUE", "UNITS", "TYPE"],
}
DATE_RE = r"^\d{4}-\d{2}-\d{2}(T\d{2}:\d{2}:\d{2}Z)?$"
MIN_GROUP = 10

# (LOINC code, unit as written) -> standard unit; same quantity, only the label differs.
UNIT_ALIASES = {
    ("1742-6", "[iU]/L"): "U/L",
    ("1920-8", "[iU]/L"): "U/L",
    ("6768-6", "[iU]/L"): "U/L",
    ("33914-3", "mL/min"): "mL/min/{1.73_m2}",
}


def day(col):
    """The calendar date as written; NULL if malformed or impossible."""
    return (f"CASE WHEN regexp_matches(trim({col}), '{DATE_RE}') "
            f"THEN try_cast(substr(trim({col}), 1, 10) AS DATE) END")


EE = "ethinyl estradiol"
# Products listed by brand only. Norinyl appears only as 1+50 in this data.
BRANDS = {
    "camila": "norethindrone", "errin": "norethindrone", "jolivette": "norethindrone",
    "mirena": "levonorgestrel", "kyleena": "levonorgestrel", "liletta": "levonorgestrel",
    "levora": f"{EE} / levonorgestrel", "seasonique": f"{EE} / levonorgestrel",
    "trinessa": f"{EE} / norgestimate", "ortho tri-cyclen": f"{EE} / norgestimate",
    "yaz": f"drospirenone / {EE}", "natazia": "dienogest / estradiol valerate",
    "estrostep fe": f"{EE} / ferrous fumarate / norethindrone",
    "nuvaring": f"{EE} / etonogestrel", "verzenio": "abemaciclib",
    "pulmozyme (dornase alfa)": "dornase alfa", "norinyl": "mestranol / norethindrone"
}
SPELLING = {"vitamin b 12": "vitamin b12", "hydrocholoride": "hydrochloride",
            "abuse-deterrent": " ", "transdermal patch": " ", "bitartrate": " ",
            "cyclosporine modified": "cyclosporine"}


def generic_name(description):
    """'24 HR Metformin hydrochloride 500 MG ... Tablet' -> 'metformin'."""
    text = re.sub(r"\[.*?\]|\{|\}", " ", (description or "").lower())
    text = re.sub(r"\bnda\d+\b", " ", text)
    for old, new in SPELLING.items():
        text = text.replace(old, new)
    names = []
    for part in re.split(r"\s+/\s+|(?<=[a-z]{6})/(?=[a-z]{6})", text.strip()):
        part = re.sub(r"^\W*(\d+(\.\d+)?\s*(hr|actuat|ml|mg)\s+)+", "", part.strip())
        part = re.split(r"\s\d", part)[0].replace("hydrochloride", "")
        name = " ".join(part.split())
        names.append(BRANDS.get(name, name))
    return " / ".join(dict.fromkeys(n for n in names if n))


def load_key(path):
    """Secret key that keeps pseudonyms stable between runs. Never commit it."""
    if not path.exists():
        path.write_text(secrets.token_hex(32))
    return path.read_text().strip().encode()


def reject(con, table, condition, reason):
    """Log rows matching the condition, then remove them. No raw values logged."""
    con.execute(f"INSERT INTO rejects SELECT '{table}', row_no, '{reason}' "
                f"FROM {table} WHERE {condition}")
    con.execute(f"DELETE FROM {table} WHERE {condition}")


def ingest(con, folder):
    con.execute("CREATE TABLE rejects (source VARCHAR, row_no BIGINT, reason VARCHAR)")
    con.execute("CREATE TABLE fixes (source VARCHAR, row_no BIGINT, action VARCHAR)")
    for table, needed in REQUIRED.items():
        path = str(folder / f"{table}.csv").replace("'", "''")
        con.execute(f"""CREATE TABLE {table} AS
            SELECT row_number() OVER () AS row_no, *
            FROM read_csv('{path}', header=true, all_varchar=true, delim=',',
                          quote='"', escape='"', store_rejects=true,
                          rejects_table='bad_{table}', rejects_scan='scan_{table}')""")
        cols = [r[0] for r in con.execute(f"DESCRIBE {table}").fetchall()]
        missing = set(needed) - set(cols)
        if missing:
            raise SystemExit(f"{table}.csv is missing columns: {sorted(missing)}")
        con.execute(f"INSERT INTO rejects SELECT '{table}', line, 'malformed CSV line' "
                    f"FROM bad_{table}")
        # Exact repeats across every original column: keep the first one.
        group = ", ".join(f'"{c}"' for c in cols if c != "row_no")
        con.execute(f"""CREATE TEMP TABLE keep AS
            SELECT min(row_no) AS row_no FROM {table} GROUP BY {group}""")
        reject(con, table, "row_no NOT IN (SELECT row_no FROM keep)", "exact repeat")
        con.execute("DROP TABLE keep")


def clean_patients(con):
    reject(con, "patients", "nullif(trim(Id), '') IS NULL", "blank patient id")
    reject(con, "patients", "Id IN (SELECT Id FROM patients GROUP BY Id HAVING count(*) > 1)",
           "conflicting rows for one patient id")
    born = day("BIRTHDATE")
    reject(con, "patients", f"({born}) IS NULL OR ({born}) > current_date",
           "bad birth date")
    died = day("DEATHDATE")
    reject(con, "patients", f"nullif(trim(DEATHDATE), '') IS NOT NULL AND "
           f"(({died}) IS NULL OR ({died}) < ({born}) OR ({died}) > current_date)",
           "bad death date")


def clean_events(con, table, date_col):
    start = day(date_col)
    reject(con, table, "PATIENT IS NULL OR PATIENT NOT IN (SELECT Id FROM patients)",
           "unknown or blank patient")
    reject(con, table, "nullif(trim(CODE), '') IS NULL", "blank code")
    reject(con, table, f"({start}) IS NULL OR ({start}) > current_date", "bad date")
    reject(con, table, f"({start}) < (SELECT {day('p.BIRTHDATE')} FROM patients p "
           f"WHERE p.Id = {table}.PATIENT)", "dated before birth")
    if table != "observations":
        stop = day("STOP")
        # The START is still valid, so keep the row and blank only the bad STOP.
        bad = (f"nullif(trim(STOP), '') IS NOT NULL AND "
               f"(({stop}) IS NULL OR ({stop}) < ({start}))")
        con.execute(f"INSERT INTO fixes SELECT '{table}', row_no, 'bad stop date blanked' "
                    f"FROM {table} WHERE {bad}")
        con.execute(f"UPDATE {table} SET STOP = NULL WHERE {bad}")


def clean_labs(con):
    """One unit per lab code. HbA1c is fixed to %, others use their commonest unit."""
    reject(con, "observations", "nullif(trim(VALUE), '') IS NULL", "blank value")
    reject(con, "observations", "TYPE = 'numeric' AND "
           "(try_cast(VALUE AS DOUBLE) IS NULL OR NOT isfinite(try_cast(VALUE AS DOUBLE)))",
           "non-numeric value")
    # IFCC mmol/mol -> NGSP %
    converted = con.execute("""UPDATE observations SET
        VALUE = CAST(round(CAST(VALUE AS DOUBLE) * 0.09148 + 2.152, 2) AS VARCHAR), UNITS = '%'
        WHERE CODE = '4548-4' AND TYPE = 'numeric' AND trim(UNITS) = 'mmol/mol'""").fetchone()[0]
    for (code, old), new in UNIT_ALIASES.items():
        where = f"CODE = '{code}' AND trim(UNITS) = '{old}'"
        con.execute(f"INSERT INTO fixes SELECT 'observations', row_no, 'unit label standardized' "
                    f"FROM observations WHERE {where}")
        con.execute(f"UPDATE observations SET UNITS = '{new}' WHERE {where}")
    # Globulin: values labeled g/L below 10 are really g/dL; larger ones are true g/L.
    where = "CODE = '10834-0' AND trim(UNITS) = 'g/L' AND TYPE = 'numeric'"
    con.execute(f"INSERT INTO fixes SELECT 'observations', row_no, 'globulin unit corrected' "
                f"FROM observations WHERE {where}")
    con.execute(f"""UPDATE observations SET UNITS = 'g/dL', VALUE = CASE
        WHEN CAST(VALUE AS DOUBLE) < 10 THEN VALUE
        ELSE CAST(CAST(VALUE AS DOUBLE) / 10 AS VARCHAR) END WHERE {where}""")
    con.execute("""CREATE TABLE units AS
        SELECT CODE, unit FROM (
            SELECT CODE, coalesce(trim(UNITS), '') AS unit,
                   row_number() OVER (PARTITION BY CODE ORDER BY count(*) DESC,
                                      coalesce(trim(UNITS), '')) AS rank
            FROM observations WHERE TYPE = 'numeric' GROUP BY 1, 2)
        WHERE rank = 1""")
    con.execute("UPDATE units SET unit = '%' WHERE CODE = '4548-4'")
    reject(con, "observations", "TYPE = 'numeric' AND coalesce(trim(UNITS), '') <> "
           "(SELECT unit FROM units u WHERE u.CODE = observations.CODE)", "unexpected unit")
    reject(con, "observations", "CODE = '4548-4' AND (TYPE IS DISTINCT FROM 'numeric' "
           "OR try_cast(VALUE AS DOUBLE) NOT BETWEEN 2 AND 20)", "implausible HbA1c")
    return converted


def pseudonymize(con, key):
    """Made-up patient IDs, plus one date offset per patient (1-365 days back)."""
    con.execute("CREATE TABLE ids (raw VARCHAR, pid VARCHAR, shift INTEGER)")
    rows = []
    for (raw,) in con.execute("SELECT Id FROM patients").fetchall():
        digest = hmac.new(key, raw.encode(), hashlib.sha256).hexdigest()
        rows.append((raw, "P" + digest[:16], -(1 + int(digest[16:24], 16) % 365)))
    con.executemany("INSERT INTO ids VALUES (?, ?, ?)", rows)

    con.execute("CREATE TABLE drugs (description VARCHAR, generic VARCHAR)")
    drugs = con.execute("SELECT DISTINCT DESCRIPTION FROM medications").fetchall()
    con.executemany("INSERT INTO drugs VALUES (?, ?)",
                    [(d, generic_name(d)) for (d,) in drugs])


def publish(con, out):
    """Write only safe columns to the output file. Raw data stays in memory."""
    def shifted(col):
        return f"(({day(col)}) + i.shift)"

    born, start = day("p.BIRTHDATE"), day("e.START")
    # Age is computed on true dates, so shifting (and leap years) cannot change it.
    age = (f"year({start}) - year({born}) - CAST((month({start}) * 100 + day({start})) "
           f"< (month({born}) * 100 + day({born})) AS INTEGER)")
    Path(out).unlink(missing_ok=True)
    target = str(out).replace("'", "''")
    con.execute(f"ATTACH '{target}' AS clean")
    con.execute(f"""CREATE TABLE clean.patients AS
        SELECT i.pid AS patient_id, {shifted('p.BIRTHDATE')} AS birth_date,
               {shifted('p.DEATHDATE')} AS death_date, p.GENDER AS gender
        FROM patients p JOIN ids i ON i.raw = p.Id""")
    con.execute(f"""CREATE TABLE clean.conditions AS
        SELECT i.pid AS patient_id, {shifted('e.START')} AS start_date,
               {shifted('e.STOP')} AS stop_date, trim(e.CODE) AS code,
               e.DESCRIPTION AS description
        FROM conditions e JOIN ids i ON i.raw = e.PATIENT""")
    con.execute(f"""CREATE TABLE clean.medications AS
        SELECT i.pid AS patient_id, {shifted('e.START')} AS start_date,
               {shifted('e.STOP')} AS stop_date, trim(e.CODE) AS code,
               d.generic AS generic_name, {age} AS age_at_start
        FROM medications e JOIN ids i ON i.raw = e.PATIENT
        JOIN patients p ON p.Id = e.PATIENT
        JOIN drugs d ON d.description IS NOT DISTINCT FROM e.DESCRIPTION""")
    # Rare free-text values could identify someone, so they are blanked.
    con.execute(f"""CREATE TEMP TABLE common_text AS
        SELECT CODE, VALUE FROM observations WHERE TYPE IS DISTINCT FROM 'numeric'
        GROUP BY 1, 2 HAVING count(DISTINCT PATIENT) >= {MIN_GROUP}""")
    con.execute(f"""CREATE TABLE clean.observations AS
        SELECT i.pid AS patient_id, {shifted('e.DATE')} AS obs_date, trim(e.CODE) AS code,
               e.DESCRIPTION AS description,
               CASE WHEN e.TYPE = 'numeric' THEN CAST(e.VALUE AS DOUBLE) END AS value_num,
               c.VALUE AS value_text, trim(e.UNITS) AS unit
        FROM observations e JOIN ids i ON i.raw = e.PATIENT
        LEFT JOIN common_text c ON c.CODE = e.CODE AND c.VALUE = e.VALUE
             AND e.TYPE IS DISTINCT FROM 'numeric'""")
    con.execute("CREATE TABLE clean.rejects AS SELECT * FROM rejects")
    con.execute("CREATE TABLE clean.fixes AS SELECT * FROM fixes")


ANSWER_SQL = """
WITH first_met AS (
    SELECT patient_id, min(start_date) AS first_date,
           arg_min(age_at_start, start_date) AS age
    FROM clean.medications WHERE generic_name LIKE '%metformin%' GROUP BY 1)
SELECT count(*) FROM first_met f
WHERE f.age >= 18
  AND EXISTS (SELECT 1 FROM clean.conditions c
              WHERE c.patient_id = f.patient_id AND c.code = '44054006')
  AND EXISTS (SELECT 1 FROM clean.observations o
              WHERE o.patient_id = f.patient_id AND o.code = '4548-4'
                AND o.value_num > 5.7 AND o.obs_date > f.first_date)
"""


def run(data, out, key_file=".pseudonym_key"):
    con = duckdb.connect()
    ingest(con, Path(data))
    clean_patients(con)
    for table, col in [("conditions", "START"), ("medications", "START"),
                       ("observations", "DATE")]:
        clean_events(con, table, col)
    converted = clean_labs(con)
    pseudonymize(con, load_key(Path(key_file)))
    publish(con, out)

    print("Removed rows:")
    for row in con.execute("SELECT source, reason, count(*) FROM rejects "
                           "GROUP BY 1, 2 ORDER BY 1, 2").fetchall():
        print("  %s | %s | %d" % row)
    print("Corrected rows (kept):")
    for row in con.execute("SELECT source, action, count(*) FROM fixes "
                           "GROUP BY 1, 2 ORDER BY 1, 2").fetchall():
        print("  %s | %s | %d" % row)
    print(f"HbA1c rows converted to %: {converted}")
    n = con.execute(ANSWER_SQL).fetchone()[0]
    print("Answer:", n if n >= MIN_GROUP else f"suppressed (under {MIN_GROUP})")
    return n


if __name__ == "__main__":
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("--data", required=True)
    args.add_argument("--out", default="clean.duckdb")
    a = args.parse_args()
    run(a.data, a.out)