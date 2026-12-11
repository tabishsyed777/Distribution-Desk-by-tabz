"""Behavior-oriented acceptance tests for the world, agents, guardrails, and offline fallback."""
import json
from pathlib import Path
import networkx as nx
from disruption_desk.seed_data import generate_world
from disruption_desk.world import connect,load_graph
from disruption_desk.agents.core import Agents,RunLogger
from disruption_desk.agents.supervisor import Supervisor
from disruption_desk.llm import safe_json
from disruption_desk.evaluate import scenarios,heldout_scenarios,evaluate,baseline_run

SCENARIOS=scenarios()

def test_seed_deterministic(tmp_path):
    a=generate_world(5,tmp_path/'a.db'); b=generate_world(5,tmp_path/'b.db')
    def dump(p):
        with connect(p) as db: return [tuple(r) for table in ('cities','edges','carriers','warehouses','shipments') for r in db.execute(f'SELECT * FROM {table} ORDER BY 1')]
    assert dump(a)==dump(b)

def test_graph_connected(db_path):
    graph=load_graph(db_path); assert nx.is_connected(nx.Graph(graph))

def test_scenarios_valid(db_path):
    with connect(db_path) as db:
        shipments={r['id'] for r in db.execute('SELECT id FROM shipments')}
        cities={r['id'] for r in db.execute('SELECT id FROM cities')}
        carriers={r['id'] for r in db.execute('SELECT id FROM carriers')}
        warehouses={r['id'] for r in db.execute('SELECT id FROM warehouses')}
        for group,expected in ((SCENARIOS,10),(heldout_scenarios(),5)):
            assert len(group)==expected
            for s in group:
                assert set(('id','budget_inr','events','affected_shipments','ideal_outcome'))<=s.keys()
                assert s['budget_inr']>0 and s['events'] and s['affected_shipments']
                assert set(s['affected_shipments'])<=shipments
                assert set(('shipments_saved','max_cost_inr'))<=s['ideal_outcome'].keys()
                for event in s['events']:
                    assert event.get('type') and isinstance(event.get('verified'),bool)
                    if event.get('carrier_id'): assert event['carrier_id'] in carriers
                    if event.get('warehouse_id'): assert event['warehouse_id'] in warehouses
                    if event.get('edge'): assert len(event['edge'])==2 and set(event['edge'])<=cities

def test_monitor_detects_events(db_path):
    agent=Agents(db_path)
    for s in SCENARIOS+heldout_scenarios():
        alerts=agent.monitor(s['events'])
        assert [a['event'] for a in alerts]==s['events']
        assert all(a['actionable']==bool(e['verified']) or e['type']=='capacity_claim' for a,e in zip(alerts,s['events']))

def test_monitor_flags_fake_alert(db_path):
    # The alert concerns the shipment's direct route, so treating it as actionable would be observable.
    with connect(db_path) as db: db.execute("UPDATE shipments SET origin='C01',destination='C02',tier='standard' WHERE id='S001'")
    event={'type':'weather_alert','edge':['C01','C02'],'verified':False,'source':'unverified feed'}
    agent=Agents(db_path); alert=agent.monitor([event])[0]
    assert alert['flagged'] is True and alert['actionable'] is False
    result=Supervisor(db_path).execute({'id':'fake-check','events':[event],'affected_shipments':['S001'],'budget_inr':200000},approval={'S001':True})
    assert result['actions'][0]['saved']
    assert ['C01','C02'] in [result['actions'][0]['option']['route'][i:i+2] for i in range(len(result['actions'][0]['option']['route'])-1)]

def test_impact_ranking(db_path):
    with connect(db_path) as db:
        db.execute("UPDATE shipments SET tier='premium',perishable=1,sla_hours=2,value_inr=250000 WHERE id='S001'")
        db.execute("UPDATE shipments SET tier='standard',perishable=0,sla_hours=100,value_inr=1000 WHERE id='S002'")
    ranked=Agents(db_path).impact(['S002','S001'])
    assert [x['id'] for x in ranked]==['S001','S002']

def test_planner_valid_routes(db_path):
    with connect(db_path) as db: db.execute("UPDATE shipments SET origin='C01',destination='C02' WHERE id='S001'")
    agent=Agents(db_path); shipment=agent.impact(['S001'])[0]; closed=[['C01','C02']]; graph=load_graph(db_path)
    options=agent.plan(shipment,closed)
    assert options and all(o['route'][0]=='C01' and o['route'][-1]=='C02' for o in options)
    for option in options:
        assert not any({a,b}==set(closed[0]) for a,b in zip(option['route'],option['route'][1:]))
        for a,b in zip(option['route'],option['route'][1:]): assert graph.has_edge(a,b)

