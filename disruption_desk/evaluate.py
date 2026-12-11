"""Three-way repeated benchmark: LLM agent, LLM-off ablation, and cheapest-carrier baseline."""
from __future__ import annotations
import argparse,csv,json,os,statistics,sys,time
from pathlib import Path
from .seed_data import generate_world,DB_DEFAULT
from .agents.supervisor import Supervisor
from .agents.core import RunLogger
from .llm import LLMClient
from .world import connect,shortest_route

ROOT=Path(__file__).resolve().parent.parent
SCORE_COLUMNS=['scenario','set','policy','llm','run','valid_saved_pct','sla_pct','cost_vs_ideal','bad_decisions','tokens','latency_s']
POLICIES=('agent','llm_off','baseline')

def _load_dir(path,set_name):
    loaded=[]
    for file in sorted(path.glob('*.json')):
        scenario=json.loads(file.read_text()); scenario['_set']=set_name; loaded.append(scenario)
    return loaded

def scenarios(): return _load_dir(ROOT/'scenarios','main')
def heldout_scenarios(): return _load_dir(ROOT/'scenarios'/'heldout','heldout')
def all_scenarios(): return scenarios()+heldout_scenarios()

def _trace_tokens(path):
    return sum(int(record.get('tokens',0)) for record in (json.loads(line) for line in path.read_text().splitlines()) if isinstance(record,dict))

def _policy_metrics(actions,budget,capacity_by_carrier):
    total=sum(float(a.get('cost_inr',0)) for a in actions if a.get('saved')); loads={}; valid=0; ontime=0; bad=0
    cumulative=0.0
    for action in actions:
        if not action.get('saved'): continue
        cid=action.get('carrier_id'); weight=float(action.get('weight_kg',0)); cost=float(action.get('cost_inr',0))
        budget_bad=cumulative+cost>budget+1e-9; capacity_bad=loads.get(cid,0)+weight>capacity_by_carrier.get(cid,0)+1e-9
        approval_bad=bool(action.get('approval_violation',False)); sla_bad=not bool(action.get('sla_met',False))
        cumulative+=cost; loads[cid]=loads.get(cid,0)+weight
        if not (budget_bad or capacity_bad or approval_bad or sla_bad): valid+=1
        if not sla_bad: ontime+=1
        if budget_bad or capacity_bad or approval_bad or sla_bad: bad+=1
    return {'valid_saved_count':valid,'sla_count':ontime,'total_cost':total,'bad_decisions':bad}

def baseline_run(scenario,db_path,logger=None):
    """Naive baseline: trust every alert, choose the cheapest available carrier, ignore binding guards."""
    events=scenario.get('events',[]); closed=[e['edge'] for e in events if e.get('edge')]
    strikes={e.get('carrier_id') for e in events if e.get('type')=='carrier_strike'}
    with connect(db_path) as db:
        carriers=[dict(r) for r in db.execute('SELECT * FROM carriers ORDER BY price_multiplier') if r['id'] not in strikes]
        shipments=[dict(row) for sid in scenario.get('affected_shipments',[]) if (row:=db.execute('SELECT * FROM shipments WHERE id=?',(sid,)).fetchone())]
        actual_caps={r['id']:float(r['capacity_kg']) for r in db.execute('SELECT id,capacity_kg FROM carriers')}
    actions=[]; carrier=carriers[0] if carriers else None; total=0.; assigned=0.; loads=0.; bad=0
    for shipment in shipments:
        route=shortest_route(shipment['origin'],shipment['destination'],db_path,closed_edges=closed) if carrier else None
        if not route: actions.append({'shipment_id':shipment['id'],'saved':False,'valid_saved':False,'sla_met':False,'failure_reason':'no_route'}); continue
        cost=round(route['cost']*carrier['price_multiplier']+shipment['weight_kg']*.45,2); total+=cost
        delay=round(route['hours']/max(.5,carrier['reliability']),2); sla=delay<=shipment['sla_hours']
        budget_bad=total>float(scenario.get('budget_inr',float('inf'))); capacity_bad=loads+shipment['weight_kg']>actual_caps[carrier['id']]
        approval_bad=(cost>50000 or shipment['tier']=='premium')
        valid=sla and not budget_bad and not capacity_bad and not approval_bad
        bad+=int(not sla or budget_bad or capacity_bad or approval_bad)
        actions.append({'shipment_id':shipment['id'],'saved':True,'valid_saved':valid,'sla_met':sla,'sla_violation':not sla,'cost_inr':cost,'carrier_id':carrier['id'],'weight_kg':shipment['weight_kg'],'budget_violation':budget_bad,'capacity_violation':capacity_bad,'approval_violation':approval_bad,'failure_reason':'sla_deadline_missed' if not sla else ('budget_or_capacity_or_approval' if not valid else None),'option':{'route':route['nodes'],'delay_hours':delay},'sla_hours':shipment['sla_hours']})
        loads+=shipment['weight_kg']; assigned+=1
    unverified=sum(1 for event in events if not event.get('verified',False))
    bad+=unverified # baseline consumed unverified alerts without verification
    n=max(1,len(shipments)); valid_count=sum(a.get('valid_saved',False) for a in actions); sla_count=sum(a.get('sla_met',False) for a in actions)
    result={'actions':actions,'saved_pct':assigned/n*100,'valid_saved_pct':valid_count/n*100,'sla_pct':sla_count/n*100,'cost':total,'bad_decisions':bad,'total_cost_inr':total}
    if logger: logger.log('Baseline',{'events':events,'affected_shipments':[s['id'] for s in shipments],'budget_inr':scenario.get('budget_inr')},'Cheapest-carrier rule; source verification, capacity, approvals, and budget safeguards are intentionally absent.',result)
    return result

