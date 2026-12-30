"""Who already has a claim on this company's assets?

    python liens_before_lending.py CO "Ball Corporation"

Looks the company up for its exact legal name, then searches UCC liens
under that name. Costs 2 credits. Use the state where it was formed.
"""

import sys

from sosfinder import SOSfinder

state, name = sys.argv[1:3]
client = SOSfinder()

company = client.search(state, name).get("bestMatch")
if not company:
    sys.exit(f"{name} isn't in the {state} registry")
print(f"{company['name']}: {company['status']}")

liens = client.search_ucc(state, company["name"])
if liens.get("blocked"):
    sys.exit("The UCC office didn't answer. Try again shortly.")

active = [lien for lien in liens["results"] if lien["isActive"] is not False]
print(f"{len(active)} lien(s) active, or with a status the state doesn't show")
for lien in active:
    lenders = {party["name"] for party in lien["securedParties"]}
    print(f"- {lien['fileNumber']}, lapses {lien['lapseDate']}: {', '.join(sorted(lenders))}")
    if lien["collateral"]:
        print(f"  {lien['collateral'][:160]}")