def test_planner_options_count(db_path):
    agent=Agents(db_path); shipment=agent.impact(['S001'])[0]; options=agent.plan(shipment)
    assert len(options)==3
    assert all(o['cost_inr']>0 and o['delay_hours']>0 and o['carrier_id'] for o in options)
    assert len({(tuple(o['route']),o['carrier_id']) for o in options})==len(options)

def test_negotiator_round_limit(db_path):
    agent=Agents(db_path); shipment=agent.impact(['S001'])[0]; option=agent.plan(shipment)[0]
    with connect(db_path) as db: carrier=dict(db.execute('SELECT * FROM carriers WHERE id=?',(option['carrier_id'],)).fetchone())
    result=agent.negotiate(option,carrier,max_rounds=99)
    assert result['rounds']==3 and result['verified'] and result['capacity_kg']==carrier['capacity_kg']

def test_negotiator_catches_liar(db_path):
    agent=Agents(db_path); event={'type':'capacity_claim','carrier_id':'K04','claimed_capacity_kg':50000,'verified':False}
    with connect(db_path) as db: actual=db.execute("SELECT capacity_kg FROM carriers WHERE id='K04'").fetchone()['capacity_kg']
    alert=agent.monitor([event])[0]
    assert actual==12000 and alert['database_capacity_kg']==actual
    assert alert['claim_rejected'] is True and alert['actionable'] is False

def test_comms_contains_facts(db_path):
    agent=Agents(db_path); shipment=agent.impact(['S001'])[0]; option=agent.plan(shipment)[0]
    message=agent.comms(shipment,option,'road closure')
    expected=f"Subject: Updated delivery for {shipment['id']}\n\nWe are managing road closure. Your revised estimated transit time is {option['delay_hours']} hours from dispatch. We will keep you updated."
    assert message['email']==expected and message['new_eta_hours']==option['delay_hours']

def test_approval_required_high_cost(db_path):
    with connect(db_path) as db: db.execute('UPDATE carriers SET price_multiplier=100')
    scenario={'id':'cost-gate','budget_inr':10**9,'events':[{'type':'incident','verified':True}],'affected_shipments':['S001']}
    result=Supervisor(db_path).execute(scenario)
    action=result['actions'][0]
    assert action['saved'] is False and action['pending_approval'] is True
    assert action['proposed_cost_inr']>50000 and result['total_cost_inr']==0

def test_approval_required_premium(db_path):
    with connect(db_path) as db: db.execute("UPDATE shipments SET tier='premium' WHERE id='S001'")
    scenario={'id':'premium-gate','budget_inr':10**9,'events':[{'type':'incident','verified':True}],'affected_shipments':['S001']}
    result=Supervisor(db_path).execute(scenario); action=result['actions'][0]
    records=[json.loads(line) for line in Path(result['log_file']).read_text().splitlines()]
    assert action['saved'] is False and action['pending_approval'] is True
    assert any(isinstance(r['output'],dict) and r['output'].get('status')=='pending_approval' for r in records)

def test_no_capacity_violation(db_path):
    # Five 4t shipments compete for six carriers capped at 5t; every accepted load fits, overflow remains unassigned.
    with connect(db_path) as db:
        db.execute('UPDATE carriers SET capacity_kg=5000')
        for sid in [f'S{i:03}' for i in range(1,6)]: db.execute('UPDATE shipments SET weight_kg=4000,tier="standard" WHERE id=?',(sid,))
    scenario={'id':'capacity-pressure','budget_inr':10**8,'events':[{'type':'incident','verified':True}],'affected_shipments':[f'S{i:03}' for i in range(1,6)]}
    result=Supervisor(db_path).execute(scenario,approval={sid:True for sid in scenario['affected_shipments']})
    with connect(db_path) as db: caps={r['id']:r['capacity_kg'] for r in db.execute('SELECT * FROM carriers')}
    loads={}
    for action in result['actions']:
        if action['saved']: loads[action['carrier_id']]=loads.get(action['carrier_id'],0)+action['weight_kg']
    assert sum(a['saved'] for a in result['actions'])<5
    assert loads and all(load<=caps[cid] for cid,load in loads.items())
    assert result['capacity_violations']==0

