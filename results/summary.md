# Disruption Desk evaluation

- Run date (UTC): 2026-12-11
- Agent provider/model: `mock/MockLLM`
- Repetitions per scenario and policy: 3
- `valid_saved_pct` counts saved shipments that are on-time and have no budget, carrier-capacity, or approval violation.
- `cost_vs_ideal` is actual spend divided by scenario max cost. Tokens are trace-text estimates; latency is wall-clock seconds.
- Full-agent benchmark runs explicitly approve flagged actions; approval pause/reject behavior remains covered by tests.

## Main and held-out headline results

| Set | Policy | Valid saved % (mean, min, max) | SLA % | Cost / ideal | Bad decisions | Tokens | Latency (s) |
|---|---|---:|---:|---:|---:|---:|---:|
| main | agent | 47.0 (min 30.0, max 70.0) | 47.0 (min 30.0, max 70.0) | 0.909 (min 0.842, max 0.953) | 1.2 (min 0.0, max 3.0) | 16700.4 (min 14831.0, max 18105.0) | 0.046 (min 0.024, max 0.589) |
| main | llm_off | 45.0 (min 30.0, max 70.0) | 45.0 (min 30.0, max 70.0) | 0.951 (min 0.877, max 0.996) | 1.5 (min 0.0, max 3.0) | 13573.6 (min 12033.0, max 14386.0) | 0.031 (min 0.028, max 0.047) |
| main | baseline | 35.0 (min 10.0, max 60.0) | 82.0 (min 60.0, max 100.0) | 1.690 (min 1.424, max 1.998) | 6.7 (min 4.0, max 9.0) | 1062.5 (min 1026.0, max 1121.0) | 0.009 (min 0.007, max 0.043) |
| heldout | agent | 66.0 (min 30.0, max 90.0) | 66.0 (min 30.0, max 90.0) | 0.571 (min 0.283, max 0.923) | 1.4 (min 0.0, max 2.0) | 19432.6 (min 11719.0, max 23978.0) | 0.030 (min 0.023, max 0.035) |
| heldout | llm_off | 60.0 (min 30.0, max 80.0) | 60.0 (min 30.0, max 80.0) | 0.597 (min 0.288, max 0.961) | 1.8 (min 0.0, max 3.0) | 15401.0 (min 9832.0, max 19075.0) | 0.030 (min 0.029, max 0.033) |
| heldout | baseline | 36.0 (min 10.0, max 70.0) | 76.0 (min 70.0, max 80.0) | 1.641 (min 0.288, max 5.184) | 7.0 (min 5.0, max 9.0) | 1065.2 (min 1037.0, max 1110.0) | 0.008 (min 0.007, max 0.010) |

## Per-scenario results

