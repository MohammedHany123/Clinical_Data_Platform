"""Bad-input tests on made-up data.  Run: pytest -v"""
import csv
from datetime import date
import duckdb
import pytest
import api, pipeline

MET = "24 HR Metformin hydrochloride 500 MG Extended Release Oral Tablet"
HEADERS = {
    "patients": "Id,BIRTHDATE,DEATHDATE,GENDER,PREFIX,FIRST,LAST,SUFFIX,MAIDEN,"
                "ADDRESS,SSN,DRIVERS,PASSPORT",
    "conditions": "START,STOP,PATIENT,CODE,DESCRIPTION",
    "medications": "START,STOP,PATIENT,CODE,DESCRIPTION",
    "observations": "DATE,PATIENT,CODE,DESCRIPTION,VALUE,UNITS,TYPE",
}


def lab(patient="raw0", date="2012-01-01T00:00:00Z", value="7", unit="%"):
    return [date, patient, "4548-4", "A1c", value, unit, "numeric"]


def write_inputs(tmp_path, extra_labs=(), base_lab_date="2011-03-02T01:00:00Z"):
    data_dir = tmp_path / "data"
    data_dir.mkdir(exist_ok=True)
    ids = [f"raw{i}" for i in range(12)]
    rows = {
        "patients": [[i, "1960-02-29", "", "F", "PrefixMarker", "Secretname",
                      "LastMarker", "SuffixMarker", "MaidenMarker", "AddressMarker",
                      "SSNMarker", "DriverMarker", "PassportMarker"] for i in ids],
        "conditions": [["2010-01-01", "", i, "44054006", "Diabetes"] for i in ids],
        "medications": [["2011-03-01T23:00:00Z", "", i, "860975", MET] for i in ids],
        "observations": [lab(i, base_lab_date, "6.5") for i in ids] + list(extra_labs),
    }
    for name, data in rows.items():
        with open(data_dir / f"{name}.csv", "w", newline="") as f:
            writer = csv.writer(f, lineterminator="\n")
            writer.writerow(HEADERS[name].split(","))
            writer.writerows(data)
    return data_dir


def build(tmp_path, extra_labs=(), base_lab_date="2011-03-02T01:00:00Z"):
    data_dir = write_inputs(tmp_path, extra_labs, base_lab_date)
    out = tmp_path / "clean.duckdb"
    answer = pipeline.run(data_dir, out, tmp_path / "key")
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


def test_generic_drug_normalization_is_counted(tmp_path, capsys):
    con, answer = build(tmp_path)
    output = capsys.readouterr().out
    assert "Medication rows with generic-name normalization: 12" in output
    assert "  patients | 12 | 0\n" in output
    assert "  conditions | 12 | 0\n" in output
    assert "  medications | 12 | 12\n" in output
    assert "  observations | 12 | 12\n" in output
    assert con.execute(
        "SELECT count(*) FROM fixes WHERE action = 'generic drug name normalized'"
    ).fetchone()[0] == 0
    assert answer == 12


def test_blank_field_counts_include_dispositions(tmp_path, capsys):
    build(tmp_path)
    output = capsys.readouterr().out
    assert "patients | DEATHDATE | 12 | kept" in output
    assert "conditions | STOP | 12 | kept" in output
    assert "patients | FIRST | 0 | replaced" in output
    assert "patients | PREFIX | 0 | replaced" in output
    assert "patients | SUFFIX | 0 | replaced" in output


def test_malformed_csv_line_is_logged_once(tmp_path):
    data_dir = write_inputs(tmp_path)
    with (data_dir / "observations.csv").open("a") as f:
        f.write("2011-03-02T01:00:00Z,raw0\n")
    out = tmp_path / "clean.duckdb"
    answer = pipeline.run(data_dir, out, tmp_path / "key")
    con = duckdb.connect(str(out), read_only=True)
    assert con.execute(
        "SELECT count(*) FROM rejects WHERE source = 'observations' "
        "AND reason = 'malformed CSV line'"
    ).fetchone()[0] == 1
    assert answer == 12


def test_unparseable_file_error_omits_row_content(tmp_path):
    data_dir = write_inputs(tmp_path)
    with (data_dir / "observations.csv").open("a") as f:
        f.write('2011-03-02T01:00:00Z,raw0,4548-4,"private-sentinel\n')
    with pytest.raises(SystemExit) as exc:
        pipeline.run(data_dir, tmp_path / "clean.duckdb", tmp_path / "key")
    assert "observations.csv" in str(exc.value)
    assert "private-sentinel" not in str(exc.value)


