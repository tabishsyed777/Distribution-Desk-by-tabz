# Contributing to Distribution Desk

Use a reproducible disruption scenario to explain how a change affects dispatch decisions. Keep evaluations on the mock provider for routine development.

## Reproduce the change

Create a disposable Python environment. Run the following in a fresh checkout so seeding cannot overwrite a working database.

```sh
python -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
make seed
make test
make eval
```

## What to include in a pull request

Identify the scenario, the decision that changed and any constraints that must still hold. Label mock results clearly. Real-provider evaluation is a separate experiment and can incur charges.

Start from a new branch off `main`. Keep the change focused and include a regression case for any bug fix. Describe what you ran and which checks you skipped. Use synthetic examples and remove credentials, local paths and customer data from logs before sharing them.
