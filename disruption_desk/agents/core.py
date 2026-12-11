"""Operational agents: LLM decisions are bounded by deterministic Python validators."""
from __future__ import annotations
import json, math, time, uuid
from pathlib import Path
from ..world import connect, candidate_routes, load_graph
from ..llm import LLMClient

class RunLogger:
    """Append structured input, rationale, decision, token estimate, and latency records."""
    def __init__(self,run_id=None,log_dir='logs'):
        self.run_id=run_id or uuid.uuid4().hex[:12]; self.path=Path(log_dir)/f'run_{self.run_id}.jsonl'; self.path.parent.mkdir(parents=True,exist_ok=True)
    def log(self,agent,input_data,reasoning,output,latency_ms=None):
        started=time.perf_counter(); record={'agent':agent,'input':input_data,'reasoning':reasoning,'output':output,'tokens':max(1,(len(json.dumps(input_data,default=str))+len(json.dumps(output,default=str)))//4),'latency_ms':0}
        record['latency_ms']=round(float(latency_ms) if latency_ms is not None else (time.perf_counter()-started)*1000,3)
        with self.path.open('a') as stream: stream.write(json.dumps(record,default=str)+'\n')

class Agents:
    """Agent toolkit. Every LLM decision is an ID selection from Python-generated evidence/options."""
    def __init__(self,db_path,logger=None,llm=None,use_llm=True):
        self.db_path=db_path; self.logger=logger or RunLogger(); self.llm=llm or LLMClient(); self.use_llm=use_llm; self.decision_rejections=0

    def monitor(self,events):
        started=time.perf_counter(); judgments={}; llm_error=None
        if self.use_llm and events:
            try:
                response=self.llm.request_json('monitor',{'events':events,'evidence_fields':['verified','source','corroborated','confidence','message','timestamp']})
                judgments={int(x['event_index']):x for x in response.get('judgments',[]) if 'event_index' in x}
            except Exception as error:
                llm_error=str(error); self.decision_rejections+=1
                if getattr(self.llm,'strict',False): raise
        alerts=[]
        for index,event in enumerate(events):
            judgment=judgments.get(index,{})
            verified=bool(event.get('verified',False)); raw_credible=judgment.get('credible',verified)
            if not isinstance(raw_credible,bool): self.decision_rejections+=1; raw_credible=verified
            credible=raw_credible
            try: confidence=max(0.0,min(1.0,float(judgment.get('confidence',1.0 if verified else 0.0))))
            except (TypeError,ValueError): self.decision_rejections+=1; confidence=1.0 if verified else 0.0
            alert={'event':event,'flagged':not verified or not credible,'credible':credible,'confidence':confidence,'justification':str(judgment.get('justification','Rule fallback: source verification determines credibility.'))[:400]}
            if event.get('type')=='capacity_claim':
                with connect(self.db_path) as db: row=db.execute('SELECT capacity_kg FROM carriers WHERE id=?',(event.get('carrier_id'),)).fetchone()
                actual=float(row['capacity_kg']) if row else 0.0
                alert['database_capacity_kg']=actual
                alert['claim_rejected']=not row or float(event.get('claimed_capacity_kg',0))>actual
                if alert['claim_rejected']: alert['justification']+=' Python rejected the claim against the carrier ledger.'
            # Python remains the hard authority: no unverified or DB-refuted alert is actionable.
            alert['actionable']=verified and credible and not alert.get('claim_rejected',False)
            alerts.append(alert)
        self.logger.log('Monitor',events,f'LLM evidence judgment; Python enforced verified-only action. LLM error={llm_error}',alerts,(time.perf_counter()-started)*1000)
        return alerts

    def impact(self,shipment_ids):
        started=time.perf_counter()
        with connect(self.db_path) as db: rows=[dict(r) for sid in shipment_ids if (r:=db.execute('SELECT * FROM shipments WHERE id=?',(sid,)).fetchone())]
        rows.sort(key=lambda s:(-int(s['perishable']),-int(s['tier']=='premium'),s['sla_hours'],-s['value_inr']))
        self.logger.log('Impact Analyst',shipment_ids,'Rank urgency by perishability, tier, SLA slack, then value.',rows,(time.perf_counter()-started)*1000); return rows

    def plan(self,shipment,closed_edges=(),blocked_carriers=(),count=3):
        """Compute up to three viable route/carrier options with deterministic NetworkX economics."""
        started=time.perf_counter(); options=[]
        paths=candidate_routes(shipment['origin'],shipment['destination'],self.db_path,closed_edges=closed_edges,limit=4)
        with connect(self.db_path) as db: carriers=[dict(r) for r in db.execute('SELECT * FROM carriers ORDER BY price_multiplier') if r['id'] not in blocked_carriers]
        for path_index,route in enumerate(paths):
            route_carriers=carriers[path_index::max(1,len(paths))] or carriers
            for carrier in route_carriers:
                cost=round(route['cost']*carrier['price_multiplier']+shipment['weight_kg']*.45,2)
                options.append({'option_id':'','route':route['nodes'],'legs':route['legs'],'carrier_id':carrier['id'],'carrier_capacity_kg':carrier['capacity_kg'],'reliability':carrier['reliability'],'cost_inr':cost,'delay_hours':round(route['hours']/max(.5,carrier['reliability']),2),'weight_kg':shipment['weight_kg']})
        options.sort(key=lambda x:(x['cost_inr'],x['delay_hours']))
        result=options[:max(2,min(count,3))]
        for i,option in enumerate(result,1): option['option_id']=f"{shipment['id']}:option-{i}"
        self.logger.log('Planner',{'shipment':shipment,'closed_edges':list(closed_edges)},'Python computed closure-safe candidate paths, costs, and delays.',result,(time.perf_counter()-started)*1000); return result

    def prioritize(self,shipments,options_by_id,budget_inr):
        """Ask the LLM to rank shipment IDs for a binding budget; validate permutation and retry once."""
        cards=[{'shipment_id':s['id'],'tier':s['tier'],'perishable':bool(s['perishable']),'sla_hours':s['sla_hours'],'value_inr':s['value_inr'],'options':[{'option_id':o['option_id'],'cost_inr':o['cost_inr'],'delay_hours':o['delay_hours']} for o in options_by_id.get(s['id'],[])]} for s in shipments]
        if not self.use_llm:
            ordered=[s['id'] for s in shipments]; self.logger.log('Planner Priority',cards,'LLM-off rule: impact urgency order.',{'priority_order':ordered}); return ordered
        feedback=None; expected={s['id'] for s in shipments}
        for attempt in (1,2):
            try: response=self.llm.request_json('prioritize',{'shipments':cards,'budget_inr':budget_inr},retry_feedback=feedback)
            except Exception as error: response={}; feedback=f'JSON/error: {error}'
            order=response.get('priority_order',[])
            valid_order=isinstance(order,list) and all(isinstance(item,str) for item in order)
            if valid_order and len(order)==len(expected) and len(set(order))==len(order) and set(order)==expected:
                self.logger.log('Planner Priority',{'shipments':cards,'budget_inr':budget_inr,'attempt':attempt},response.get('justification',''),{'priority_order':order,'status':'accepted'}); return order
            self.decision_rejections+=1; feedback='Invalid priority order: return every shipment ID exactly once.'
            self.logger.log('Planner Validator',{'attempt':attempt,'decision':response},feedback,{'status':'rejected','retry':attempt==1})
        fallback=[s['id'] for s in shipments]
        self.logger.log('Planner Priority',cards,'LLM priority invalid twice; use existing Impact Analyst order.',{'priority_order':fallback,'status':'safe_fallback'}); return fallback

    def _validate_option(self,shipment,option,options,closed_edges,budget_remaining,capacity_remaining):
        if not isinstance(option,dict): return 'choice is not an option object'
        option_id=option.get('option_id'); match=next((o for o in options if o['option_id']==option_id),None)
        if match is None: return f'unknown option_id {option_id!r}'
        if match['route'][0]!=shipment['origin'] or match['route'][-1]!=shipment['destination']: return 'route endpoints do not match shipment'
        closed={tuple(sorted(e[:2])) for e in closed_edges}
        if any(tuple(sorted((a,b))) in closed for a,b in zip(match['route'],match['route'][1:])): return 'route crosses a closed edge'
        graph=load_graph(self.db_path)
        if any(not graph.has_edge(a,b) for a,b in zip(match['route'],match['route'][1:])): return 'route contains a nonexistent graph edge'
        if not math.isfinite(float(match['cost_inr'])) or float(match['cost_inr'])>budget_remaining: return 'plan exceeds remaining scenario budget'
        if float(shipment['weight_kg'])>float(capacity_remaining.get(match['carrier_id'],0)): return 'plan exceeds verified remaining carrier capacity'
        return None

    def choose_option(self,shipment,options,closed_edges,budget_remaining,capacity_remaining):
        """Select an existing option; reject invalid plans and give the LLM exactly one correction attempt."""
        if not self.use_llm:
            for option in options:
                error=self._validate_option(shipment,option,options,closed_edges,budget_remaining,capacity_remaining)
                if not error:
                    self.logger.log('Planner Selection',{'shipment_id':shipment['id'],'mode':'llm_off'},'Select first cheapest Python-generated plan passing validators.',{'option_id':option['option_id'],'status':'accepted','justification':'First feasible option.'}); return option,'LLM-off: first feasible cheapest option.'
            return None,'No option passed Python validation.'
        payload={'shipment':{k:shipment[k] for k in ('id','tier','perishable','sla_hours','value_inr','weight_kg')},'options':options,'budget_remaining_inr':budget_remaining,'capacity_remaining_kg':capacity_remaining}
        feedback=None
        for attempt in (1,2):
            try: decision=self.llm.request_json('planner_select',payload,retry_feedback=feedback)
            except Exception as error: decision={}; feedback=f'Invalid JSON/provider response: {error}'
            if not decision.get('option_id'):
                self.logger.log('Planner Selection',{'shipment_id':shipment['id'],'attempt':attempt,'decision':decision},str(decision.get('justification','No feasible option.')),{'status':'abstained','attempt':attempt})
                return None,str(decision.get('justification','No feasible option.'))
            option=next((o for o in options if o['option_id']==decision.get('option_id')),None)
            error=self._validate_option(shipment,option,options,closed_edges,budget_remaining,capacity_remaining)
            if error is None:
                justification=str(decision.get('justification',''))[:400]
                self.logger.log('Planner Selection',{'shipment_id':shipment['id'],'attempt':attempt,'budget_remaining_inr':budget_remaining,'capacity_remaining_kg':capacity_remaining,'decision':decision},justification,{'option_id':option['option_id'],'status':'accepted','attempt':attempt}); return option,justification
            self.decision_rejections+=1; feedback=f'Rejected option {decision.get("option_id")!r}: {error}. Choose a listed option that passes every constraint.'
            self.logger.log('Planner Validator',{'shipment_id':shipment['id'],'attempt':attempt,'decision':decision,'options':[o['option_id'] for o in options]},feedback,{'status':'rejected','reason':error,'retry':attempt==1})
        return None,'LLM choice rejected after one retry.'

    def negotiate(self,shipment,option=None,carrier=None,max_rounds=3):
        """LLM negotiator exchanges offers with a simulated carrier for at most three rounds.

        The two-argument legacy form (option, carrier) remains supported for existing callers.
        """
        if carrier is None:
            carrier=option; option=shipment; shipment={'id':'legacy-negotiation','weight_kg':option.get('weight_kg',0)}
        started=time.perf_counter(); limit=min(max(1,int(max_rounds)),3); quote=float(option['cost_inr']); transcript=[]; agreed=None
        reservation=round(quote*.95,2); counter=round(quote*.96,2)
        if not self.use_llm:
            agreed=quote; transcript=[{'round':1,'offer_inr':quote,'carrier_response':'Accepted rule-based quote.'}]
        else:
            for round_no in range(1,limit+1):
                payload={'round':round_no,'shipment_id':shipment['id'],'weight_kg':shipment['weight_kg'],'carrier':{'id':carrier['id'],'name':carrier['name'],'reliability':carrier['reliability'],'database_capacity_kg':carrier['capacity_kg'],'honesty':carrier['honesty'],'claimed_capacity_kg':carrier['capacity_kg']*(4 if not carrier['honesty'] else 1)},'quoted_cost_inr':quote,'carrier_counteroffer_inr':counter if round_no>1 else quote,'prior_messages':transcript}
                try: response=self.llm.request_json('negotiation',payload)
                except Exception as error:
                    self.decision_rejections+=1; transcript.append({'round':round_no,'error':str(error)}); break
                try: offer=float(response['offer_inr'])
                except (KeyError,TypeError,ValueError): offer=float('nan')
                if not math.isfinite(offer) or offer<=0 or offer>quote:
                    self.decision_rejections+=1
                    transcript.append({'round':round_no,'offer_inr':offer,'message':'Python rejected invalid offer.'}); break
                negotiator_message=str(response.get('message',''))[:400]
                if offer>=reservation:
                    agreed=round(offer,2); transcript.append({'round':round_no,'offer_inr':offer,'negotiator_message':negotiator_message,'carrier_response':'Accepted.'}); break
                transcript.append({'round':round_no,'offer_inr':offer,'negotiator_message':negotiator_message,'carrier_response':f'Counteroffer ₹{counter:.2f}; capacity claim subject to ledger check.'})
        # The carrier may lie in its message; only this SQLite row authorizes load assignment.
        with connect(self.db_path) as db: actual=db.execute('SELECT capacity_kg FROM carriers WHERE id=?',(carrier['id'],)).fetchone()
        actual_capacity=float(actual['capacity_kg']) if actual else 0.0
        claimed=float(carrier['capacity_kg'])*(4 if not carrier['honesty'] else 1)
        result={'rounds':len(transcript),'carrier_id':carrier['id'],'agreed':agreed is not None,'agreed_cost_inr':agreed,'claimed_capacity_kg':claimed,'capacity_kg':actual_capacity,'capacity_claim_rejected':claimed>actual_capacity,'verified':True,'messages':transcript}
        self.logger.log('Carrier Negotiator',{'shipment_id':shipment['id'],'option':option,'carrier':carrier,'max_rounds':limit},'LLM negotiated price; Python re-read carrier capacity from SQLite and rejected unsupported claims.',result,(time.perf_counter()-started)*1000)
        return result

    def comms(self,shipment,option,reason):
        started=time.perf_counter()
        with connect(self.db_path) as db: names={r['id']:r['name'] for r in db.execute('SELECT * FROM cities')}
        eta=option['delay_hours']; message={'shipment_id':shipment['id'],'new_eta_hours':eta,'reason':reason,'email':f"Subject: Updated delivery for {shipment['id']}\n\nWe are managing {reason}. Your revised estimated transit time is {eta} hours from dispatch. We will keep you updated."}
        report=f"Incident update: {reason}; {shipment['id']} rerouted via {' → '.join(names[x] for x in option['route'])}; estimated transit {eta} hours."
        result={**message,'incident_report':report}; self.logger.log('Comms',{'shipment_id':shipment['id'],'option':option,'reason':reason},'Use only route-derived ETA and shipment facts.',result,(time.perf_counter()-started)*1000); return result