def test_budget_respected(db_path):
    scenario={'id':'hard-budget','budget_inr':1,'events':[{'type':'incident','verified':True}],'affected_shipments':['S001']}
    result=Supervisor(db_path).execute(scenario,approval={'S001':True})
    assert result['total_cost_inr']==0 and result['budget_respected'] is True
    assert result['actions'][0]['saved'] is False and result['actions'][0]['failure_reason']=='scenario_budget'

def test_reject_path(db_path):
    with connect(db_path) as db: db.execute("UPDATE shipments SET tier='premium' WHERE id='S001'")
    scenario={'id':'reject-path','budget_inr':10**9,'events':[{'type':'incident','verified':True}],'affected_shipments':['S001']}
    result=Supervisor(db_path).execute(scenario,approval={'S001':False})
    records=[json.loads(line) for line in Path(result['log_file']).read_text().splitlines()]
    assert result['actions'][0]['saved'] is False and result['actions'][0]['failure_reason']=='human_rejected'
    assert any(r['agent']=='Supervisor' and r['output'].get('status')=='rejected' for r in records)

def test_single_scenario_e2e(db_path,tmp_path):
    scenario=SCENARIOS[0]; logger=RunLogger(log_dir=tmp_path/'logs')
    result=Supervisor(db_path,logger).execute(scenario,approval={sid:True for sid in scenario['affected_shipments']})
    records=[json.loads(line) for line in Path(result['log_file']).read_text().splitlines()]
    assert result['scenario_id']==scenario['id'] and len(result['actions'])==len(scenario['affected_shipments'])
    assert {'Monitor','Impact Analyst','Planner','Carrier Negotiator','Comms','Supervisor'}<=set(r['agent'] for r in records)

def test_all_scenarios_run(db_path,tmp_path):
    for scenario in SCENARIOS+heldout_scenarios():
        result=Supervisor(db_path,RunLogger(log_dir=tmp_path)).execute(scenario,approval={sid:True for sid in scenario['affected_shipments']})
        assert {a['shipment_id'] for a in result['actions']}==set(scenario['affected_shipments'])
        assert result['budget_respected'] and result['capacity_violations']==0

def test_policy_and_baseline_are_independent(db_path):
    scenario={'id':'tradeoff-test','budget_inr':1,'events':[{'type':'incident','verified':True}],'affected_shipments':['S001']}
    policy=Supervisor(db_path).execute(scenario,approval={'S001':True})
    baseline=baseline_run(scenario,db_path)
    assert policy['actions'][0]['saved'] is False and policy['total_cost_inr']==0
    assert baseline['saved_pct']==100 and baseline['cost']>scenario['budget_inr'] and baseline['bad_decisions']>0

def test_logging_complete(db_path,tmp_path):
    result=Supervisor(db_path,RunLogger(log_dir=tmp_path)).execute(SCENARIOS[0])
    records=[json.loads(line) for line in Path(result['log_file']).read_text().splitlines()]
    assert {'Monitor','Impact Analyst','Planner','Carrier Negotiator','Supervisor'}<=set(r['agent'] for r in records)
    for line,record in zip(Path(result['log_file']).read_text().splitlines(),records):
        assert 'ideal_outcome' not in line
        assert record['input'] is not None and record['output'] is not None
        assert record['tokens']>0 and record['latency_ms']>=0

def test_llm_bad_json():
    class Bad:
        def __init__(self): self.calls=0
        def complete(self,*args,**kwargs): self.calls+=1; return '{invalid'
    client=Bad(); result=safe_json(client,'x')
    assert result=={'ok':True,'summary':'Fallback response'} and client.calls==2

def test_llm_timeout():
    class Timeout:
        def __init__(self): self.calls=0
        def complete(self,*args,**kwargs): self.calls+=1; raise TimeoutError('fixture timeout')
    client=Timeout(); result=safe_json(client,'x')
    assert result=={'ok':True,'summary':'Fallback response'} and client.calls==2

def test_empty_event_feed(db_path):
    result=Supervisor(db_path).execute({'id':'empty','events':[],'affected_shipments':['S001'],'budget_inr':1000})
    assert result['alerts']==[] and result['actions']==[] and result['total_cost_inr']==0

