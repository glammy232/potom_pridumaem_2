"""Offline integrity/math/paired-response/ledger audit. No network or DB access."""
from pathlib import Path
from collections import defaultdict
import ast,datetime,hashlib,json,re
ROOT=Path(__file__).resolve().parent

def load(path):return json.loads(path.read_text())
def digest(value):return hashlib.sha256(json.dumps(value,sort_keys=True,ensure_ascii=False,separators=(',',':'),allow_nan=False).encode()).hexdigest()
def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()
def grader(path):
    tree=ast.parse(path.read_text())
    definitions=[x for x in tree.body if isinstance(x,ast.FunctionDef) and x.name in {'norm','scalar_match','grade'}]
    assert len(definitions)==3
    context={'re':re,'datetime':datetime}
    exec(compile(ast.Module(body=definitions,type_ignores=[]),str(path),'exec'),context)
    return context['grade']
def receipt(path,lookup):
    r=load(path);rows=[lookup[i] for i in r['ordered_case_ids']]
    assert hashlib.sha256(json.dumps(rows,ensure_ascii=False,indent=2).encode()).hexdigest()==r['original_rows_sha256'],path

def financial(path):
    traces=load(path);contracts=set()
    for trace in traces:
        c=trace['contract'];contracts.add(c['contract_id']);assert trace['case_id']==c['contract_id']
        rows=trace['events_and_ledger'];payer=next(p for p in c['parties'] if p['role']=='payer')
        balances=defaultdict(int,{payer['wallet_id']:rows[0]['state']['external_total_minor']})
        wallets={p['party_id']:p['wallet_id'] for p in c['parties']}
        for row in rows:
            for op in row['operations']:
                amount=op['amount_minor'];assert type(amount) is int and amount>0
                assert balances[op['from_account']]>=amount
                balances[op['from_account']]-=amount;balances[op['to_account']]+=amount
            state=row['state'];expected={wallets[w['party_id']]:w['available_minor'] for w in state['wallets']}
            expected.update({'escrow:'+c['contract_id']+':'+r['reserve_id']:r['amount_minor'] for r in state['reserves']})
            assert all(balances[account]==expected.get(account,0) for account in set(balances)|set(expected)),trace['scenario_id']
            assert sum(balances.values())==state['external_total_minor']
        assert rows[-1]['state']['lifecycle'] in {'completed','cancelled','defaulted'} and not rows[-1]['state']['reserves']
        assert digest(rows)==trace['second_run_sha256']
    return len(traces),contracts

