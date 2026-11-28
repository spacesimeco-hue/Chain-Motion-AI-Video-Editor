"""Project membership and bounded browser library queries."""
import copy

ACTIVE = {'queued','preparing','submitting','running','recovering','cancelling'}

def project_assets(project, include_takes=True):
    ids=set()
    for scene in project.get('scenes',[]):
        ids.update(scene.get('refs',[]))
        for seg in scene.get('segments',[]):
            ids.update(seg.get('refs',[]))
            ids.update(seg.get('audio_trims',{}))
            ids.update(a for a in (seg.get('main'),seg.get('continuation')) if a)
            if include_takes: ids.update(seg.get('takes',[]))
    return ids

def attach(asset, pid):
    ids=asset.setdefault('project_ids',[])
    if pid and pid not in ids: ids.append(pid)

def migrate(data):
    if data.get('library_membership_version') == 1: return
    for asset in data['assets'].values():
        asset.setdefault('project_ids',[])
        # Old uploads have no reliable owning project. Preserve discoverability.
        asset.setdefault('shared',True)
    for collection in ('projects','saved_projects'):
        for pid,p in data.get(collection,{}).items():
            for aid in project_assets(p):
                if aid in data['assets']: attach(data['assets'][aid],pid)
    for job in data['jobs']:
        for aid in job.get('results',[]):
            if aid in data['assets']: attach(data['assets'][aid],job.get('project_id'))
    data['library_membership_version']=1

def assets_page(data, pid, scope='project', search='', kind='all', folder='', offset=0, limit=60):
    if pid not in data['projects']: raise ValueError('Project not found')
    if scope not in ('project','shared'): raise ValueError('Choose Project or Shared library')
    linked=project_assets(data['projects'][pid]) | project_assets(data.get('saved_projects',{}).get(pid,{}))
    assets=[a for a in data['assets'].values() if (a.get('shared',False) if scope=='shared' else pid in a.get('project_ids',[]) or a['id'] in linked)]
    folders=sorted({a.get('folder','') for a in assets if a.get('folder')})
    needle=search.casefold()
    assets=[a for a in assets if (kind=='all' or a['kind']==kind) and (not folder or a.get('folder')==folder)
            and (not needle or needle in ' '.join([a.get('name',''),a.get('folder',''),*a.get('tags',[])]).casefold())]
    assets.sort(key=lambda a:(a.get('last_used',a.get('created',0)),a['id']),reverse=True)
    return copy.deepcopy(dict(items=assets[offset:offset+limit],total=len(assets),folders=folders,offset=offset))
