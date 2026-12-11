.PHONY: test eval eval-real app seed

test:
	python -m pytest -q

eval:
	python -m disruption_desk.evaluate --runs 3

# Requires LLM_PROVIDER and provider credentials/config in .env; never silently falls back to MockLLM.
eval-real:
	python -m disruption_desk.evaluate --real --runs 3

app:
	streamlit run disruption_desk/dashboard.py --server.address 0.0.0.0

seed:
	python -m disruption_desk.seed_data
