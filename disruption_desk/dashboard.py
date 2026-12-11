"""Streamlit control room for scenario simulation, route topology, approvals, and benchmarks."""
from __future__ import annotations
import json
from pathlib import Path
import streamlit as st
import networkx as nx
import matplotlib.pyplot as plt
from disruption_desk.evaluate import scenarios, evaluate, ROOT
from disruption_desk.seed_data import generate_world,DB_DEFAULT
from disruption_desk.world import load_graph
from disruption_desk.agents.supervisor import Supervisor
from disruption_desk.agents.core import RunLogger

st.set_page_config(page_title='Disruption Desk',layout='wide')
st.title('🚚 Disruption Desk')
st.caption('Multi-agent logistics disruption response · deterministic offline simulation')
generate_world()
all_scenarios=scenarios(); names=[x['name'] for x in all_scenarios]; selected=st.sidebar.selectbox('Scenario',names,index=0); scenario=all_scenarios[names.index(selected)]
if 'result' not in st.session_state: st.session_state.result=None
if st.button('Run incident response',type='primary'):
    st.session_state.result=Supervisor(DB_DEFAULT,RunLogger(log_dir=ROOT/'logs')).execute(scenario)
result=st.session_state.result
col1,col2=st.columns([1.2,1])
with col1:
    st.subheader('Network map')
    graph=load_graph(); pos=nx.spring_layout(nx.Graph(graph),seed=7)
    fig,ax=plt.subplots(figsize=(9,6)); nx.draw_networkx_nodes(graph,pos,node_size=430,node_color='#dbeafe',ax=ax); nx.draw_networkx_labels(graph,pos,labels={n:graph.nodes[n]['name'] for n in graph},font_size=7,ax=ax)
    closed={tuple(sorted(e['edge'])) for e in scenario['events'] if e.get('verified') and e.get('edge')}
    nx.draw_networkx_edges(graph,pos,edgelist=[(u,v) for u,v in nx.Graph(graph).edges if tuple(sorted((u,v))) in closed],edge_color='#dc2626',width=3,ax=ax)
    nx.draw_networkx_edges(graph,pos,edgelist=[(u,v) for u,v in nx.Graph(graph).edges if tuple(sorted((u,v))) not in closed],edge_color='#94a3b8',alpha=.45,ax=ax)
    ax.axis('off'); st.pyplot(fig); plt.close(fig)
with col2:
    st.subheader('Live alert feed')
    for event in scenario['events']:
        st.warning(f"⚠️ {event['type'].replace('_',' ').title()} · {'Verified' if event.get('verified') else 'Unverified'}")
    if result:
        st.subheader('Actions / human review')
        for action in result['actions']:
            st.write(f"{action['shipment_id']} · {'Saved' if action['saved'] else 'Not assigned'} · ₹{action['cost_inr']:,.0f}")
            if action.get('pending_approval'):
                st.info(f"Approval needed · proposed ₹{action['proposed_cost_inr']:,.0f} via {action['proposed_carrier_id']}")
                left,right=st.columns(2)
                with left:
                    if st.button('Approve',key='approve_'+action['shipment_id']):
                        st.session_state.result=Supervisor(DB_DEFAULT,RunLogger(log_dir=ROOT/'logs')).execute(scenario,approval={action['shipment_id']:True}); st.rerun()
                with right:
                    if st.button('Reject',key='reject_'+action['shipment_id']):
                        st.session_state.result=Supervisor(DB_DEFAULT,RunLogger(log_dir=ROOT/'logs')).execute(scenario,approval={action['shipment_id']:False}); st.rerun()
        st.caption(f"Total recovery cost ₹{result['total_cost_inr']:,.0f} · Log: {result['log_file']}")
st.subheader('Agent reasoning log')
if result and Path(result['log_file']).exists():
    rows=[json.loads(x) for x in Path(result['log_file']).read_text().splitlines()]
    st.dataframe([{'agent':r['agent'],'input':str(r['input'])[:180],'reasoning':r['reasoning'],'output':str(r['output'])[:240],'tokens':r['tokens'],'latency_ms':r['latency_ms']} for r in rows],use_container_width=True)
else: st.info('Run a scenario to populate the agent trace.')
st.subheader('Benchmark scorecard')
score_path=ROOT/'results/scorecard.csv'
if st.button('Run all benchmark scenarios'): evaluate()
if score_path.exists(): st.dataframe(__import__('pandas').read_csv(score_path),use_container_width=True)
else: st.info('Run `make eval` or use the button to generate the scorecard.')
