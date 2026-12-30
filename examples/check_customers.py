"""Check a CSV of companies against their state registries.

    python check_customers.py customers.csv > checked.csv

The input needs two columns, name and state. Each row costs 1 credit.
"""

import csv
import sys

from sosfinder import SOSfinder, SOSfinderError

FIELDS = ["name", "state", "registered_name", "status", "formed", "registered_agent", "note"]

client = SOSfinder()
writer = csv.DictWriter(sys.stdout, FIELDS)
writer.writeheader()

with open(sys.argv[1], newline="", encoding="utf-8-sig") as file:
    for row in csv.DictReader(file):
        out = {"name": row["name"], "state": row["state"]}
        try:
            data = client.search(row["state"], row["name"])
        except SOSfinderError as err:
            out["note"] = str(err)
        else:
            best = data.get("bestMatch") or {}
            out.update(
                registered_name=best.get("name"),
                status=best.get("status"),
                formed=best.get("formationDate"),
                registered_agent=best.get("registeredAgentName"),
            )
            if data.get("blocked"):
                out["note"] = "state site didn't answer, try again"
            elif not best:
                out["note"] = "not found"
        writer.writerow(out)
