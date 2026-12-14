"""Audit frozen evidence, quickstart bytes and (when present) the full warehouse."""
from datetime import datetime
import hashlib,json,os,stat
from pathlib import Path
import duckdb
from .ingest import ROOT,sha

# This identity was admitted from the locally inspected pinned Git tree. The
# snapshot is data only; never import or execute it.
_HISTORICAL = {
    'simulation': (
        20922, '42320d7d7dec40f2928d65dfd8b36a88522f3ea9640672cb05117014c2f9060a',
        '57dfb6192b9e4e85d295d21eba8a74e1d4b78686',
    ),
    'modeling': (
        18579, '5ed45c8a7d3d3b3a5357a726a8e84fb78e868de93d03991a4f9d06a0b11acd69',
        'd70dada301fb5b73cd46dcde39e34ac89b6d78c1',
    ),
}


def _historical_fingerprint(module):
    size, sha256, git_blob = _HISTORICAL[module]
    # Open once without following a final symlink; check type, size and identity
    # on the bytes captured from that descriptor, not a separately reopened path.
    flags = os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0)
    if not hasattr(os, 'O_NOFOLLOW'):
        raise RuntimeError('historical snapshot verification requires O_NOFOLLOW')
    directory_flags = flags | os.O_DIRECTORY
    root_fd = os.open(ROOT, directory_flags)
    evidence_fd = history_fd = None
    try:
        evidence_fd = os.open('evidence', directory_flags, dir_fd=root_fd)
        history_fd = os.open('historical', directory_flags, dir_fd=evidence_fd)
        fd = os.open(module + '.py.txt', flags, dir_fd=history_fd)
    finally:
        if history_fd is not None: os.close(history_fd)
        if evidence_fd is not None: os.close(evidence_fd)
        os.close(root_fd)
    try:
        meta = os.fstat(fd)
        if not stat.S_ISREG(meta.st_mode) or meta.st_size != size:
            raise ValueError('historical snapshot must be the bounded regular file')
        with os.fdopen(fd, 'rb', closefd=False) as source:
            data = source.read(size + 1)
        if len(data) != size:
            raise ValueError('historical snapshot size changed')
        digest = hashlib.sha256(data).hexdigest()
        blob = hashlib.sha1(f'blob {len(data)}\0'.encode() + data).hexdigest()
        if digest != sha256 or blob != git_blob:
            raise ValueError('historical snapshot identity mismatch')
        return digest
    finally:
        os.close(fd)

