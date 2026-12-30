# SOSfinder for Python

Look up any US company in its state's official business registry, find the liens against it, screen it for sanctions, or run the whole KYB check in one call.

[![test](https://github.com/SOSfinderAPI/sosfinder-python/actions/workflows/test.yml/badge.svg)](https://github.com/SOSfinderAPI/sosfinder-python/actions/workflows/test.yml)

```python
from sosfinder import SOSfinder

client = SOSfinder()  # reads SOS_API_KEY
company = client.search("CO", "Ball Corporation")["bestMatch"]

print(company["name"], "|", company["status"], "|", company["registeredAgentName"])
# BALL CORPORATION | Good Standing | C T CORPORATION SYSTEM
```

It covers all 50 states and DC, and has no dependencies. Python 3.9 or later.

## Install

```bash
pip install git+https://github.com/SOSfinderAPI/sosfinder-python
```

[Get an API key](https://www.sosfinder.com/signup) (50 free lookups a month, no card) and set it:

```bash
export SOS_API_KEY=your_key
```

## From the terminal

```console
$ sosfinder search CO "Ball Corporation"
BALL CORPORATION
  Status            Good Standing
  Type              Foreign Corporation
  ID                19871044097
  Formed            01/09/1956
  Jurisdiction      Indiana
  Registered agent  C T CORPORATION SYSTEM

$ sosfinder ucc CO "Ball Corporation"
1 lien(s) in Colorado

2005F025358  Active
  Type              UCC financing statement
  Filed             2005-03-07
  Lapses            2030-03-07
  Secured party     DE LAGE LANDEN FINANCIAL SERVICES, INC.
```

There's also `screen`, `kyb`, `usage` and `states`. Add `--json` to any of them for the full answer.

## What you can call

| Method | What it does | Credits |
|---|---|---|
| `search(state, name)` | Company record: status, type, formation date, registered agent, addresses, officers, filings | 1 |
| `search_ucc(state, value)` | UCC liens by debtor, secured party or file number, in 32 states | 1 |
| `screen_sanctions(name)` | A business or person against OFAC, other US, UN and UK lists | 1 |
| `verify_business(name, state)` | KYB report: registration, liens and sanctions, summed up as clear, review or fail | 5 or 8 |
| `usage()` | Your plan and credits left | Free |
| `ucc_states()`, `sanctions_lists()` | What's covered. No key needed | Free |

Each one returns the API's JSON as a dict, with `credits_charged` and `credits_remaining` on it. The [API docs](https://www.sosfinder.com/docs) describe every field.

## Good to know

**States publish different things.** A field the state doesn't publish is `None`. Some give no officers, and a few give no registered agent.

**Check `blocked` before you read "not found".** `blocked: True` means the state's site didn't answer. You aren't charged; try again shortly.

**Search liens in the state of formation.** That's where a UCC-1 against a company is filed, whatever state it works in.

**A sanctions hit is a potential match** for a person to review. If `complete` is `False`, a list couldn't be loaded, so don't treat it as a clean result.

## Errors

```python
from sosfinder import InvalidRequestError, PaymentRequiredError, SOSfinderError

try:
    client.search("ZZ", "Acme")
except InvalidRequestError as err:      # Unsupported state: 'ZZ'
    print(err)
except PaymentRequiredError:            # out of credits
    ...
except SOSfinderError:                  # everything else
    ...
```

Rate limits and server errors are retried twice. Timeouts aren't, because the lookup may already have run and been charged.

## Examples

- [check_customers.py](examples/check_customers.py) checks a CSV of companies against their registries
- [liens_before_lending.py](examples/liens_before_lending.py) finds who already has a claim on a company's assets

## More

[JavaScript client](https://github.com/SOSfinderAPI/sosfinder-node) · [MCP server for AI assistants](https://github.com/SOSfinderAPI/sosfinder-mcp) · [Every state's own search page](https://github.com/SOSfinderAPI/secretary-of-state-business-search)

Questions or bugs: [open an issue](https://github.com/SOSfinderAPI/sosfinder-python/issues) or write to support@sosfinder.com. Never put your API key in an issue.

MIT licensed. SOSfinder is not affiliated with any government agency.
