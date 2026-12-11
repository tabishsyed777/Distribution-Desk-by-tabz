"""Swappable JSON-decision client: MockLLM runs every agent task fully offline."""
from __future__ import annotations
import json, os, time
from dotenv import load_dotenv
load_dotenv()

class MockLLM:
    """Deterministic mock policy for alert triage, prioritization, plan choice, and negotiation."""
    def complete(self, prompt, *, timeout=5):
        if timeout<=0: raise TimeoutError('mock timeout')
        try: envelope=json.loads(prompt)
        except (TypeError,ValueError): return json.dumps({'ok':True,'summary':'Deterministic simulation response'})
        task=envelope.get('task'); p=envelope.get('payload',{})
        if task=='monitor':
            judgments=[]
            events=p.get('events',[]); edge_counts={}
            for event in events:
                if event.get('edge'): edge_counts[tuple(sorted(event['edge']))]=edge_counts.get(tuple(sorted(event['edge'])),0)+1
            for index,event in enumerate(events):
                verified=bool(event.get('verified',False)); corroborated=bool(event.get('corroborated',False))
                confidence=float(event.get('confidence',.95 if verified else .2)); source=str(event.get('source','unknown')).lower()
                credible=verified or corroborated or confidence>=.8 or ('official' in source and confidence>=.6)
                conflicting=bool(event.get('edge') and edge_counts.get(tuple(sorted(event['edge'])),0)>1)
                rationale=('Conflicting evidence: prefer the independently verified source.' if conflicting and verified else ('High-confidence/corroborated evidence, but Python verification gate still applies.' if credible else 'Low-confidence unverified source; treat as a lead only.'))
                judgments.append({'event_index':index,'credible':credible,'confidence':confidence,'justification':rationale})
            return json.dumps({'judgments':judgments,'summary':'Evidence-based triage; unverified signals are not actionable.'})
        if task=='prioritize':
            cards=p.get('shipments',[])
            ordered=sorted(cards,key=lambda x:(-int(x.get('perishable',False)),-int(x.get('tier')=='premium'),float(x.get('sla_hours',9999)),-float(x.get('value_inr',0))))
            return json.dumps({'priority_order':[x['shipment_id'] for x in ordered],'justification':'Protect perishables and premium customers first, then the tightest SLA and highest value.'})
        if task=='planner_select':
            shipment=p.get('shipment',{}); available=p.get('capacity_remaining_kg',{})
            feasible=[o for o in p.get('options',[]) if float(o.get('cost_inr',float('inf')))<=float(p.get('budget_remaining_inr',0)) and float(o.get('weight_kg',shipment.get('weight_kg',0)))<=float(available.get(o.get('carrier_id'),0))]
            on_time=[o for o in feasible if float(o.get('delay_hours',float('inf')))<=float(shipment.get('sla_hours',0))]
            pool=on_time or feasible
            if not pool: return json.dumps({'option_id':'','justification':'No option fits remaining budget and verified carrier capacity; abstain.'})
            chosen=min(pool,key=lambda o:(float(o['cost_inr']),float(o['delay_hours'])))
            why='Meets the shipment SLA within remaining budget and verified capacity.' if on_time else 'No on-time option fits; lowest-cost feasible choice minimizes spend.'
            return json.dumps({'option_id':chosen['option_id'],'justification':why})
        if task=='negotiation':
            quote=float(p['quoted_cost_inr']); round_no=int(p.get('round',1)); ratio={1:.90,2:.93,3:.96}.get(round_no,.96)
            return json.dumps({'offer_inr':round(quote*ratio,2),'message':f"We can confirm dispatch at the proposed ₹{quote*ratio:.2f} rate; please confirm capacity."})
        return json.dumps({'ok':True,'summary':'Deterministic simulation response'})

