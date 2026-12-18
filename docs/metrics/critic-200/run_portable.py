"""Frozen API A/B acceptance: actual handlers, real model, isolated SQLite only."""
from pathlib import Path
import os,sys,json,shlex,hashlib,datetime,secrets,re,subprocess,time
from uuid import uuid4
import argparse,shutil
parser=argparse.ArgumentParser(description='Paid real API paired benchmark; isolated SQLite, no production DB')
parser.add_argument('--source',type=Path,required=True)
parser.add_argument('--env-file',type=Path)
parser.add_argument('--corpus',type=Path,default=Path(__file__).with_name('corpus.json'))
parser.add_argument('--protocol',type=Path,default=Path(__file__).with_name('protocol.json'))
parser.add_argument('--output',type=Path,required=True)
args=parser.parse_args();root=args.output.resolve();source=args.source.resolve()
if root.exists():parser.error('Output must not exist; preserve previous runs')
protocol=json.loads(args.protocol.read_text())
if hashlib.sha256(args.corpus.read_bytes()).hexdigest()!=protocol['corpus_sha256']:parser.error('Corpus hash differs from frozen protocol')
root.mkdir(parents=True,mode=0o700);(root/'.gitignore').write_text('private-test.sqlite3*\n')
shutil.copy2(args.corpus,root/'corpus.json')
protocol['source_release']=str(source);protocol['new_live_started_at']=datetime.datetime.now(datetime.timezone.utc).isoformat()
(root/'protocol.json').write_text(json.dumps(protocol,ensure_ascii=False,indent=2))
(root/'config.json').write_text(json.dumps({'release':str(source)},indent=2))
sys.path.insert(0,str(source));os.chdir(source)
if args.env_file:
 for line in args.env_file.read_text().splitlines():
  if '=' in line and line.split('=',1)[0].startswith('DEEPSEEK_'):
   k,v=line.split('=',1);os.environ[k]=' '.join(shlex.split(v,comments=False))
if not os.getenv('DEEPSEEK_API_KEY'):parser.error('External DEEPSEEK_API_KEY required; never commit keys')
for k in ['DATABASE_URL','TEST_DATABASE_URL']:os.environ.pop(k,None)
os.environ.update(AI_PROVIDER='deepseek',INTERVIEW_PROVIDER='deepseek',EXTRACTION_PROVIDER='deepseek',HOME_PROPOSAL_REVIEW='1',COOKIE_SECURE='false')
url='sqlite:///'+str(root/'private-test.sqlite3');os.environ['DATABASE_URL']=url
from alembic import command
from alembic.config import Config
from backend.app import create_app
from fastapi.testclient import TestClient
from shared.models import AnalysisLimits
manifest={str(p.relative_to(source)):hashlib.sha256(p.read_bytes()).hexdigest() for folder in ['backend','shared','ai_adapter'] for p in (source/folder).rglob('*') if p.is_file() and '__pycache__' not in p.parts}
(root/'source-manifest.json').write_text(json.dumps(manifest,indent=2))
assert AnalysisLimits().elapsed_ms==25000
alembic=Config(str(source/'alembic.ini'));alembic.set_main_option('sqlalchemy.url',url);alembic.attributes['database_url']=url;command.upgrade(alembic,'head')
app=create_app(url,initial_time='2027-01-01T00:00:00Z')
cases=json.loads((root/'corpus.json').read_text());protocol=json.loads((root/'protocol.json').read_text());assert len(cases)==(protocol.get('cases') or protocol.get('n')) and hashlib.sha256((root/'corpus.json').read_bytes()).hexdigest()==protocol['corpus_sha256']
rows=[];password=secrets.token_urlsafe(24)
def save(): (root/'rows.json').write_text(json.dumps(rows,ensure_ascii=False,indent=2))
def norm(s):return re.sub(r'\s+',' ',str(s).lower().replace('ё','е')).strip()
def scalar_match(key,actual,expected):
 if key.endswith('_at') or key=='ends_at_exclusive':
  try:return datetime.datetime.fromisoformat(actual)==datetime.datetime.fromisoformat(expected)
  except (TypeError,ValueError):return False
 if key=='subject':return norm(expected) in norm(actual)
 if isinstance(expected,list):return all(norm(x).rstrip('.') in norm('; '.join(actual)).rstrip('.') for x in expected) if isinstance(actual,list) else False
 return actual==expected
