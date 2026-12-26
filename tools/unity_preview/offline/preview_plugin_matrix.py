"""Exercise a specified set of trusted local plugins with their real preview dependencies.
Use a fresh TestUnityLocalInventoryAudit catalog. Each case gets its own preview
process and config folder. Only user-selected files and their dependencies run.
"""
from pathlib import Path
import argparse, hashlib, json
from test_preview_chain import launch

def plan(catalog,root,game,targets):
    bykey={r['key']:r for r in catalog}
    seen=set()
    files=[]
    kinds={}
    def visit(row):
        key=row['key']
        if key in seen or not key.startswith('dll-'):return
        seen.add(key)
        if row.get('block') or row['missing'] or not row['gameEnabled'] or row['kind'] not in ('plugin','managed_unknown'):
            raise ValueError('Unavailable dependency '+row['file'])
        for dep in row['needs'] or []:visit(bykey[dep])
        matches=[p.resolve() for p in root.rglob('*.dll') if p.name==row['file'] and p.resolve().is_relative_to(root)]
        for path in matches:
            digest=hashlib.sha256(path.read_bytes()).hexdigest()
            identity=game.lower()+'\0'+path.relative_to(root).as_posix().lower()+'\0'+digest
            if 'dll-'+hashlib.sha256(identity.encode()).hexdigest()==key:break
        else:raise ValueError('File replaced or missing: '+row['file'])
        files.append(path)
        kinds[path.name]=row['kind']
    for name in targets:
        matches=[r for r in catalog if r['file']==name or r['key']==name]
        if len(matches)!=1:raise ValueError('Ambiguous or missing plugin '+name)
        visit(matches[0])
    return files,kinds

def run(game,player,root,scene,out,catalog,cases):
    out.mkdir(parents=True)
    records=json.loads(catalog.read_text('utf8'))
    summary=[]
    for i,case in enumerate(cases):
        work=out/str(i)
        work.mkdir()
        result={'selection':case}
        try:
            files,kinds=plan(records,(root/'BepInEx').resolve(),game,case.split(','))
            log,rows=launch(player,root,game,scene,work,files,kinds)
            result['files']={p.name:r['status'] for p,r in zip(files,rows,strict=True)}
            result['events']=[l for l in log.splitlines() if l.startswith(('EVENT controller','EVENT received','EVENT coordinate=','BRIDGE controller unavailable','EVENT reduced'))]
            result['ready']='EVENT received=' in log and 'EVENT coordinate=' in log
        except Exception as exc:
            result['error']=str(exc)
        summary.append(result)
        print(result,flush=True)
        (out/'summary.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2),'utf8')
    if not all(r.get('ready') and all(not s.startswith('error:') for s in r['files'].values()) for r in summary):
        raise SystemExit(1)

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('game',choices=['KK','KKS'])
    for field in ['player','root','scene','out','catalog']:p.add_argument(field,type=lambda x:Path(x).resolve())
    p.add_argument('cases',nargs='+',help='Trusted filenames. Use commas for a combined run.')
    run(**vars(p.parse_args()))