def verify():
    expected=load(ROOT/'RESULTS.json');all_clean=[];manifests=[]
    for directory,n,baseline,critic in [('g1-50',50,42,50),('critic-200',200,99,192)]:
        root=ROOT/directory;cases=load(root/'corpus.json');byid={c['id']:c for c in cases}
        assert len(cases)==len(byid)==n
        assert sha(root/'corpus.json')==load(root/'protocol.json')['corpus_sha256']
        rows={p.stem:load(p) for p in (root/'cases').glob('*.json')};assert set(rows)==set(byid)
        if directory=='g1-50':
            assert sum(c['kind']=='correct' for c in cases)==30
            grade=grader(root/'runner.py');parts=[(root,list(byid))];receipt(root/'raw-receipt.json',rows)
        else:
            assert sum(c['kind']=='correct' for c in cases)==80
            assert all(sum(c['kind']==kind for c in cases)==40 for kind in ['contradiction','circular','no_exit'])
            grade=grader(root/'runner.py');parts=[];cohort_ids=[]
            for i in range(1,5):
                d=root/f'cohort-{i}';assert (d/'exit-code.txt').read_text().strip()=='0'
                sub=load(d/'corpus.json');ids=[c['id'] for c in sub];assert len(ids)==50
                assert sha(d/'corpus.json')==load(d/'protocol.json')['corpus_sha256']
                assert all(c==byid[c['id']] for c in sub);parts.append((d,ids));cohort_ids.extend(ids);receipt(d/'raw-receipt.json',rows)
            assert len(cohort_ids)==len(set(cohort_ids))==200
        for d,ids in parts:manifests.append(load(d/'source-manifest.json'))
        for identifier,row in rows.items():
            case=byid[identifier];assert not row.get('harness_error')
            for arm in ['A','B']:
                correct,_=grade(case,row[arm]);assert correct==row[arm]['correct'],(identifier,arm)
                assert all(h['status'] in [200,201] for h in row[arm]['http']),identifier
            assert row['A']['after_interview']['terms']==row['B']['after_interview']['terms']
            for role in ['interview','compose']:
                original=[x for x in row['wire_calls'] if x['arm']=='A' and x['role']==role]
                paired=[x for x in row['wire_calls'] if x['arm']=='B' and x['role']==role]
                for j,wire in enumerate(paired):assert wire.get('replayed_from_arm_A') and wire.get('response')==original[j].get('response')
            if case['kind']=='correct':
                final=row['B']['final'];v=final['verification'];assert row['B']['correct'] and v['valid']
                assert v['dsl_sha256']==digest(final['contract'])
                assert v['limits']=={'states':100000,'transitions':500000,'elapsed_ms':25000}
                all_clean.append(final['contract']['contract_id'])
        a=sum(r['A']['correct'] for r in rows.values());b=sum(r['B']['correct'] for r in rows.values());assert (a,b)==(baseline,critic)
        summary=load(root/('summary.json' if directory=='g1-50' else 'aggregate-summary.json'))
        assert (summary['baseline'],summary['critic'])==(a,b)
        accuracy=summary.get('critic_accuracy',summary.get('accuracy'));assert abs(accuracy-b/n)<1e-12
        assert abs(summary['relative_improvement']-(b-a)/a)<1e-12
        print(f'{directory}: {a}/{n} -> {b}/{n}; accuracy={b/n:.2%}; relative uplift={(b-a)/a:.2%}')
    assert len(all_clean)==len(set(all_clean))==110
    assert all(m==manifests[0] for m in manifests)
    locks=load(ROOT/'g1-50/current-lock-mutations.json');assert locks['n']==locks['correct']==6
    for case in locks['cases']:
        assert case['correct'] and not case['verification']['valid'] and case['counterexample_replay']
        assert any(e['code']=='FUNDS_LOCKED' and e['counterexample'] for e in case['verification']['errors'])
    annual=load(ROOT/'annual-rental/retest-default-25s.json');assert annual['passed'] and annual['verification']['valid']
    assert annual['verification']['limits']=={'states':100000,'transitions':500000,'elapsed_ms':25000}
    before=load(ROOT/'annual-rental/original-10s-failure.json');assert not before['verification']['valid']
    assert before['verification']['dsl_sha256']==annual['verification']['dsl_sha256']
    assert all(x['replay_equal'] for x in annual['execution_runs'])
    n1,c1=financial(ROOT/'g1-50/api-contract-financial-traces.json');n2,c2=financial(ROOT/'critic-200/actual-contract-financial-traces.json')
    assert n1==120 and n2==332 and len(c1)==30 and len(c2)==83 and not c1&c2
    assert expected['finances']['pairs']==n1+n2==452 and expected['finances']['executions']==904
    assert expected['formal_properties']['passed']==len(all_clean)==110
    assert all(expected['criteria'].values())
    manifest=load(ROOT/'MANIFEST.json')
    for name,value in manifest['files'].items():assert sha(ROOT/name)==value,name
    for f in ROOT.rglob('*'):
        if f.is_file():
            assert not f.name.startswith('private-test.sqlite3') and f.suffix not in {'.zip','.sqlite3','.db','.env','.pem','.key'}
            raw=f.read_bytes();assert not re.search(rb'-----BEGIN (?:RSA |OPENSSH |EC )?PRIVATE KEY-----',raw)
            assert not re.search(rb'\bsk-[A-Za-z0-9]{24,}',raw)
    print('PASS: 110 formal reports, 6 locked-fund mutations, annual default-budget retest, 452 ledger/replay pairs; source and raw receipts verified.')
    print('Scope: G1-50 acceptance and separate 80/120 semantic challenge; not production prevalence or independent external certification.')

if __name__=='__main__':verify()