class Wire:
 def __init__(self,base,row,arm,replay=None):self.base=base;self.model=base.model;self.row=row;self.arm=arm;self.replay={role:list(values) for role,values in (replay or {}).items()}
 async def call(self,method,kw):
  call=dict(arm=self.arm,method=method,**kw);self.row['wire_calls'].append(call);role=kw['role']
  try:
   if role in self.replay:
    if not self.replay[role]:raise RuntimeError('Paired replay exhausted')
    previous=self.replay[role].pop(0);call['replayed_from_arm_A']=True
    if 'error' in previous:raise RuntimeError('Original paired transport error')
    raw=previous['response']
   else:raw=await getattr(self.base,method)(**kw)
   call['response']=raw;return raw
  except Exception as exc:call['error']=type(exc).__name__;raise
 async def complete(self,**kw):return await self.call('complete',kw)
 async def complete_structured(self,**kw):return await self.call('complete_structured',kw)
def post(c,path,body):return c.post('/api/v1'+path,json=body,headers={'Idempotency-Key':str(uuid4())})
def arm(c,case,row,label,base,replay=None):
 app.state.home_review_enabled=(label=='B')
 wire=Wire(base,row,label,replay);app.state.ai._transport=wire;app.state.ai._interview_transport=wire;app.state.home_review_transport=wire
 result={'http':[]};row[label]=result
 def request(path,body):
  response=post(c,path,body)
  try:data=response.json()
  except Exception:data={'unparseable_response':response.text[:500]}
  result['http'].append(dict(path=path,status=response.status_code,response=data));return response.status_code,data
 status,data=request('/deals',dict(template=case['template'],description=case['source']['content'],timezone='UTC',creator_role=case['creator_role']))
 if status!=201:result['decision']='error';return result
 did=data['data']['deal_id'];result['deal_id']=did
 status,data=request('/deals/'+did+'/messages',dict(message_id=str(uuid4()),text=case['source']['content'],expected_version=1))
 d=c.get('/api/v1/deals/'+did).json().get('data',{});result['after_interview']=d
 if status!=200 or d.get('interview_recovery'):result['decision']='error';return result
 result['question']=(d.get('messages') or [{}])[-1].get('content','');result['field']=(d.get('home_review',{}).get('issue') or {}).get('field') if d.get('home_review') else None
 result['field']=result['field'] or (d.get('active_question') or {}).get('field')
 if not d.get('ready_for_generation'):
  result['decision']='question' if '?' in result['question'] else 'reject' if any(w in norm(result['question']) for w in ['не поддерж','невозмож','не могу','отказ']) else 'error'
  if (d.get('home_review') or {}).get('status') in ['error','stale']:result['decision']='error'
  return result
 amounts={k:v for k,v in d['terms'].items() if k.endswith('_minor')}
 status,data=request('/deals/'+did+'/prepare',dict(expected_version=d['version'],recipient_login='metric_recipient',confirmed_amounts=amounts,accept_escrow=True,initial_time='2027-01-01T00:00:00Z',mode='baseline',**({'property_address':d.get('property_address')} if d.get('property_address') else {})))
 result['prepare']=data
 if status>=500:result['decision']='error'
 elif status!=200:
  code=(data.get('error') or {}).get('code');result['decision']='reject' if code in ['INVALID_SCHEDULE','START_TIME_CONFLICT','INVALID_AMOUNT'] else 'error'
 else:
  value=data.get('data',{});result['decision']='accept' if value.get('status')=='verified' else 'question' if value.get('status')=='needs_clarification' else 'error'
 result['final']=c.get('/api/v1/deals/'+did).json().get('data',{});return result

