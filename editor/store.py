import copy
import json
import os
import sqlite3
import weakref
from collections import deque
import threading
import time
import uuid
from pathlib import Path
from .workflows import DEFAULT_MODELS
from . import library


def uid():
    return uuid.uuid4().hex


def segment(name='Segment 01'):
    return dict(id=uid(), name=name, prompt='', duration=3.5, overlap=22, connected=False,
                refs=[], main=None, takes=[], trim_in=0, seed=42, randomize_seed=True, steps=20, ref_image_size='match', width=608, height=352, continuation=None)


def continuation_sources(p):
    entries = [(scene, seg) for scene in p['scenes'] for seg in scene['segments']]
    by_id = {seg['id']: seg for _, seg in entries}
    sources = {}
    for i, (_, seg) in enumerate(entries):
        source = seg.get('continuation_segment')
        if source and source not in by_id:
            raise ValueError(f'{seg["name"]}: linked continuation segment is missing.')
        if seg.get('type') == 'video' or seg.get('continuation'):
            continue
        if source:
            sources[seg['id']] = by_id[source]
        elif seg.get('connected') and i:
            sources[seg['id']] = entries[i-1][1]
    return entries, sources


def generation_order(p):
    entries, sources = continuation_sources(p)
    by_id = {seg['id']: (scene, seg) for scene, seg in entries}
    ordered, visiting, visited = [], set(), set()
    def visit(sid):
        if sid in visiting:raise ValueError('Motion continuation links form a cycle. Unlink one segment before saving or queuing.')
        if sid in visited:return
        visiting.add(sid)
        if sid in sources:visit(sources[sid]['id'])
        visiting.remove(sid);visited.add(sid);ordered.append(by_id[sid])
    for _, seg in entries:visit(seg['id'])
    return ordered, sources


def segment_source(seg):
    return dict(asset_id=seg.get('main'), trim_in=seg.get('trim_in',0),
                duration=seg['duration'], width=seg['width'], height=seg['height'])


def segment_context(seg, assets):
    saved=seg.get('encoded_latent')
    if saved and saved.get('source')==segment_source(seg):
        return saved
    a=assets.get(seg.get('main'),{})
    if seg.get('trim_in',0)==0 and abs(seg['duration']-a.get('duration',0))<0.03:
        return a.get('latent')
    return None


def encode_spec(seg, assets):
    source=segment_source(seg)
    a=assets.get(source['asset_id'],{})
    if a.get('kind')!='video':
        raise ValueError('Choose a main video before encoding this segment.')
    if source['trim_in']+source['duration']>a['duration']+0.03:
        raise ValueError('The segment extends beyond its source video. Shorten it before encoding.')
    return source


def apply_generated_take(seg, videos, assets, spec):
    seg['takes'] = list(dict.fromkeys(seg['takes']+videos))
    if videos:
        seg['main'] = videos[-1]
        seg['trim_in'] = 0
        seg.pop('encoded_latent', None)
        # Keep the complete newly generated take and its latent endpoint aligned.
        # A result from an older queued request must not overwrite a newer length edit.
        if abs(seg['duration']-spec['duration']) < 1e-6:
            seg['duration'] = assets[videos[-1]]['duration']


def project(name='Untitled film'):
    return dict(id=uid(), name=name, version=0, width=608, height=352, fps=24,
                scenes=[dict(id=uid(), name='Scene 01', prompt='', refs=[], segments=[segment()])])


def migrate_writer_references(p):
    changed=False
    for sc in p.get('scenes',[]):
        writer=sc.get('writer')
        if not writer or writer.get('reference_mode')=='segment':
            continue
        for seg in sc['segments']:
            seg['refs']=list(dict.fromkeys(sc.get('refs',[])+seg.get('refs',[])))
        sc['refs']=[]
        writer['reference_mode']='segment'
        changed=True
    return changed


def ordered_references(scene,seg):
    ids=list(dict.fromkeys(scene.get('refs',[])+seg.get('refs',[])))
    order=seg.get('ref_order',[])
    if not isinstance(order,list) or any(not isinstance(a,str) for a in order):
        raise ValueError('Invalid reference order.')
    return list(dict.fromkeys([a for a in order if a in ids]+ids))