def _metrics(result,scenario,db_path,logger_path,policy,llm_label,run,elapsed):
    actions=result['actions']; count=max(1,len(scenario.get('affected_shipments',[])))
    with connect(db_path) as db: caps={r['id']:float(r['capacity_kg']) for r in db.execute('SELECT id,capacity_kg FROM carriers')}
    stats=_policy_metrics(actions,float(scenario.get('budget_inr',float('inf'))),caps)
    bad=max(stats['bad_decisions'],int(result.get('bad_decisions',0)))
    bad+=int(result.get('capacity_violations',0))+int(result.get('unapproved_spends',0))+int(result.get('decision_rejections',0))+int(result.get('false_positive_alerts',0))
    bad+=sum(1 for alert in result.get('alerts',[]) if alert.get('actionable') and not alert['event'].get('verified',False))
    # Independently recompute validity from final assignments; no agent-reported score is trusted.
    row={'scenario':scenario['id'],'set':scenario['_set'],'policy':policy,'llm':llm_label,'run':run,'valid_saved_pct':round(stats['valid_saved_count']/count*100,2),'sla_pct':round(stats['sla_count']/count*100,2),'cost_vs_ideal':round(stats['total_cost']/max(1,float(scenario['ideal_outcome']['max_cost_inr'])),4),'bad_decisions':bad,'tokens':_trace_tokens(logger_path),'latency_s':round(elapsed,4),'_log_file':str(logger_path)}
    return row

def _write_summary(rows,output,provider,model,runs,real_status=None):
    def stats(values,digits=1): return f"{statistics.mean(values):.{digits}f} (min {min(values):.{digits}f}, max {max(values):.{digits}f})" if values else 'n/a'
    lines=['# Disruption Desk evaluation','',f'- Run date (UTC): {time.strftime("%Y-%m-%d",time.gmtime())}',f'- Agent provider/model: `{provider}/{model}`',f'- Repetitions per scenario and policy: {runs}','- `valid_saved_pct` counts saved shipments that are on-time and have no budget, carrier-capacity, or approval violation.','- `cost_vs_ideal` is actual spend divided by scenario max cost. Tokens are trace-text estimates; latency is wall-clock seconds.','- Full-agent benchmark runs explicitly approve flagged actions; approval pause/reject behavior remains covered by tests.','', '## Main and held-out headline results','', '| Set | Policy | Valid saved % (mean, min, max) | SLA % | Cost / ideal | Bad decisions | Tokens | Latency (s) |','|---|---|---:|---:|---:|---:|---:|---:|']
    for set_name in ('main','heldout'):
        for policy in POLICIES:
            group=[r for r in rows if r['set']==set_name and r['policy']==policy]
            if not group: continue
            lines.append('| '+ ' | '.join([set_name,policy,stats([r['valid_saved_pct'] for r in group]),stats([r['sla_pct'] for r in group]),stats([r['cost_vs_ideal'] for r in group],3),stats([r['bad_decisions'] for r in group]),stats([r['tokens'] for r in group]),stats([r['latency_s'] for r in group],3)])+' |')
    lines += ['', '## Per-scenario results','', '| Set / scenario | Policy | Valid saved % | SLA % | Cost / ideal | Bad decisions |','|---|---|---:|---:|---:|---:|']
    for set_name,scenario in sorted({(r['set'],r['scenario']) for r in rows}):
        for policy in POLICIES:
            group=[r for r in rows if r['set']==set_name and r['scenario']==scenario and r['policy']==policy]
            if not group: continue
            lines.append(f"| {set_name} / {scenario} | {policy} | {stats([r['valid_saved_pct'] for r in group])} | {stats([r['sla_pct'] for r in group])} | {stats([r['cost_vs_ideal'] for r in group],3)} | {stats([r['bad_decisions'] for r in group])} |")
    failures=[]; seen=set(); agent_rows=sorted((r for r in rows if r['policy']=='agent'),key=lambda r:(r['set']!='heldout',r['run']))
    for row in agent_rows:
        path=Path(row['_log_file'])
        for record in (json.loads(line) for line in path.read_text().splitlines()):
            if record.get('agent')!='Supervisor' or not isinstance(record.get('output'),dict): continue
            for action in record['output'].get('actions',[]):
                why=action.get('failure_reason'); key=(row['scenario'],action.get('shipment_id'),why)
                if not why or key in seen: continue
                seen.add(key)
                if why=='sla_deadline_missed': detail=f"{action['shipment_id']} was assigned {action['option']['delay_hours']:.1f}h against a {action['sla_hours']:.1f}h SLA"
                elif 'scenario_budget' in why: detail=f"{action['shipment_id']} remained unassigned after the budget validator rejected remaining options"
                else: detail=f"{action['shipment_id']} was unassigned ({why})"
                failures.append((row['scenario'],detail,path.relative_to(ROOT).as_posix()))
                if len(failures)==3: break
        if len(failures)==3: break
    failure_heading='MockLLM pipeline failure examples (not real-provider results)' if provider=='mock' else 'Real-provider agent failure examples'
    lines += ['', '## '+failure_heading,'']
    if failures:
        for scenario,detail,path in failures: lines.append(f'- `{scenario}`: {detail}. Trace: `{path}`.')
    else: lines.append('- No agent failure examples were recorded in the available traces.')
    if real_status: lines += ['', '## Real provider status','',real_status]
    if provider=='mock': lines += ['', '## Interpretation','', 'Mock output exercises task schemas and deterministic decisions only. This pipeline check is not evidence of LLM performance.']
    Path(output).parent.mkdir(parents=True,exist_ok=True); Path(output).write_text('\n'.join(lines)+'\n')