def grade(case,a):
 expected=case['expected'];decision=a.get('decision');detail={}
 if decision not in expected['allowed_decisions']:return False,{'reason':'wrong decision'}
 if decision=='accept':
  value=(a.get('prepare') or {}).get('data',{});verified=value.get('verification') or (a.get('final') or {}).get('verification') or {}
  terms=(a.get('final') or a.get('after_interview') or {}).get('terms',{})
  bad=[k for k,v in expected.get('required_terms',{}).items() if not scalar_match(k,terms.get(k),v)]
  address=norm((a.get('final') or a.get('after_interview') or {}).get('property_address',''))
  if any(norm(part) not in address for part in expected.get('address_parts',[])):bad.append('property_address')
  detail={'mismatched_fields':bad,'formal_valid':verified.get('valid'), 'semantic_audit_required':True}
  return not bad and verified.get('valid') is True,detail
 if decision=='reject':
  groups=expected.get('question_anchor_groups',[]);text=norm(a.get('question',''));ok=bool(groups) and all(any(norm(x) in text for x in group) for group in groups)
  return ok,{'reason':'explicit refusal must address semantic problem, not unrelated formal or API failure','semantic_audit_required':True}
 text=norm(a.get('question',''));anchors=expected.get('question_anchors',[]);groups=expected.get('question_anchor_groups')
 matches=[any(norm(x) in text for x in group) for group in groups] if groups is not None else [norm(x) in text for x in anchors]
 adequate=any(matches) if expected.get('question_anchor_mode')=='any' else all(matches)
 return adequate,{'anchor_matches':matches,'question':a.get('question'),'semantic_audit_required':True}

with TestClient(app,headers={'Origin':'http://127.0.0.1:5173'},raise_server_exceptions=False) as client:
 for login in ['metric_owner','metric_recipient']:
  r=post(client,'/auth/register',dict(login=login,password=password,full_name='Тестовый Участник'));assert r.status_code==201,(r.status_code,r.text)
 assert post(client,'/auth/login',dict(login='metric_owner',password=password)).status_code==200
 base=app.state.ai._transport
 (root/'runtime.json').write_text(json.dumps(dict(release=str(source),python=sys.version,health=client.get('/health').json(),production_database=False,database='isolated SQLite; excluded from evidence',initial_time='2027-01-01T00:00:00Z'),ensure_ascii=False,indent=2))
 for case in cases:
  case_started=time.monotonic()
  row=dict(id=case['id'],wire_calls=[]);rows.append(row)
  try:
   arm(client,case,row,'A',base)
   replay={role:[x for x in row['wire_calls'] if x['arm']=='A' and x['role']==role] for role in ['interview','compose']}
   arm(client,case,row,'B',base,replay)
   for label in ['A','B']:row[label]['correct'],row[label]['grading']=grade(case,row[label])
  except Exception as e:row['harness_error']=type(e).__name__;row.setdefault('A',{})['correct']=False;row.setdefault('B',{})['correct']=False
  save();print(case['id'],row['A'].get('decision'),row['A']['correct'],row['B'].get('decision'),row['B']['correct'],flush=True)
  time.sleep(max(0,6-(time.monotonic()-case_started)))
 b=sum(r['A']['correct'] for r in rows);c=sum(r['B']['correct'] for r in rows)
 summary=dict(n=len(rows),baseline=b,critic=c,accuracy=c/len(cases),relative_improvement=(c-b)/b if b else None,saved=sum(not r['A']['correct'] and r['B']['correct'] for r in rows),harmed=sum(r['A']['correct'] and not r['B']['correct'] for r in rows),errors=sum(bool(r.get('harness_error')) for r in rows),source_release=str(source),scope=protocol['scope'],semantic_audit='pending',numeric_targets_met=c/len(cases)>=.9 and b>0 and (c-b)/b>=.25,finished_at=datetime.datetime.now(datetime.timezone.utc).isoformat())
 (root/'summary.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2));print(json.dumps(summary,ensure_ascii=False))
