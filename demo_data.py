"""Made-up patients for the hosted demo. No real or hackathon data is used."""
import csv
import random
from pathlib import Path

random.seed(1)
MET = "24 HR Metformin hydrochloride 500 MG Extended Release Oral Tablet"
tables = {
    "patients": [["Id", "BIRTHDATE", "DEATHDATE", "GENDER"]],
    "conditions": [["START", "STOP", "PATIENT", "CODE", "DESCRIPTION"]],
    "medications": [["START", "STOP", "PATIENT", "CODE", "DESCRIPTION"]],
    "observations": [["DATE", "PATIENT", "CODE", "DESCRIPTION", "VALUE", "UNITS", "TYPE"]],
}

for i in range(500):
    pid = f"demo{i}"
    tables["patients"].append([pid, f"{random.randint(1940, 2000)}-06-15", "",
                               random.choice("MF")])
    diabetic = random.random() < 0.4
    if diabetic:
        tables["conditions"].append(["2010-01-01", "", pid, "44054006", "Diabetes"])
        tables["medications"].append(["2011-03-01", "", pid, "860975", MET])
    value = round(random.uniform(5.8, 9.0) if diabetic else random.uniform(4.0, 6.0), 1)
    tables["observations"].append(["2012-05-01", pid, "4548-4", "HbA1c", value,
                                   "%", "numeric"])

folder = Path("demo_data")
folder.mkdir(exist_ok=True)
for name, rows in tables.items():
    with open(folder / f"{name}.csv", "w", newline="") as f:
        csv.writer(f).writerows(rows)
print("Wrote made-up data to demo_data/")