def run(*, historical_scenarios=False):
    checks=[]
    def check(name,value,detail=None):
        checks.append({'check':name,'passed':bool(value),'detail':detail})
        if not value:raise AssertionError(f'{name}: {detail}')
    sample=json.loads((ROOT/'data/quickstart/manifest.json').read_text())
    check('quickstart_has_real_nonempty_partitions',len(sample['sources'])==16 and sample['total_bytes']>0)
    for s in sample['sources']:
        check('quickstart_hash:'+s['path'],sha(ROOT/s['path'])==s['sha256'])
    cohort=json.loads((ROOT/'data/benchmarks/carrier_cohorts_manifest.json').read_text())
    check('carrier_cohort_snapshot_hash',sha(ROOT/'data/benchmarks/carrier_cohorts_2023_01.parquet')==cohort['parquet_sha256'])
    model=json.loads((ROOT/'reports/model_evaluation.json').read_text());sim=json.loads((ROOT/'reports/scenarios.json').read_text());replay=json.loads((ROOT/'web/dist/data/replay.json').read_text());eda=json.loads((ROOT/'reports/eda.json').read_text());bench=json.loads((ROOT/'reports/query_benchmark.json').read_text())
    check('five_models_three_chronological_folds',len(model['folds'])==3 and all(len(f['models'])==5 for f in model['folds']))
    for fold in model['folds']:
        check('mature_training_labels:'+fold['fold'],datetime.fromisoformat(fold['max_training_label_available_at'])<datetime.fromisoformat(fold['fit_before']))
        for name,m in fold['models'].items():
            check('calibration_complete:'+fold['fold']+':'+name,sum(b['n'] for b in m['calibration_bins'])==m['n'])
    check('source_snapshot_links',replay['meta']['source_snapshot']==sha(ROOT/'data/source_manifest.json'))
    compatibility = {}
    for name, module, record in [('scenario', 'simulation', sim), ('model', 'modeling', model)]:
        current = sha(ROOT / 'cascade' / (module + '.py'))
        compatibility[module] = current == record['implementation_sha256']
        fingerprint = _historical_fingerprint(module) if historical_scenarios else current
        check(name + '_code_fingerprint', fingerprint == record['implementation_sha256'])
    if not historical_scenarios:
        lock = datetime(2023, 10, 1)
        check('selection_lock', model.get('selection_lock_utc') == '2023-10-01T00:00:00Z')
        validations = [fold for fold in model['folds'] if fold['split'] == 'validation']
        check('two_mature_validation_folds', len(validations) == 2 and all(
            datetime.fromisoformat(f['max_evaluation_label_available_at']) < lock
            and f['evaluation_rows'] > 0 and f['withheld_pending'] >= 0 for f in validations
        ))
    check('consistent_model_identity',model['run_id']==sim['model_run_id']==replay['meta']['model_run'])
    check('heldout_replay_days',sim['baseline_replay']['heldout_days']==92)
    check('physical_and_resource_invariants',all(sim['invariants'][x]==0 for x in ['budget_exceeded','negative_simulated_departure_delay','resource_increases_delay','aircraft_readiness_violations']) and sim['invariants']['aircraft_readiness_checks']>0)
    for d in sim['days']:
        for name,p in d['policies'].items():
            check('bounded_allocation:'+d['date']+':'+name,sum(p['allocation'].values())<=sim['budget'] and all(isinstance(v,int) and 0<=v<=2 for v in p['allocation'].values()) and p['simulated_reduction_minutes']>=0)
        check('sensitivity_grid:'+d['date'],len(d['sensitivity'])==9)
    check('ordinary_and_stress_replays',len(replay['days'])>=4 and {'ordinary','stress'}<={d['kind'] for d in replay['days']})
    check('evidence_backed_findings',len(eda['findings'])>=3 and all(all(f.get(k) for k in ['question','denominator','finding','limitation','decision','sql_url']) for f in eda['findings']))
    check('benchmark_identical_results',bench['identical_results'] and len({v['result_sha256'] for v in bench['queries'].values()})==1)
    check('benchmark_has_runtime_memory_explain',all(len(v['seconds'])==3 and v['max_peak_buffer_memory_bytes']>0 for v in bench['queries'].values()) and all((ROOT/f'reports/query_{n}_explain.txt').exists() for n in bench['queries']))
    db=ROOT/'data/cascade.duckdb'
    database_checked=False
    if db.exists() and not historical_scenarios:
        database_checked=True;c=duckdb.connect(str(db),read_only=True)
        from .modeling import load_rows,json_default
        fingerprint=hashlib.sha256()
        for row in load_rows(c):fingerprint.update(json.dumps(row,sort_keys=True,default=json_default).encode())
        feature_hash=fingerprint.hexdigest()
        check('current_feature_rows_match_model_fingerprint',feature_hash==model['feature_rows_sha256'])
        check('full_year_not_quickstart',c.execute('select count(*) from flights').fetchone()[0]==1438465)
        manifest=json.loads((ROOT/'data/source_manifest.json').read_text())
        check('carrier_cohort_source_counts',c.execute('select sum(scheduled_n) from carrier_cohorts').fetchone()[0]==cohort['focal_source_rows'])
        check('carrier_cohort_snapshot_matches_january',cohort['archive_sha256']==next(s for s in manifest['sources'] if s.get('month')==1)['archive_sha256'])
        check('scoped_source_count_reconciliation',sum(s['scoped_rows'] for s in manifest['sources'] if 'month' in s)==c.execute('select count(*) from raw_flights').fetchone()[0])
        for source in manifest['sources']:
            path=ROOT/(f"data/processed/flights/year=2023/month={source['month']:02d}/flights.parquet" if 'month' in source else f"data/processed/weather/year=2023/station={source['station']}/weather.parquet")
            check('full_partition_hash:'+str(path.relative_to(ROOT)),sha(path)==source['parquet_sha256'])
        check('no_daily_monthly_summary_weather',c.execute("select count(*) from stg_weather where report_type in ('SOD','SOM')").fetchone()[0]==0)
        check('no_unmatured_sim_calibration_arrivals',c.execute("select count(*) from flights f where not f.cancelled and not f.diverted and f.dep_delay is not null and not f.arrival_inconsistent and not f.scheduled_arr_clock_inconsistent and not f.actual_dep_clock_inconsistent and f.actual_dep+interval '15 minutes'<timestamp '2023-10-01' and f.sched_dep<timestamp '2023-10-01'-interval '14 hours' and f.actual_arr+interval '15 minutes'>=timestamp '2023-10-01'").fetchone()[0]==0)
        check('no_future_weather_or_events',c.execute('select count(*) from features where weather_available_at>cutoff or max_event_available_at>cutoff').fetchone()[0]==0)
        check('no_inconsistent_rotation_endpoints',c.execute('select count(*) from rotations r join flights f on f.flight_id=r.from_flight_id or f.flight_id=r.to_flight_id where f.arrival_inconsistent or f.scheduled_arr_clock_inconsistent or f.actual_dep_clock_inconsistent').fetchone()[0]==0)
        check('prediction_keys_unique',c.execute('select count(*) from (select airport,cutoff,model,fold,count(*) as n from predictions group by all having n<>1)').fetchone()[0]==0)
        for d in replay['days']:
            for f in d['frames']:
                cutoff=datetime.fromisoformat(f['cutoff'].removesuffix('Z'))
                for a in f['airports']:
                    row=c.execute('select target_n,target_rate,backlog_n from features where airport=? and cutoff=?',[a['airport'],cutoff]).fetchone()
                    check('export_matches_feature:'+a['airport']+':'+f['cutoff'],row==(a['scheduled'],a['target_rate'],a['backlog']))
                    value=c.execute('select prediction from predictions where model=? and airport=? and cutoff=? and split=\'test\'',[model['selected_model'],a['airport'],cutoff]).fetchone()
                    check('export_matches_prediction:'+a['airport']+':'+f['cutoff'],(value[0] if value else None)==a['prediction'])
        c.close()
    report={'verified_at':datetime.now(__import__('datetime').timezone.utc).isoformat(),'passed':True,'checks':checks,'check_count':len(checks),'full_database_checked':database_checked,'limits':'This verifier covers file/data invariants. Public access, browser interaction and release provenance are independently verified in the release evidence; it does not infer them from file presence.'}
    if historical_scenarios:
        # Historical evidence verification never overwrites a published report.
        return {'passed':True,'scope':'historical_scenarios_only','checks':len(checks),
                'current_source_compatible':all(compatibility.values()),
                'current_modules_match':compatibility,
                'full_database_checked':False,
                'limits':'Historical simulator and model snapshots plus portable evidence only. Archived validation used cutoff dates without an October maturity guard. No full database or new study was run.'}
    (ROOT/'reports/verification.json').write_text(json.dumps(report,indent=2)+'\n')
    return {'passed':True,'checks':len(checks),'full_database_checked':database_checked}
if __name__=='__main__':print(json.dumps(run(),indent=2))
