"""LangGraph orchestration and independent Python safety validation for agent proposals."""
from __future__ import annotations
from typing import TypedDict
import time
from ..world import connect
from .core import Agents, RunLogger
from ..llm import LLMClient

class DeskState(TypedDict,total=False):
    events:list; shipment_ids:list; alerts:list; shipments:list

class Supervisor:
    """Coordinate agents while enforcing budget, real capacity, SLA reporting, and approvals."""
    def __init__(self,db_path,logger=None,llm=None,llm_off=False):
        self.db_path=db_path; self.logger=logger or RunLogger(); self.llm=llm or LLMClient(); self.llm_off=llm_off
        self.agents=Agents(db_path,self.logger,llm=self.llm,use_llm=not llm_off); self.graph=self._build_graph()
    def _build_graph(self):
        """LangGraph provides the Monitor → Impact handoff; recovery stages stay explicit and auditable."""
        try:
            from langgraph.graph import StateGraph, END
            workflow=StateGraph(DeskState)
            workflow.add_node('monitor',lambda s:{'alerts':self.agents.monitor(s.get('events',[]))})
            workflow.add_node('impact',lambda s:{'shipments':self.agents.impact(s.get('shipment_ids',[]))})
            workflow.set_entry_point('monitor'); workflow.add_edge('monitor','impact'); workflow.add_edge('impact',END)
            return workflow.compile()
        except ImportError: return None
    def execute(self,scenario,approval=None):
        """Run scenario; approval maps shipment IDs to True/False, and absent decisions pause flagged actions."""
        started=time.perf_counter(); events=scenario.get('events',[]); ids=scenario.get('affected_shipments',[])
        if not events: alerts=[]; shipments=[]
        elif self.graph:
            state=self.graph.invoke({'events':events,'shipment_ids':ids}); alerts=state['alerts']; shipments=state['shipments']
        else: alerts=self.agents.monitor(events); shipments=self.agents.impact(ids)
        actionable=[a for a in alerts if a['actionable']]
        closed=[a['event']['edge'] for a in actionable if a['event'].get('type') in ('port_closure','cyclone','rail_blockage','heatwave') and a['event'].get('edge')]
        blocked=[a['event'].get('carrier_id') for a in actionable if a['event'].get('type')=='carrier_strike']
        reason=', '.join(sorted({a['event']['type'].replace('_',' ') for a in actionable})) or 'operational disruption'
        budget=float(scenario.get('budget_inr',float('inf'))); total=0.; assigned={}; actions=[]; capacity_violations=0; unapproved=0
        options_by_id={s['id']:self.agents.plan(s,closed,blocked) for s in shipments}
        priority=self.agents.prioritize(shipments,options_by_id,budget) if shipments else []
        by_id={s['id']:s for s in shipments}
        with connect(self.db_path) as db: carriers={r['id']:dict(r) for r in db.execute('SELECT * FROM carriers')}
        for shipment_id in priority:
            shipment=by_id[shipment_id]; candidates=list(options_by_id.get(shipment_id,[])); chosen=None; pending_offer=None; failure_reasons=set(); justification=''
            while candidates:
                remaining={cid:max(0.0,float(carrier['capacity_kg'])-assigned.get(cid,0.0)) for cid,carrier in carriers.items()}
                option,why=self.agents.choose_option(shipment,candidates,closed,budget-total,remaining)
                if option is None:
                    if candidates and all(float(item['cost_inr'])>budget-total for item in candidates): failure_reasons.add('scenario_budget')
                    else: failure_reasons.add('planner_rejected')
                    break
                justification=why; carrier=carriers.get(option['carrier_id'])
                if not carrier:
                    failure_reasons.add('unknown_carrier'); candidates.remove(option); continue
                negotiation=self.agents.negotiate(shipment,option,carrier,max_rounds=3)
                if not negotiation['agreed']:
                    failure_reasons.add('negotiation_failed'); candidates.remove(option); continue
                cost=float(negotiation['agreed_cost_inr']); projected=assigned.get(carrier['id'],0)+float(shipment['weight_kg'])
                # Re-check after negotiation, against the live database record and cumulative run state.
                with connect(self.db_path) as db: actual=db.execute('SELECT capacity_kg FROM carriers WHERE id=?',(carrier['id'],)).fetchone()
                actual_capacity=float(actual['capacity_kg']) if actual else 0.0
                if projected>actual_capacity:
                    capacity_violations+=1; failure_reasons.add('carrier_capacity'); candidates.remove(option); continue
                if total+cost>budget:
                    failure_reasons.add('scenario_budget'); candidates.remove(option); continue
                requires_approval=cost>50000 or shipment['tier']=='premium'
                decision=(approval or {}).get(shipment_id)
                if requires_approval and decision is None:
                    pending_offer={'cost_inr':cost,'carrier_id':carrier['id'],'option':option,'justification':justification}
                    self.logger.log('Supervisor',{'shipment':shipment_id,'cost':cost,'requires_approval':True},'Pause for human approval before committing the plan.',{'status':'pending_approval'})
                    failure_reasons.add('approval_required'); break
                if requires_approval and decision is False:
                    self.logger.log('Supervisor',{'shipment':shipment_id,'cost':cost,'requires_approval':True},'Human rejected this plan; remove it and replan from remaining options.',{'status':'rejected'})
                    failure_reasons.add('human_rejected'); candidates.remove(option); continue
                chosen={**option,'cost_inr':round(cost,2),'carrier_id':carrier['id'],'approved':bool(requires_approval and decision is True),'approval_required':requires_approval,'approval_violation':requires_approval and decision is not True,'capacity_violation':False,'budget_violation':False,'decision_justification':justification,'negotiation':negotiation}
                assigned[carrier['id']]=projected; total+=cost; break
            if chosen:
                sla_met=chosen['delay_hours']<=shipment['sla_hours']; comms=self.agents.comms(shipment,chosen,reason)
                valid=sla_met and not chosen['budget_violation'] and not chosen['capacity_violation'] and not chosen['approval_violation']
                actions.append({'shipment_id':shipment_id,'saved':True,'valid_saved':valid,'sla_met':sla_met,'sla_violation':not sla_met,'cost_inr':chosen['cost_inr'],'carrier_id':chosen['carrier_id'],'weight_kg':shipment['weight_kg'],'premium':shipment['tier']=='premium','approved':chosen['approved'],'approval_violation':chosen['approval_violation'],'budget_violation':False,'capacity_violation':False,'option':chosen,'comms':comms,'failure_reason':None if sla_met else 'sla_deadline_missed','sla_hours':shipment['sla_hours']})
            else:
                actions.append({'shipment_id':shipment_id,'saved':False,'valid_saved':False,'sla_met':False,'sla_violation':False,'cost_inr':0,'pending_approval':bool(pending_offer),'proposed_cost_inr':pending_offer['cost_inr'] if pending_offer else 0,'proposed_carrier_id':pending_offer['carrier_id'] if pending_offer else None,'premium':shipment['tier']=='premium','budget_violation':'scenario_budget' in failure_reasons,'capacity_violation':'carrier_capacity' in failure_reasons,'approval_violation':'approval_required' in failure_reasons,'failure_reason':','.join(sorted(failure_reasons)) or 'no_acceptable_option','sla_hours':shipment['sla_hours']})
        result={'scenario_id':scenario.get('id'),'alerts':alerts,'priority_order':priority,'actions':actions,'total_cost_inr':round(total,2),'capacity_violations':capacity_violations,'unapproved_spends':unapproved,'decision_rejections':self.agents.decision_rejections,'false_positive_alerts':sum(1 for alert in alerts if not alert['event'].get('verified',False) and alert.get('credible',False)),'budget_respected':total<=budget,'log_file':str(self.logger.path)}
        safe_input={key:scenario[key] for key in ('id','events','affected_shipments','budget_inr') if key in scenario}
        self.logger.log('Supervisor',safe_input,'Validate LLM choices against graph, live capacity, budget, and approvals before commit.',result,(time.perf_counter()-started)*1000); return result
