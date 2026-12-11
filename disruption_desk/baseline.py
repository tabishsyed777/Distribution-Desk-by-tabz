"""Naive, database-backed counterfactual used in reports (trust alerts, cheapest carrier)."""
from .evaluate import all_scenarios, baseline_run
from .seed_data import generate_world,DB_DEFAULT

def run(db_path=DB_DEFAULT):
    generate_world(db_path=db_path)
    return [{'scenario':s['id'],'set':s['_set'],**baseline_run(s,db_path)} for s in all_scenarios()]

if __name__=='__main__':
    for row in run(): print(row)