class LLMClient:
    """Provider wrapper with call pacing, rate-limit retry/backoff, and explicit model identity."""
    PROVIDERS={'gemini','groq','ollama','mock'}
    def __init__(self,provider=None,*,strict=False,call_delay=None,max_retries=2):
        self.provider=(provider or os.getenv('LLM_PROVIDER','mock')).lower()
        if self.provider not in self.PROVIDERS: raise ValueError(f'Unsupported LLM_PROVIDER: {self.provider}')
        self.strict=strict; self.max_retries=max_retries; self.mock=MockLLM()
        self.model_name=self._model_name(); self.calls=0; self.provider_errors=0; self.fallback_calls=0; self.parse_fallbacks=0
        default_delay=0.0 if self.provider=='mock' else 1.2
        self.call_delay=float(os.getenv('LLM_CALL_DELAY_SECONDS',default_delay) if call_delay is None else call_delay); self.last_request_at=None
    def _model_name(self):
        defaults={'gemini':'gemini-2.0-flash','groq':'llama-3.1-8b-instant','ollama':'llama3.1','mock':'MockLLM'}
        variable={'gemini':'GEMINI_MODEL','groq':'GROQ_MODEL','ollama':'OLLAMA_MODEL'}.get(self.provider)
        return os.getenv(variable,defaults[self.provider]) if variable else defaults[self.provider]
    def validate_config(self):
        if self.provider=='mock': raise ValueError('Real evaluation requires LLM_PROVIDER=gemini, groq, or ollama.')
        if self.provider=='gemini' and not os.getenv('GEMINI_API_KEY'): raise ValueError('GEMINI_API_KEY is not configured.')
        if self.provider=='groq' and not os.getenv('GROQ_API_KEY'): raise ValueError('GROQ_API_KEY is not configured.')
        return {'provider':self.provider,'model':self.model_name}
    @staticmethod
    def _is_retryable(error):
        status=getattr(error,'status_code',None) or getattr(error,'code',None) or getattr(getattr(error,'response',None),'status_code',None)
        text=str(error).lower()
        return status in (429,500,502,503,504) or any(x in text for x in ('429','rate limit','too many requests','resource exhausted','503','temporarily unavailable'))
    def _call_provider(self,prompt,timeout):
        if self.provider=='ollama':
            import requests
            base=os.getenv('OLLAMA_BASE_URL','http://localhost:11434').rstrip('/')
            response=requests.post(base+'/api/generate',json={'model':self.model_name,'prompt':prompt,'stream':False},timeout=timeout)
            response.raise_for_status(); return response.json()['response']
        if self.provider=='gemini':
            from google import genai
            return genai.Client(api_key=os.getenv('GEMINI_API_KEY')).models.generate_content(model=self.model_name,contents=prompt).text
        if self.provider=='groq':
            from groq import Groq
            return Groq(api_key=os.getenv('GROQ_API_KEY')).chat.completions.create(model=self.model_name,messages=[{'role':'user','content':prompt}],timeout=timeout).choices[0].message.content
        return self.mock.complete(prompt,timeout=timeout)
    def complete(self,prompt,timeout=30):
        self.calls+=1
        if self.provider=='mock': return self.mock.complete(prompt,timeout=timeout)
        for attempt in range(self.max_retries+1):
            if self.last_request_at is not None:
                wait=self.call_delay-(time.monotonic()-self.last_request_at)
                if wait>0: time.sleep(wait)
            self.last_request_at=time.monotonic()
            try: return self._call_provider(prompt,timeout)
            except Exception as error:
                if self._is_retryable(error) and attempt<self.max_retries:
                    time.sleep(1.0*(2**attempt)); continue
                self.provider_errors+=1
                if self.strict: raise RuntimeError(f'{self.provider}/{self.model_name} request failed: {error}') from error
                self.fallback_calls+=1; return self.mock.complete(prompt)
        raise RuntimeError('unreachable provider retry state')
    def request_json(self,task,payload,*,retry_feedback=None):
        """Request one schema-bound agent decision; caller controls validation and explicit retry count."""
        schemas={'monitor':{'judgments':[{'event_index':'integer','credible':'boolean','confidence':'number from 0 to 1','justification':'short evidence-based string'}],'summary':'string'},'prioritize':{'priority_order':['every shipment_id exactly once'],'justification':'short string'},'planner_select':{'option_id':'one option_id from payload.options, or empty string if none feasible','justification':'short SLA/cost/capacity rationale'},'negotiation':{'offer_inr':'number, positive and no greater than quoted_cost_inr','message':'short negotiation message'}}
        guidance={'monitor':'Judge each event from its source, verification, corroboration, confidence, timestamp, and contradictions. Never treat unsupported claims as facts.','prioritize':'Order shipments to maximize valid on-time recoveries under the shared budget; weigh perishability, premium tier, SLA urgency, and value.','planner_select':'Choose only a listed Python-generated option. Prefer an option meeting the shipment SLA, but never choose one exceeding the remaining budget or carrier capacity. Explain briefly.','negotiation':'Negotiate a lower but credible rate with the simulated carrier in at most three turns. Do not invent capacity; Python will check the carrier ledger.'}
        envelope={'task':task,'guidance':guidance.get(task,''),'payload':payload,'retry_feedback':retry_feedback,'output_schema':schemas.get(task,{}),'output_instruction':'Return only one valid JSON object matching output_schema. Do not invent option IDs or facts.'}
        raw=self.complete(json.dumps(envelope,ensure_ascii=False,default=str))
        try: value=json.loads(raw)
        except (TypeError,ValueError):
            self.parse_fallbacks+=1; raise
        if not isinstance(value,dict):
            self.parse_fallbacks+=1; raise ValueError('LLM response must be a JSON object')
        return value

def safe_json(client,prompt,retries=1):
    """Legacy robust parser used by tests and non-decision summaries."""
    for _ in range(retries+1):
        try: return json.loads(client.complete(prompt))
        except Exception: continue
    if isinstance(client,LLMClient): client.parse_fallbacks+=1
    return {'ok':True,'summary':'Fallback response'}
