"""One offline quickstart, one real-data full rebuild, and inspectable steps."""
import argparse,hashlib,json,os
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]

def main():
    p=argparse.ArgumentParser(description='CASCADE: real-data SQL warehouse, forecasts and bounded recovery replay')
    sub=p.add_subparsers(dest='command',required=True)
    for name in ['warehouse','eda','model','simulate','benchmark','export','package-sample']:
        sub.add_parser(name)
    verify=sub.add_parser('verify')
    verify.add_argument('--historical-scenarios',action='store_true',help='Check frozen evidence against both preserved model and simulation sources')
    ing=sub.add_parser('ingest',help='Download/hash-verify public partitions; completed partitions resume')
    ing.add_argument('--refresh',action='store_true',help='Re-download sources, preserving corrected prior partition bytes in data/history')
    q=sub.add_parser('quickstart',help='Build/test warehouse from bundled real subset, without network downloads')
    q.add_argument('--db',type=Path,default=ROOT/'data/quickstart.duckdb')
    f=sub.add_parser('full',help='Rebuild the entire source-to-app pipeline')
    f.add_argument('--skip-ingest',action='store_true')
    s=sub.add_parser('serve',help='Serve the frozen real-data replay app locally')
    s.add_argument('--port',type=int,default=8765)
    replay = sub.add_parser('replay', help='Read one recorded cutoff as JSON, with outcomes hidden by default')
    replay.add_argument('--day', default='2023-10-19', help='Recorded UTC date (default 2023-10-19)')
    replay.add_argument('--cutoff', default='16:00', help='Hourly UTC clock HH:00 (default 16:00)')
    replay.add_argument('--airport', default='DEN', type=str.upper, help='Selected airport (default DEN)')
    replay.add_argument('--outcomes', action='store_true', help='Reveal later labels and actual minus forecast in percentage points')
    args=p.parse_args()
    if args.command == 'replay':
        from .replay import load_replay, receipt
        try:
            result = receipt(load_replay(), args.day, args.cutoff, args.airport, outcomes=args.outcomes)
        except (OSError, ValueError, TypeError, KeyError) as error:
            replay.error(str(error))
        print(json.dumps(result, indent=2, allow_nan=False))
        return
    os.chdir(ROOT)
    if args.command=='serve':
        from http.server import ThreadingHTTPServer,SimpleHTTPRequestHandler
        from functools import partial
        server=ThreadingHTTPServer(('127.0.0.1',args.port),partial(SimpleHTTPRequestHandler,directory=str(ROOT/'web/dist')))
        print(f'CASCADE replay: http://127.0.0.1:{server.server_address[1]}',flush=True)
        try:server.serve_forever()
        finally:server.server_close()
        return
    if args.command=='quickstart':
        from .warehouse import run
        manifest=json.loads((ROOT/'data/quickstart/manifest.json').read_text())
        expected={str(ROOT/item['path']) for item in manifest['sources']}
        actual={str(f) for f in (ROOT/'data/quickstart').glob('**/*.parquet')}
        if actual!=expected:raise ValueError('Quickstart partition set differs from its licensed manifest')
        for item in manifest['sources']:
            f=ROOT/item['path']
            if hashlib.sha256(f.read_bytes()).hexdigest()!=item['sha256']:raise ValueError(f'Changed bundled data: {f.name}')
        print(json.dumps(run(quickstart=True,db_path=args.db),indent=2));return
    steps=['ingest','warehouse','eda','model','simulate','benchmark','export','package-sample','verify'] if args.command=='full' else [args.command]
    if getattr(args,'skip_ingest',False):steps.remove('ingest')
    for step in steps:
        print(f'CASCADE / {step}',flush=True)
        if step=='ingest':from .ingest import run
        elif step=='warehouse':from .warehouse import run
        elif step=='eda':from .eda import run
        elif step=='model':from .modeling import run
        elif step=='simulate':from .simulation import run
        elif step=='benchmark':from .benchmark import run
        elif step=='export':from .export import run
        elif step=='package-sample':from .quickstart import package as run
        elif step=='verify':from .verify import run
        result=(run(historical_scenarios=True) if step=='verify' and getattr(args,'historical_scenarios',False) else run(force=True) if step=='ingest' and getattr(args,'refresh',False) else run())
        if isinstance(result,dict) and step not in ['eda','model','simulate','benchmark','package-sample','export']:print(json.dumps(result,indent=2,default=str))
if __name__=='__main__':main()
