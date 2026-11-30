"""Migración aditiva: conserva reportes y estados anteriores."""
import json
import math
from analytics import BOUNDS
from insights import STEP, cell_info, cell_key

GRID_VERSION = 'majes-grid-006-v1'

def migrate(con):
    additions = {
        'reports': {'cell_id':'TEXT', 'grid_version':'TEXT', 'dataset_id':"TEXT NOT NULL DEFAULT 'legacy'",
                    'attention_status':"TEXT NOT NULL DEFAULT 'unknown'", 'assigned_area':"TEXT NOT NULL DEFAULT ''",
                    'attended_at':'TEXT', 'resolved_at':'TEXT', 'due_at':'TEXT', 'recurrence_of':'TEXT',
                    'context_json':"TEXT NOT NULL DEFAULT '{}'"},
        'actions': {'priority':"TEXT NOT NULL DEFAULT 'indeterminada'", 'problem':"TEXT NOT NULL DEFAULT ''",
                    'evidence_json':"TEXT NOT NULL DEFAULT '{}'", 'policy_version':"TEXT NOT NULL DEFAULT 'legacy'",
                    'source_prediction_id':'INTEGER', 'proposal_key':'TEXT', 'actual_started_at':'TEXT',
                    'actual_finished_at':'TEXT', 'weekdays_json':"TEXT NOT NULL DEFAULT '[]'",
                    'start_minute':'INTEGER', 'end_minute':'INTEGER', 'target_outcome':"TEXT NOT NULL DEFAULT ''",
                    'windows_json':"TEXT NOT NULL DEFAULT '[]'"},
        'alerts': {'episode':'INTEGER NOT NULL DEFAULT 1', 'base_key':'TEXT'}
    }
    for table, fields in additions.items():
        present={r[1] for r in con.execute('PRAGMA table_info('+table+')')}
        for field, definition in fields.items():
            if field not in present: con.execute('ALTER TABLE '+table+' ADD COLUMN '+field+' '+definition)
    con.executescript('''
        CREATE TABLE IF NOT EXISTS cells (id TEXT PRIMARY KEY, grid_version TEXT NOT NULL,
            col INTEGER NOT NULL,row INTEGER NOT NULL,lat REAL NOT NULL,lng REAL NOT NULL,bounds_json TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS dataset_manifests (id TEXT PRIMARY KEY,manifest_json TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS decision_events (id INTEGER PRIMARY KEY AUTOINCREMENT,
            kind TEXT NOT NULL,target TEXT NOT NULL,actor TEXT NOT NULL,event TEXT NOT NULL,
            before_json TEXT NOT NULL,after_json TEXT NOT NULL,created_at TEXT NOT NULL);
        CREATE INDEX IF NOT EXISTS reports_cell_time ON reports(cell_id,occurred_at,status);
        CREATE INDEX IF NOT EXISTS decision_events_target ON decision_events(kind,target,id);
        CREATE UNIQUE INDEX IF NOT EXISTS actions_proposal_key ON actions(proposal_key);
    ''')
    for col in range(math.ceil((BOUNDS['east']-BOUNDS['west'])/STEP)):
        for row in range(math.ceil((BOUNDS['north']-BOUNDS['south'])/STEP)):
            info=cell_info((col,row))
            bounds={'west':BOUNDS['west']+col*STEP,'east':min(BOUNDS['east'],BOUNDS['west']+(col+1)*STEP),
                    'south':BOUNDS['south']+row*STEP,'north':min(BOUNDS['north'],BOUNDS['south']+(row+1)*STEP)}
            con.execute('INSERT OR IGNORE INTO cells VALUES (?,?,?,?,?,?,?)',
                        (info['name'],GRID_VERSION,col,row,(bounds['south']+bounds['north'])/2,
                         (bounds['west']+bounds['east'])/2,json.dumps(bounds)))
    for r in con.execute('SELECT id,lat,lng FROM reports WHERE cell_id IS NULL').fetchall():
        con.execute('UPDATE reports SET cell_id=?,grid_version=? WHERE id=?',
                    (cell_info(cell_key(dict(r)))['name'],GRID_VERSION,r['id']))
    con.execute('UPDATE alerts SET base_key=signal_key WHERE base_key IS NULL')

def event(con, kind, target, actor, name, before, after, stamp):
    con.execute('INSERT INTO decision_events(kind,target,actor,event,before_json,after_json,created_at) VALUES (?,?,?,?,?,?,?)',
                (kind,str(target),actor,name,json.dumps(before,ensure_ascii=False),json.dumps(after,ensure_ascii=False),stamp))