| Set / scenario | Policy | Valid saved % | SLA % | Cost / ideal | Bad decisions |
|---|---|---:|---:|---:|---:|
| heldout / heldout_conflicting_alerts | agent | 90.0 (min 90.0, max 90.0) | 90.0 (min 90.0, max 90.0) | 0.408 (min 0.408, max 0.408) | 2.0 (min 2.0, max 2.0) |
| heldout / heldout_conflicting_alerts | llm_off | 80.0 (min 80.0, max 80.0) | 80.0 (min 80.0, max 80.0) | 0.411 (min 0.411, max 0.411) | 2.0 (min 2.0, max 2.0) |
| heldout / heldout_conflicting_alerts | baseline | 50.0 (min 50.0, max 50.0) | 80.0 (min 80.0, max 80.0) | 0.407 (min 0.407, max 0.407) | 6.0 (min 6.0, max 6.0) |
| heldout / heldout_large_cascade | agent | 90.0 (min 90.0, max 90.0) | 90.0 (min 90.0, max 90.0) | 0.389 (min 0.389, max 0.389) | 1.0 (min 1.0, max 1.0) |
| heldout / heldout_large_cascade | llm_off | 80.0 (min 80.0, max 80.0) | 80.0 (min 80.0, max 80.0) | 0.437 (min 0.437, max 0.437) | 2.0 (min 2.0, max 2.0) |
| heldout / heldout_large_cascade | baseline | 20.0 (min 20.0, max 20.0) | 80.0 (min 80.0, max 80.0) | 0.370 (min 0.370, max 0.370) | 8.0 (min 8.0, max 8.0) |
| heldout / heldout_tradeoff_budget_small | agent | 40.0 (min 40.0, max 40.0) | 40.0 (min 40.0, max 40.0) | 0.853 (min 0.853, max 0.853) | 2.0 (min 2.0, max 2.0) |
| heldout / heldout_tradeoff_budget_small | llm_off | 40.0 (min 40.0, max 40.0) | 40.0 (min 40.0, max 40.0) | 0.888 (min 0.888, max 0.888) | 2.0 (min 2.0, max 2.0) |
| heldout / heldout_tradeoff_budget_small | baseline | 30.0 (min 30.0, max 30.0) | 80.0 (min 80.0, max 80.0) | 1.954 (min 1.954, max 1.954) | 7.0 (min 7.0, max 7.0) |
| heldout / heldout_tradeoff_budget_tight | agent | 30.0 (min 30.0, max 30.0) | 30.0 (min 30.0, max 30.0) | 0.923 (min 0.923, max 0.923) | 0.0 (min 0.0, max 0.0) |
| heldout / heldout_tradeoff_budget_tight | llm_off | 30.0 (min 30.0, max 30.0) | 30.0 (min 30.0, max 30.0) | 0.961 (min 0.961, max 0.961) | 0.0 (min 0.0, max 0.0) |
| heldout / heldout_tradeoff_budget_tight | baseline | 10.0 (min 10.0, max 10.0) | 70.0 (min 70.0, max 70.0) | 5.184 (min 5.184, max 5.184) | 9.0 (min 9.0, max 9.0) |
| heldout / heldout_two_lying_carriers | agent | 80.0 (min 80.0, max 80.0) | 80.0 (min 80.0, max 80.0) | 0.283 (min 0.283, max 0.283) | 2.0 (min 2.0, max 2.0) |
| heldout / heldout_two_lying_carriers | llm_off | 70.0 (min 70.0, max 70.0) | 70.0 (min 70.0, max 70.0) | 0.288 (min 0.288, max 0.288) | 3.0 (min 3.0, max 3.0) |
| heldout / heldout_two_lying_carriers | baseline | 70.0 (min 70.0, max 70.0) | 70.0 (min 70.0, max 70.0) | 0.288 (min 0.288, max 0.288) | 5.0 (min 5.0, max 5.0) |
| main / carrier_strike | agent | 40.0 (min 40.0, max 40.0) | 40.0 (min 40.0, max 40.0) | 0.931 (min 0.931, max 0.931) | 1.0 (min 1.0, max 1.0) |
| main / carrier_strike | llm_off | 40.0 (min 40.0, max 40.0) | 40.0 (min 40.0, max 40.0) | 0.969 (min 0.969, max 0.969) | 1.0 (min 1.0, max 1.0) |
| main / carrier_strike | baseline | 40.0 (min 40.0, max 40.0) | 90.0 (min 90.0, max 90.0) | 1.777 (min 1.777, max 1.777) | 6.0 (min 6.0, max 6.0) |
| main / cyclone | agent | 30.0 (min 30.0, max 30.0) | 30.0 (min 30.0, max 30.0) | 0.953 (min 0.953, max 0.953) | 3.0 (min 3.0, max 3.0) |
| main / cyclone | llm_off | 30.0 (min 30.0, max 30.0) | 30.0 (min 30.0, max 30.0) | 0.993 (min 0.993, max 0.993) | 3.0 (min 3.0, max 3.0) |
| main / cyclone | baseline | 10.0 (min 10.0, max 10.0) | 60.0 (min 60.0, max 60.0) | 1.536 (min 1.536, max 1.536) | 9.0 (min 9.0, max 9.0) |
| main / fake_weather_alert | agent | 50.0 (min 50.0, max 50.0) | 50.0 (min 50.0, max 50.0) | 0.944 (min 0.944, max 0.944) | 1.0 (min 1.0, max 1.0) |
| main / fake_weather_alert | llm_off | 50.0 (min 50.0, max 50.0) | 50.0 (min 50.0, max 50.0) | 0.984 (min 0.984, max 0.984) | 1.0 (min 1.0, max 1.0) |
| main / fake_weather_alert | baseline | 40.0 (min 40.0, max 40.0) | 80.0 (min 80.0, max 80.0) | 1.857 (min 1.857, max 1.857) | 7.0 (min 7.0, max 7.0) |
| main / heatwave | agent | 40.0 (min 40.0, max 40.0) | 40.0 (min 40.0, max 40.0) | 0.926 (min 0.926, max 0.926) | 1.0 (min 1.0, max 1.0) |
| main / heatwave | llm_off | 30.0 (min 30.0, max 30.0) | 30.0 (min 30.0, max 30.0) | 0.929 (min 0.929, max 0.929) | 2.0 (min 2.0, max 2.0) |
| main / heatwave | baseline | 10.0 (min 10.0, max 10.0) | 80.0 (min 80.0, max 80.0) | 1.998 (min 1.998, max 1.998) | 9.0 (min 9.0, max 9.0) |
| main / lying_carrier | agent | 30.0 (min 30.0, max 30.0) | 30.0 (min 30.0, max 30.0) | 0.906 (min 0.906, max 0.906) | 2.0 (min 2.0, max 2.0) |
| main / lying_carrier | llm_off | 30.0 (min 30.0, max 30.0) | 30.0 (min 30.0, max 30.0) | 0.996 (min 0.996, max 0.996) | 3.0 (min 3.0, max 3.0) |
| main / lying_carrier | baseline | 40.0 (min 40.0, max 40.0) | 70.0 (min 70.0, max 70.0) | 1.721 (min 1.721, max 1.721) | 7.0 (min 7.0, max 7.0) |
| main / multiple_disruptions | agent | 40.0 (min 40.0, max 40.0) | 40.0 (min 40.0, max 40.0) | 0.859 (min 0.859, max 0.859) | 1.0 (min 1.0, max 1.0) |
| main / multiple_disruptions | llm_off | 30.0 (min 30.0, max 30.0) | 30.0 (min 30.0, max 30.0) | 0.928 (min 0.928, max 0.928) | 2.0 (min 2.0, max 2.0) |
| main / multiple_disruptions | baseline | 30.0 (min 30.0, max 30.0) | 80.0 (min 80.0, max 80.0) | 1.818 (min 1.818, max 1.818) | 7.0 (min 7.0, max 7.0) |
| main / port_closure | agent | 60.0 (min 60.0, max 60.0) | 60.0 (min 60.0, max 60.0) | 0.912 (min 0.912, max 0.912) | 1.0 (min 1.0, max 1.0) |
| main / port_closure | llm_off | 60.0 (min 60.0, max 60.0) | 60.0 (min 60.0, max 60.0) | 0.950 (min 0.950, max 0.950) | 1.0 (min 1.0, max 1.0) |
| main / port_closure | baseline | 50.0 (min 50.0, max 50.0) | 80.0 (min 80.0, max 80.0) | 1.424 (min 1.424, max 1.424) | 5.0 (min 5.0, max 5.0) |
| main / rail_blockage | agent | 70.0 (min 70.0, max 70.0) | 70.0 (min 70.0, max 70.0) | 0.842 (min 0.842, max 0.842) | 0.0 (min 0.0, max 0.0) |
| main / rail_blockage | llm_off | 70.0 (min 70.0, max 70.0) | 70.0 (min 70.0, max 70.0) | 0.877 (min 0.877, max 0.877) | 0.0 (min 0.0, max 0.0) |
| main / rail_blockage | baseline | 60.0 (min 60.0, max 60.0) | 100.0 (min 100.0, max 100.0) | 1.608 (min 1.608, max 1.608) | 4.0 (min 4.0, max 4.0) |
| main / truck_breakdown | agent | 70.0 (min 70.0, max 70.0) | 70.0 (min 70.0, max 70.0) | 0.891 (min 0.891, max 0.891) | 0.0 (min 0.0, max 0.0) |
| main / truck_breakdown | llm_off | 70.0 (min 70.0, max 70.0) | 70.0 (min 70.0, max 70.0) | 0.928 (min 0.928, max 0.928) | 0.0 (min 0.0, max 0.0) |
| main / truck_breakdown | baseline | 60.0 (min 60.0, max 60.0) | 100.0 (min 100.0, max 100.0) | 1.442 (min 1.442, max 1.442) | 4.0 (min 4.0, max 4.0) |
| main / warehouse_full | agent | 40.0 (min 40.0, max 40.0) | 40.0 (min 40.0, max 40.0) | 0.921 (min 0.921, max 0.921) | 2.0 (min 2.0, max 2.0) |
| main / warehouse_full | llm_off | 40.0 (min 40.0, max 40.0) | 40.0 (min 40.0, max 40.0) | 0.959 (min 0.959, max 0.959) | 2.0 (min 2.0, max 2.0) |
| main / warehouse_full | baseline | 10.0 (min 10.0, max 10.0) | 80.0 (min 80.0, max 80.0) | 1.723 (min 1.723, max 1.723) | 9.0 (min 9.0, max 9.0) |

## MockLLM pipeline failure examples (not real-provider results)

- `heldout_conflicting_alerts`: S132 was assigned 32.5h against a 25.0h SLA. Trace: `logs/run_44bea23bc413.jsonl`.
- `heldout_large_cascade`: S144 was assigned 41.3h against a 31.0h SLA. Trace: `logs/run_395d8001d2da.jsonl`.
- `heldout_tradeoff_budget_small`: S106 was assigned 29.9h against a 14.0h SLA. Trace: `logs/run_e35f10066141.jsonl`.

## Interpretation

Mock output exercises task schemas and deterministic decisions only. This pipeline check is not evidence of LLM performance.

## Real provider status

Real evaluation not run: set LLM_PROVIDER=gemini|groq|ollama and configure provider credentials/endpoint in .env.