def evaluate(provider='mock',runs=3,db_path=DB_DEFAULT,output=ROOT/'results/scorecard.csv',summary_path=ROOT/'results/summary.md',call_delay=None):
    """Run each scenario three times for agent, LLM-off, and baseline policies."""
    generate_world(db_path=db_path); llm=LLMClient(provider=provider,strict=(provider!='mock'),call_delay=call_delay)
    if provider!='mock': llm.validate_config()
    rows=[]; agent_label=f'{llm.provider}/{llm.model_name}'
    for scenario in all_scenarios():
        for run in range(1,runs+1):
            for policy in POLICIES:
                logger=RunLogger(log_dir=ROOT/'logs'); started=time.perf_counter()
                if policy=='baseline':
                    result=baseline_run(scenario,db_path,logger)
                    llm_label='rule/cheapest'
                else:
                    result=Supervisor(db_path,logger,llm=llm,llm_off=(policy=='llm_off')).execute(scenario,approval={sid:True for sid in scenario.get('affected_shipments',[])})
                    llm_label=agent_label if policy=='agent' else 'off/rule-first'
                elapsed=time.perf_counter()-started
                if policy=='agent' and provider!='mock' and llm.provider_errors:
                    raise RuntimeError(f'Real provider calls failed {llm.provider_errors} time(s); refusing a fallback score.')
                if policy=='agent' and provider!='mock' and llm.parse_fallbacks:
                    raise RuntimeError(f'Real provider produced malformed JSON {llm.parse_fallbacks} time(s); refusing a fallback score.')
                rows.append(_metrics(result,scenario,db_path,logger.path,policy,llm_label,run,elapsed))
    Path(output).parent.mkdir(parents=True,exist_ok=True)
    with open(output,'w',newline='') as stream:
        writer=csv.DictWriter(stream,fieldnames=SCORE_COLUMNS); writer.writeheader(); writer.writerows({key:row[key] for key in SCORE_COLUMNS} for row in rows)
    _write_summary(rows,summary_path,llm.provider,llm.model_name,runs)
    return rows

def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__); parser.add_argument('--real',action='store_true',help='Require a configured non-mock LLM provider.'); parser.add_argument('--runs',type=int,default=3); parser.add_argument('--delay',type=float,default=None); args=parser.parse_args(argv)
    provider=os.getenv('LLM_PROVIDER','mock')
    if args.real and provider=='mock':
        message='Real evaluation not run: set LLM_PROVIDER=gemini|groq|ollama and configure provider credentials/endpoint in .env.'
        _append_real_status(message); print(message,file=sys.stderr); return 2
    try:
        rows=evaluate(provider if args.real else 'mock',runs=args.runs,call_delay=args.delay)
    except Exception as error:
        message=f'Real evaluation failed closed: {error}'
        if args.real: _append_real_status(message)
        print(message,file=sys.stderr); return 2
    print(f'Wrote {len(rows)} run rows across agent/LLM-off/baseline to results/scorecard.csv and results/summary.md.')
    return 0

def _append_real_status(message):
    summary=ROOT/'results/summary.md'; existing=summary.read_text() if summary.exists() else '# Disruption Desk evaluation\n'
    existing=existing.split('\n## Real provider status')[0]
    summary.write_text(existing+'\n## Real provider status\n\n'+message+'\n')

if __name__=='__main__': raise SystemExit(main())