def check_project(p, assets):
    generation_order(p)
    migrate_writer_references(p)
    if not isinstance(p.get('name'), str) or not p['name'].strip():
        raise ValueError('Give your project a name.')
    if p.get('fps') != 24:
        raise ValueError('H3 motion context uses 24 fps.')
    if any(not isinstance(p.get(k), int) or p[k] < 32 or p[k] > 4096 or p[k] % 32 for k in ['width', 'height']):
        raise ValueError('Resolution must be multiples of 32, from 32 to 4096.')
    ids = set()
    for scene in p.get('scenes', []):
        for obj in [scene, *scene['segments']]:
            if not isinstance(obj.get('id'), str) or obj['id'] in ids:
                raise ValueError('Scene and segment IDs must be unique.')
            ids.add(obj['id'])
        for s in scene['segments']:
            ordered_references(scene,s)
            if not 0.25 <= float(s['duration']) <= (86400 if s.get('type')=='video' else 120) or s['overlap'] not in [22, 39, 56]:
                raise ValueError('Duration must be at least 0.25 seconds (maximum 120 for generated segments or 86400 for imported videos); overlap must be 22, 39 or 56 frames.')
            if s.get('ref_image_size','match') not in ('match','max'):
                raise ValueError('Image reference size must be match or max.')
            if not 1 <= int(s['steps']) <= 100 or not 0 <= int(s['seed']) <= 2**53-1:
                raise ValueError('Steps must be 1–100 and seed a nonnegative safe integer.')
            if not 0 <= float(s.get('trim_in', 0)) <= 86400:
                raise ValueError('Trim start must be nonnegative.')
            trims=s.get('audio_trims',{})
            if not isinstance(trims,dict):raise ValueError('Audio trims must be a mapping.')
            for aid,trim in trims.items():
                # Removed references may retain their trim for later reuse.
                if aid not in scene['refs']+s['refs']:continue
                a=assets.get(aid,{})
                if a.get('kind')!='audio' or not isinstance(trim,dict):raise ValueError('Audio trim requires an audio reference.')
                try:valid=0<=float(trim['start'])<float(trim['end'])<=float(a['duration'])
                except (KeyError,TypeError,ValueError):valid=False
                if not valid:raise ValueError('Choose audio trim in/out points within the recording.')
            for kind, limit in [('image',9),('video',3),('audio',3)]:
                refs = set(scene['refs'] + s['refs'])
                if any(a not in assets for a in refs):
                    raise ValueError('A referenced asset is missing.')
                if sum(assets[a]['kind']==kind for a in refs) > limit:
                    raise ValueError(f'{s["name"]} exceeds {limit} {kind} references, including shared scene assets.')
            if s.get('main') and (s['main'] not in assets or assets[s['main']]['kind'] != 'video'):
                raise ValueError('Main take must be an existing video asset.')
            s['width'], s['height'] = p['width'], p['height']