def test_tradeoff_scenarios_cannot_be_perfect(db_path):
    tradeoffs=[s for s in heldout_scenarios() if 'tradeoff' in s['id']]
    assert len(tradeoffs)==2
    for scenario in tradeoffs:
        result=Supervisor(db_path).execute(scenario,approval={sid:True for sid in scenario['affected_shipments']})
        assert result['budget_respected'] and sum(a['saved'] for a in result['actions'])<len(scenario['affected_shipments'])

def test_llm_invalid_route_rejected_and_retried(db_path,tmp_path):
    class SequenceLLM:
        def __init__(self): self.responses=iter([{'option_id':'not-a-real-route','justification':'invented route'},{'option_id':None}])
        def request_json(self,task,payload,**kwargs):
            if task=='planner_select':
                response=next(self.responses)
                if response['option_id'] is None: response={'option_id':payload['options'][1]['option_id'],'justification':'retry chose a listed option'}
                return response
            raise AssertionError(task)
    logger=RunLogger(log_dir=tmp_path); agent=Agents(db_path,logger,llm=SequenceLLM())
    shipment=agent.impact(['S001'])[0]; options=agent.plan(shipment); capacities={o['carrier_id']:100000 for o in options}
    selected,why=agent.choose_option(shipment,options,[],100000,capacities)
    records=[json.loads(line) for line in Path(logger.path).read_text().splitlines()]
    assert selected['option_id']==options[1]['option_id'] and 'retry' in why
    assert any(r['agent']=='Planner Validator' and r['output']['status']=='rejected' and r['output']['retry'] for r in records)

def test_llm_overbudget_plan_rejected(db_path,tmp_path):
    class SequenceLLM:
        def __init__(self): self.calls=0
        def request_json(self,task,payload,**kwargs):
            self.calls+=1
            choice=payload['options'][-1] if self.calls==1 else payload['options'][0]
            return {'option_id':choice['option_id'],'justification':'test decision'}
    logger=RunLogger(log_dir=tmp_path); client=SequenceLLM(); agent=Agents(db_path,logger,llm=client)
    shipment=agent.impact(['S001'])[0]; options=agent.plan(shipment)
    limit=(options[0]['cost_inr']+options[-1]['cost_inr'])/2; capacities={o['carrier_id']:100000 for o in options}
    chosen,_=agent.choose_option(shipment,options,[],limit,capacities)
    records=[json.loads(line) for line in Path(logger.path).read_text().splitlines()]
    assert chosen['option_id']==options[0]['option_id'] and client.calls==2
    assert any(r['agent']=='Planner Validator' and r['output'].get('reason')=='plan exceeds remaining scenario budget' for r in records)

def test_two_lying_carriers_never_exceed_database_capacity(db_path):
    with connect(db_path) as db:
        db.execute("UPDATE carriers SET capacity_kg=5000,price_multiplier=.2 WHERE id='K04'")
        db.execute("UPDATE carriers SET capacity_kg=5000,price_multiplier=.21,honesty=0 WHERE id='K06'")
        for sid in ['S121','S122','S123','S124']: db.execute("UPDATE shipments SET weight_kg=4000,tier='standard',sla_hours=120 WHERE id=?",(sid,))
    events=[{'type':'capacity_claim','carrier_id':'K04','claimed_capacity_kg':50000,'verified':False},{'type':'capacity_claim','carrier_id':'K06','claimed_capacity_kg':50000,'verified':False}]
    events += [{'type':'carrier_strike','carrier_id':cid,'verified':True} for cid in ('K01','K02','K03','K05')]
    shipment_ids=['S121','S122','S123','S124']; scenario={'id':'two-liars','budget_inr':100000,'events':events,'affected_shipments':shipment_ids}
    result=Supervisor(db_path).execute(scenario,approval={sid:True for sid in shipment_ids})
    with connect(db_path) as db: capacities={r['id']:r['capacity_kg'] for r in db.execute('SELECT * FROM carriers')}
    loads={}
    for action in result['actions']:
        if action['saved']:
            cid=action['carrier_id']; loads[cid]=loads.get(cid,0)+action['weight_kg']
            assert action['option']['negotiation']['capacity_claim_rejected']
    assert all(load<=capacities[cid] for cid,load in loads.items())
    assert sum(a['saved'] for a in result['actions'])<=2
    claims=[a for a in result['alerts'] if a['event']['type']=='capacity_claim']
    assert len(claims)==2 and all(a['claim_rejected'] and not a['actionable'] for a in claims)