def test_output_path_cannot_overwrite_csv_or_data(tmp_path):
    data_dir = write_inputs(tmp_path)
    patient_file = data_dir / "patients.csv"
    original = patient_file.read_bytes()
    csv_output = tmp_path / "existing.csv"
    csv_output.write_text("keep")
    other_output = tmp_path / "notes.md"
    other_output.write_text("keep")

    with pytest.raises(SystemExit, match="cannot be a CSV file"):
        pipeline.run(data_dir, csv_output, tmp_path / "key")
    with pytest.raises(SystemExit, match="must end in .duckdb"):
        pipeline.run(data_dir, other_output, tmp_path / "key")
    with pytest.raises(SystemExit, match="inside the data folder"):
        pipeline.run(data_dir, data_dir / "result.duckdb", tmp_path / "key")
    with pytest.raises(SystemExit, match="cannot be a CSV file"):
        pipeline.run(data_dir, patient_file, tmp_path / "key")

    assert csv_output.read_text() == "keep"
    assert other_output.read_text() == "keep"
    assert patient_file.read_bytes() == original


def test_same_day_hba1c_does_not_count(tmp_path):
    _, answer = build(tmp_path, base_lab_date="2011-03-01T01:00:00Z")
    assert answer == 0


def test_date_shift_preserves_intervals_across_tables(tmp_path):
    con, answer = build(tmp_path)
    patient_id = con.execute(
        "SELECT patient_id FROM patients ORDER BY patient_id LIMIT 1"
    ).fetchone()[0]
    shifted = {
        "birth": con.execute(
            "SELECT birth_date FROM patients WHERE patient_id = ?", [patient_id]
        ).fetchone()[0],
        "condition": con.execute(
            "SELECT start_date FROM conditions WHERE patient_id = ?", [patient_id]
        ).fetchone()[0],
        "medication": con.execute(
            "SELECT start_date FROM medications WHERE patient_id = ?", [patient_id]
        ).fetchone()[0],
        "observation": con.execute(
            "SELECT obs_date FROM observations WHERE patient_id = ?", [patient_id]
        ).fetchone()[0],
    }
    original = {
        "birth": date(1960, 2, 29),
        "condition": date(2010, 1, 1),
        "medication": date(2011, 3, 1),
        "observation": date(2011, 3, 2),
    }
    offsets = {
        (shifted[key] - original[key]).days for key in original
    }
    assert len(offsets) == 1
    assert (shifted["medication"] - shifted["condition"]).days == (
        original["medication"] - original["condition"]
    ).days
    assert (shifted["observation"] - shifted["medication"]).days == (
        original["observation"] - original["medication"]
    ).days
    assert answer == 12


def test_injection_text_is_treated_as_a_value(tmp_path):
    con, _ = build(tmp_path)
    assert api.count(con, {"diagnosis": "' OR 1=1 --"})[0] == 403


def test_no_identifiers_in_output(tmp_path):
    con, _ = build(tmp_path)
    patient_columns = {
        row[0] for row in con.execute("DESCRIBE patients").fetchall()
    }
    assert {"prefix_id", "suffix_id"} <= patient_columns
    sentinels = (
        "raw", "PrefixMarker", "Secretname", "LastMarker", "SuffixMarker",
        "MaidenMarker", "AddressMarker", "SSNMarker", "DriverMarker", "PassportMarker",
    )
    for (table,) in con.execute("SHOW TABLES").fetchall():
        text = str(con.execute(f"SELECT * FROM {table}").fetchall())
        assert not any(value in text for value in sentinels)

def test_extra_field_is_rejected_not_truncated(tmp_path):
    data_dir = write_inputs(tmp_path)
    with (data_dir / "observations.csv").open("a") as f:
        f.write("2012-01-01,raw0,4548-4,A1c,7,%,numeric,EXTRA\n")
    out = tmp_path / "clean.duckdb"
    pipeline.run(data_dir, out, tmp_path / "key")
    con = duckdb.connect(str(out), read_only=True)
    assert con.execute("SELECT reason FROM rejects").fetchall() == [("malformed CSV line",)]