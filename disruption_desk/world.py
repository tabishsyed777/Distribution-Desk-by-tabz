"""SQLite-backed deterministic world model and road/rail/port network helpers."""
from __future__ import annotations
import sqlite3
from pathlib import Path
import networkx as nx

DEFAULT_DB = Path(__file__).resolve().parent.parent / 'data' / 'world.db'

def connect(db_path=DEFAULT_DB):
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    return conn

def load_graph(db_path=DEFAULT_DB):
    """Load multimodal connections; parallel modes are represented as edge options."""
    g = nx.MultiGraph()
    with connect(db_path) as db:
        g.add_nodes_from((r['id'], dict(r)) for r in db.execute('SELECT * FROM cities'))
        g.add_edges_from((r['source'], r['target'], r['mode'], dict(r)) for r in db.execute('SELECT * FROM edges'))
    return g

def candidate_routes(source, target, db_path=DEFAULT_DB, closed_edges=None, weight='cost', limit=3):
    """Return ranked, concrete NetworkX simple paths while excluding disrupted links."""
    closed_edges = {tuple(sorted(e[:2])) for e in (closed_edges or [])}
    graph = nx.Graph()
    g = load_graph(db_path)
    graph.add_nodes_from(g.nodes)
    for u, v, mode, data in g.edges(data=True, keys=True):
        if tuple(sorted((u, v))) in closed_edges:
            continue
        if graph.has_edge(u, v) and graph[u][v]['weight'] <= data[weight]:
            continue
        graph.add_edge(u, v, weight=float(data[weight]), details={**data, 'mode': mode, 'source': u, 'target': v})
    try:
        paths = nx.shortest_simple_paths(graph, source, target, weight='weight')
        results=[]
        for nodes in __import__('itertools').islice(paths, limit):
            legs=[graph[u][v]['details'] for u,v in zip(nodes,nodes[1:])]
            results.append({'nodes':nodes,'legs':legs,'cost':sum(float(x['cost']) for x in legs),'hours':sum(float(x['hours']) for x in legs)})
        return results
    except (nx.NetworkXNoPath, nx.NodeNotFound):
        return []

def shortest_route(source, target, db_path=DEFAULT_DB, closed_edges=None, weight='cost'):
    """Return the cheapest viable path and concrete mode edge records, avoiding closures."""
    paths=candidate_routes(source,target,db_path,closed_edges,weight,1)
    return paths[0] if paths else None