class Store:
    def __init__(self, root):
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        for f in ['assets','exports','graphs','latents']:
            (self.root/f).mkdir(exist_ok=True)
        self.lock = threading.RLock()
        self.file = self.root/'library.json'
        self.db = sqlite3.connect(self.root/'library.sqlite3', check_same_thread=False)
        self._close_db = weakref.finalize(self, self.db.close)
        self.db.execute('PRAGMA journal_mode=WAL')
        self.db.execute('CREATE TABLE IF NOT EXISTS records (collection TEXT, key TEXT, value TEXT, PRIMARY KEY(collection,key))')
        self._records = {(c,k):v for c,k,v in self.db.execute('SELECT collection,key,value FROM records')}
        self.changes = deque(maxlen=128)
        self.revision = uuid.uuid4().hex
        self.assets_revision = uuid.uuid4().hex
        if self._records:
            self.data = dict(projects={}, assets={}, jobs=[])
            for (collection,key),value in self._records.items():
                if collection == 'root': self.data[key] = json.loads(value)
                elif collection == 'jobs': self.data['jobs'].append(json.loads(value))
                else: self.data.setdefault(collection,{})[key] = json.loads(value)
            self.data['jobs'].sort(key=lambda j:j.get('created',0))
        elif self.file.exists():
            self.data = json.loads(self.file.read_text())
        else:
            p = project()
            self.data = dict(projects={p['id']:p}, assets={}, jobs=[], settings=dict(comfy_url='http://192.168.88.253:8188', models=DEFAULT_MODELS.copy()))
            self.save()
        self.data['settings']['models']={**DEFAULT_MODELS,**self.data['settings'].get('models',{})}
        for p in self.data['projects'].values():
            if migrate_writer_references(p):
                p['version']+=1
        self.data.setdefault('saved_projects', copy.deepcopy(self.data['projects']))
        library.migrate(self.data)
        # Never re-submit a prompt after a crash. Resume history monitoring if possible.
        for j in self.data['jobs']:
            if j['status'] in ('preparing','running','cancelling','submitting'):
                if j.get('prompt_id'):
                    j['status'] = 'recovering'
                else:
                    j['status'] = 'failed'
                    j['error'] = 'Editor stopped during preparation/submission. Check ComfyUI history before retrying.'
        self.save()

    def save(self, records=None):
        """Commit changed records atomically; keep legacy JSON as a migration backup."""
        with self.lock:
            if records is None:
                values = {(c,k):v for c in ('projects','saved_projects','assets') for k,v in self.data.get(c,{}).items()}
                values.update({('jobs',j['id']):j for j in self.data['jobs']})
                values.update({('root',k):v for k,v in self.data.items() if k not in ('projects','saved_projects','assets','jobs')})
                deleted = self._records.keys() - values.keys()
            else:
                values = records
                deleted = set()
            changed = {key:json.dumps(value,separators=(',',':')) for key,value in values.items()}
            changed = {key:value for key,value in changed.items() if self._records.get(key)!=value}
            if not changed and not deleted: return
            with self.db:
                self.db.executemany('DELETE FROM records WHERE collection=? AND key=?',deleted)
                self.db.executemany('INSERT OR REPLACE INTO records VALUES (?,?,?)',[(c,k,v) for (c,k),v in changed.items()])
            for key in deleted: self._records.pop(key,None)
            self._records.update(changed)
            previous = self.revision
            self.revision = uuid.uuid4().hex
            self.changes.append((previous, set(changed)|set(deleted)))
            if any(c=='assets' for c,k in set(changed)|set(deleted)):
                self.assets_revision = uuid.uuid4().hex

    @staticmethod
    def job_summary(job):
        return {**{k:v for k,v in job.items() if k not in ('spec','models','context','latent','guide_source')},
                'spec':{'seed':job.get('spec',{}).get('seed')}}

    def browser_state(self, since='', project_id=None):
        with self.lock:
            if since == self.revision: return {'unchanged':True}
            changes = list(self.changes)
            start = next((i for i,(revision,_) in enumerate(changes) if revision==since),None)
            if start is None:
                result = {k:v for k,v in self.data.items() if k!='jobs'}
                result['jobs'] = [self.job_summary(j) for j in self.data['jobs']]
            else:
                keys = set().union(*(keys for _,keys in changes[start:]))
                result = {'delta':True,'updates':{},'deleted':[]}
                jobs = {j['id']:j for j in self.data['jobs']} if any(c=='jobs' for c,k in keys) else {}
                for collection,key in keys:
                    source = self.data if collection=='root' else jobs if collection=='jobs' else self.data.get(collection,{})
                    if key not in source:
                        result['deleted'].append([collection,key])
                    else:
                        value = self.job_summary(source[key]) if collection=='jobs' else source[key]
                        result['updates'].setdefault(collection,{})[key] = value
            if project_id is not None:
                needed=library.project_assets(self.data['projects'].get(project_id,{}),include_takes=False)
                if result.get('delta'):
                    updates=result['updates']
                    updates['assets']={aid:a for aid,a in updates.get('assets',{}).items() if aid in needed}
                    for jid,j in list(updates.get('jobs',{}).items()):
                        if j['status'] not in library.ACTIVE:
                            del updates['jobs'][jid]
                            result['deleted'].append(['jobs',jid])
                    # A new main take/reference may already exist without an asset update.
                    if project_id in updates.get('projects',{}):
                        updates['assets'].update({aid:self.data['assets'][aid] for aid in needed if aid in self.data['assets']})
                else:
                    result['assets']={aid:a for aid,a in self.data['assets'].items() if aid in needed}
                    result['jobs']=[self.job_summary(j) for j in self.data['jobs'] if j['status'] in library.ACTIVE]
            return copy.deepcopy({**result,'revision':self.revision,'assets_revision':self.assets_revision})

    def snapshot(self):
        with self.lock:
            return copy.deepcopy(self.data)

    def asset_path(self, a):
        path = (self.root / a['file']).resolve()
        if not path.is_relative_to(self.root/'assets'):
            raise ValueError('Invalid asset path.')
        return path

    def update_job(self, jid, **fields):
        with self.lock:
            j = next(j for j in self.data['jobs'] if j['id']==jid)
            j.update(fields, updated=time.time())
            records={('jobs',jid):j}
            for aid in fields.get('results',[]):
                if aid in self.data['assets']:
                    library.attach(self.data['assets'][aid],j.get('project_id'))
                    if not j.get('project_id'): self.data['assets'][aid]['shared']=True
                    records['assets',aid]=self.data['assets'][aid]
            self.save(records)
            return copy.deepcopy(j)
