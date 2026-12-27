"""Bad-input tests on made-up data.  Run: pytest -v"""
import csv
import duckdb
import pytest
import api, pipeline

MET = "24 HR Metformin hydrochloride 500 MG Extended Release Oral Tablet"
HEADERS = {
    "patients": "Id,BIRTHDATE,DEATHDATE,GENDER,FIRST",
    "conditions": "START,STOP,PATIENT,CODE,DESCRIPTION",
    "medications": "START,STOP,PATIENT,CODE,DESCRIPTION",
    "observations": "DATE,PATIENT,CODE,DESCRIPTION,VALUE,UNITS,TYPE",
}


def lab(patient="raw0", date="2012-01-01T00:00:00Z", value="7", unit="%"):
    return [date, patient, "4548-4", "A1c", value, unit, "numeric"]


def build(tmp_path, extra_labs=()):
    ids = [f"raw{i}" for i in range(12)]
    rows = {
        "patients": [[i, "1960-02-29", "", "F", "Secretname"] for i in ids],
        "conditions": [["2010-01-01", "", i, "44054006", "Diabetes"] for i in ids],
        "medications": [["2011-03-01T23:00:00Z", "", i, "860975", MET] for i in ids],
        "observations": [lab(i, "2011-03-02T01:00:00Z", "6.5") for i in ids] + list(extra_labs),
    }
    for name, data in rows.items():
        with open(tmp_path / f"{name}.csv", "w", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(HEADERS[name].split(","))
            writer.writerows(data)
    out = tmp_path / "clean.duckdb"
    answer = pipeline.run(tmp_path, out, tmp_path / "key")
    return duckdb.connect(str(out), read_only=True), answer


@pytest.mark.parametrize("row, reason", [
    (lab(unit="mg/dL"), "unexpected unit"),
    (lab(date="2011-02-30T00:00:00Z"), "bad date"),
    (lab(date="1900-01-01T00:00:00Z"), "dated before birth"),
    (lab(patient="ghost"), "unknown or blank patient"),
    (lab(value="999"), "implausible HbA1c"),
])
def test_bad_lab_row_is_rejected_with_reason(tmp_path, row, reason):
    con, answer = build(tmp_path, [row])
    assert con.execute("SELECT reason FROM rejects").fetchall() == [(reason,)]
    assert answer == 12


@pytest.mark.parametrize("params", [
    {"diagnosis": "44054006", "lab": "4548-4", "above": "9"},  # singles out one person
    {"diagnosis": "no-such-code"},
])
def test_small_counts_are_refused(tmp_path, params):
    con, _ = build(tmp_path, [lab(value="9.5")])
    assert api.count(con, params) == (403, api.REFUSED)


def test_large_count_is_allowed(tmp_path):
    con, _ = build(tmp_path)
    assert api.count(con, {"drug": "metformin"}) == (200, {"patients": 12})


def test_injection_text_is_treated_as_a_value(tmp_path):
    con, _ = build(tmp_path)
    assert api.count(con, {"diagnosis": "' OR 1=1 --"})[0] == 403


def test_no_identifiers_in_output(tmp_path):
    con, _ = build(tmp_path)
    for (table,) in con.execute("SHOW TABLES").fetchall():
        text = str(con.execute(f"SELECT * FROM {table}").fetchall())
        assert "raw" not in text and "Secretname" not in text