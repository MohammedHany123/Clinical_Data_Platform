"""Count-only query API.  Run: python api.py [clean.duckdb]

GET /count?diagnosis=44054006&drug=metformin&lab=4548-4&above=5.7&gender=F
Filters are combined with AND and are not ordered in time.
"""
import json, math, sys
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qsl, urlsplit
import duckdb
import os

MIN_GROUP = 10
ALLOWED = {"diagnosis", "drug", "lab", "above", "below", "gender"}
REFUSED = {"error": f"refused: fewer than {MIN_GROUP} patients"}


def count(con, params):
    """Return (status, body). Never returns rows, IDs or small counts."""
    unknown = set(params) - ALLOWED
    if unknown:
        return 400, {"error": "unsupported parameter"}
    if not {"diagnosis", "drug", "lab"} & set(params):
        return 400, {"error": "give a diagnosis, drug or lab"}
    if ("above" in params or "below" in params) and "lab" not in params:
        return 400, {"error": "above/below need a lab code"}

    where, values = [], []
    if "diagnosis" in params:
        where.append("EXISTS (SELECT 1 FROM conditions c WHERE c.patient_id = p.patient_id "
                     "AND c.code = ?)")
        values.append(params["diagnosis"])
    if "drug" in params:
        where.append("EXISTS (SELECT 1 FROM medications m WHERE m.patient_id = p.patient_id "
                     "AND m.generic_name = ?)")
        values.append(params["drug"].lower())
    if "lab" in params:
        lab = "o.patient_id = p.patient_id AND o.code = ?"
        values.append(params["lab"])
        for name, op in (("above", ">"), ("below", "<")):
            if name in params:
                try:
                    number = float(params[name])
                except ValueError:
                    number = math.nan
                if not math.isfinite(number):
                    return 400, {"error": f"{name} must be a number"}
                lab += f" AND o.value_num {op} ?"
                values.append(number)
        where.append(f"EXISTS (SELECT 1 FROM observations o WHERE {lab})")
    if "gender" in params:
        where.append("p.gender = ?")
        values.append(params["gender"])

    n = con.execute("SELECT count(*) FROM patients p WHERE " + " AND ".join(where),
                    values).fetchone()[0]
    # Zero is refused too, so "nobody" and "a few people" look the same.
    return (403, REFUSED) if n < MIN_GROUP else (200, {"patients": n})


def serve(db, port=8000):
    con = duckdb.connect(db, read_only=True)

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass  # request URLs can contain identifiers, so log nothing

        def do_GET(self):
            url = urlsplit(self.path)
            pairs = parse_qsl(url.query, keep_blank_values=True)
            params = dict(pairs)
            if url.path != "/count":
                status, body = 404, {"error": "only /count exists"}
            elif len(params) != len(pairs):
                status, body = 400, {"error": "repeated parameter"}
            else:
                status, body = count(con, params)
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps(body).encode())

    print(f"Listening on http://127.0.0.1:{port}/count")
    host = "0.0.0.0" if "PORT" in os.environ else "127.0.0.1"
    port = int(os.environ.get("PORT", port))
    HTTPServer((host, port), Handler).serve_forever()

if __name__ == "__main__":
    serve(sys.argv[1] if len(sys.argv) > 1 else "clean.duckdb")