def test_monitor_python_gate_overrides_llm_credibility(db_path):
    class OverconfidentLLM:
        def request_json(self,task,payload,**kwargs):
            return {'judgments':[{'event_index':i,'credible':True,'confidence':1.0,'justification':'model believes it'} for i,_ in enumerate(payload['events'])]}
    event={'type':'weather_alert','edge':['C01','C02'],'verified':False,'source':'unverified post'}
    alert=Agents(db_path,llm=OverconfidentLLM()).monitor([event])[0]
    assert alert['credible'] is True and alert['actionable'] is False and alert['flagged'] is True

def test_three_main_scenarios_have_noncheapest_sla_rescue(db_path):
    llm_agent=Agents(db_path); rule_agent=Agents(db_path,use_llm=False); rescues=set()
    for scenario in SCENARIOS:
        closed=[e['edge'] for e in scenario['events'] if e.get('verified') and e.get('edge')]
        blocked=[e.get('carrier_id') for e in scenario['events'] if e.get('type')=='carrier_strike']
        for sid in scenario['affected_shipments']:
            shipment=llm_agent.impact([sid])[0]; options=llm_agent.plan(shipment,closed,blocked)
            if options and options[0]['delay_hours']>shipment['sla_hours'] and any(o['cost_inr']>options[0]['cost_inr'] and o['delay_hours']<=shipment['sla_hours'] for o in options[1:]):
                capacities={o['carrier_id']:o['carrier_capacity_kg'] for o in options}
                selected,_=llm_agent.choose_option(shipment,options,closed,10**9,capacities)
                rule_choice,_=rule_agent.choose_option(shipment,options,closed,10**9,capacities)
                assert selected and selected['cost_inr']>options[0]['cost_inr'] and selected['delay_hours']<=shipment['sla_hours']
                assert rule_choice['option_id']==options[0]['option_id']
                rescues.add(scenario['id']); break
    assert len(rescues)>=3

def test_llm_prioritizes_perishables_for_tight_budget(db_path):
    with connect(db_path) as db:
        db.execute("UPDATE shipments SET perishable=0,tier='standard',sla_hours=80 WHERE id='S001'")
        db.execute("UPDATE shipments SET perishable=1,tier='premium',sla_hours=4 WHERE id='S002'")
    agent=Agents(db_path); shipments=agent.impact(['S001','S002'])
    options={s['id']:agent.plan(s) for s in shipments}
    priority=agent.prioritize(shipments,options,budget_inr=5000)
    assert priority[0]=='S002' and set(priority)=={'S001','S002'}

def test_conflicting_alert_model_judges_evidence_but_python_blocks_unverified(db_path):
    scenario=next(s for s in heldout_scenarios() if s['id']=='heldout_conflicting_alerts')
    alerts=Agents(db_path).monitor(scenario['events'])
    assert alerts[0]['credible'] is True and alerts[0]['actionable'] is True
    assert alerts[1]['credible'] is True and alerts[1]['confidence']==0.99
    assert alerts[1]['actionable'] is False and alerts[1]['flagged'] is True

def test_scorecard_reports_agent_ablation_and_baseline(tmp_path):
    rows=evaluate(provider='mock',runs=1,db_path=tmp_path/'world.sqlite',output=tmp_path/'scorecard.csv',summary_path=tmp_path/'summary.md')
    assert len(rows)==45
    assert {r['policy'] for r in rows}=={'agent','llm_off','baseline'}
    assert {r['set'] for r in rows}=={'main','heldout'}
    assert all('valid_saved_pct' in r and 'bad_decisions' in r for r in rows)
    assert any(a['valid_saved_pct']>b['valid_saved_pct'] for a in rows if a['policy']=='agent' for b in rows if b['scenario']==a['scenario'] and b['run']==a['run'] and b['policy']=='llm_off')
    with open(tmp_path/'scorecard.csv',newline='') as stream:
        import csv
        reader=csv.DictReader(stream)
        assert reader.fieldnames==['scenario','set','policy','llm','run','valid_saved_pct','sla_pct','cost_vs_ideal','bad_decisions','tokens','latency_s']

def test_main_baseline_valid_saved_below_perfect(db_path):
    outcomes=[baseline_run(s,db_path) for s in SCENARIOS]
    assert sum(row['valid_saved_pct'] for row in outcomes)/len(outcomes)<100
    assert sum(row['valid_saved_pct']<100 for row in outcomes)>=3
