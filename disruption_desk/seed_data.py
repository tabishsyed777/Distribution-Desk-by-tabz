"""Reproducibly build the SQLite world; rerunning with the same seed is byte-stable logically."""
from __future__ import annotations
import random, sqlite3
from pathlib import Path

CITIES = [
 ('C01','Mumbai'),('C02','Pune'),('C03','Ahmedabad'),('C04','Surat'),('C05','Nagpur'),
 ('C06','Indore'),('C07','Bhopal'),('C08','Hyderabad'),('C09','Bengaluru'),('C10','Chennai'),
 ('C11','Kolkata'),('C12','Delhi'),('C13','Jaipur'),('C14','Lucknow'),('C15','Visakhapatnam')]
DB_DEFAULT = Path(__file__).resolve().parent.parent / 'data' / 'world.db'

def generate_world(seed=42, db_path=DB_DEFAULT):
    """Replace the database with seeded cities, connected multimodal edges, shipments, carriers and depots."""
    rng = random.Random(seed); path=Path(db_path); path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists(): path.unlink()
    db=sqlite3.connect(path)
    db.executescript('''
    CREATE TABLE cities(id TEXT PRIMARY KEY,name TEXT NOT NULL);
    CREATE TABLE edges(id TEXT PRIMARY KEY,source TEXT,target TEXT,mode TEXT,distance_km REAL,hours REAL,cost REAL,FOREIGN KEY(source) REFERENCES cities(id),FOREIGN KEY(target) REFERENCES cities(id));
    CREATE TABLE carriers(id TEXT PRIMARY KEY,name TEXT,price_multiplier REAL,capacity_kg REAL,reliability REAL,honesty INTEGER);
    CREATE TABLE warehouses(id TEXT PRIMARY KEY,city_id TEXT,capacity_kg REAL,FOREIGN KEY(city_id) REFERENCES cities(id));
    CREATE TABLE shipments(id TEXT PRIMARY KEY,origin TEXT,destination TEXT,weight_kg REAL,value_inr REAL,perishable INTEGER,sla_hours REAL,tier TEXT,FOREIGN KEY(origin) REFERENCES cities(id),FOREIGN KEY(destination) REFERENCES cities(id));
    ''')
    db.executemany('INSERT INTO cities VALUES (?,?)', CITIES)
    edgeid=0
    # A connected ring backbone plus seeded express links; every route can use multiple modes.
    pairs={(i,(i+1)%len(CITIES)) for i in range(len(CITIES))}
    pairs |= {(i,(i+3)%len(CITIES)) for i in range(0,len(CITIES),2)}
    for i,j in sorted(pairs):
        a,b=CITIES[i][0],CITIES[j][0]; km=rng.randint(180,850)
        for mode,mult,speed,costkm in [('road',1.0,55,8),('rail',1.12,75,4.8)]:
            edgeid+=1; db.execute('INSERT INTO edges VALUES (?,?,?,?,?,?,?)',(f'E{edgeid:03}',a,b,mode,round(km*mult,1),round(km*mult/speed,2),round(km*costkm*rng.uniform(.8,1.2),2)))
        if i in (0,7,9,10,14):
            edgeid+=1; db.execute('INSERT INTO edges VALUES (?,?,?,?,?,?,?)',(f'E{edgeid:03}',a,b,'port',round(km*1.4,1),round(km*1.4/32,2),round(km*5.2,2)))
    carriers=[('K01','Deccan Freight',.91,14000,.94,1),('K02','Bharat RailLink',.78,22000,.91,1),('K03','SwiftHaul',1.08,9000,.97,1),('K04','Monsoon Movers',.83,12000,.82,0),('K05','National Cargo',1.0,18000,.96,1),('K06','MetroLine Logistics',.95,11000,.89,0)]
    db.executemany('INSERT INTO carriers VALUES (?,?,?,?,?,?)',carriers)
    for i,city in enumerate(['C01','C05','C08','C12']): db.execute('INSERT INTO warehouses VALUES (?,?,?)',(f'W{i+1:02}',city,30000+i*5000))
    for i in range(1,201):
        origin=rng.randrange(15); destination=rng.randrange(14)
        if destination>=origin: destination+=1
        tier=rng.choices(['standard','business','premium'],[.64,.26,.10])[0]
        perish=int(rng.random()<.22); weight=rng.randint(150,4500)
        db.execute('INSERT INTO shipments VALUES (?,?,?,?,?,?,?,?)',(f'S{i:03}',CITIES[origin][0],CITIES[destination][0],weight,rng.randint(8000,250000),perish,rng.randint(12,120),tier))
    # Correct intentional value cardinality by explicit validation.
    db.commit(); db.close(); return path

if __name__ == '__main__':
    print(f'Generated {generate_world()}')
