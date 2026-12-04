"""Explicit, live regression run on synthetic interview cases; never writes deals.

Run with the server's GigaChat environment. Results are regression evidence,
not the hackathon's frozen quality evaluation. No credentials enter the report.
"""
import argparse
import asyncio
import json
from datetime import datetime, timezone
from pathlib import Path
from time import perf_counter
from ai_adapter import GigaChatAi
from ai_adapter.gigachat import open_gigachat
from shared.models import ChatMessage, DraftState, ExecutionContext


def inspect(case, reply):
    errors=[]
    before=case['previous'];after=reply.terms
    for key,value in case['expected'].items():
        if key=='acceptance_criteria':
            rendered=' '.join(after.get(key,[])).casefold()
            if not all(word in rendered for word in ('форм','телефон')):errors.append(f'{key}: expected both agreed criteria')
        elif key=='subject' and isinstance(after.get(key),str) and after[key].casefold()==value.casefold():pass
        elif after.get(key)!=value:errors.append(f'{key}: expected {value!r}, got {after.get(key)!r}')
    for key in case['absent']:
        if key in after:errors.append(f'{key}: must remain absent')
    if case['unchanged'] and before!=after:errors.append('agreed terms changed unexpectedly')
    # An unrelated field cannot be silently rewritten during a focused edit.
    allowed=set(case['expected'])|set(case['absent'])
    if 'starts_at' in allowed or 'ends_at_exclusive' in allowed:allowed|={'ends_at_exclusive','handover_deadline_at'}
    for key in before.keys()|after.keys():
        if key not in allowed and before.get(key)!=after.get(key):errors.append(f'unrelated field changed: {key}')
    if case['expect_address'] is not None and reply.property_address!=case['expect_address']:errors.append('address does not preserve the agreed components')
    if case['id']=='address-incomplete' and reply.property_address is not None:errors.append('incomplete address was accepted')
    if case['contains'] and not any(word in reply.assistant_message.casefold() for word in case['contains']):errors.append('reply did not address the uncertainty/question')
    if 'expected_message' in case and reply.assistant_message!=case['expected_message']:errors.append('reply must ask only the next missing condition')
    if 'expected_ready' in case and reply.ready_for_generation!=case['expected_ready']:errors.append('complete input was not accepted as ready')
    return errors


async def run(args):
    cases=json.loads(Path(args.cases).read_text())
    if args.ids:cases=[c for c in cases if c['id'] in args.ids.split(',')]
    results=[];limit=asyncio.Semaphore(args.concurrency)
    async with open_gigachat() as transport:
        agent=GigaChatAi(transport)
        async def check(case):
            async with limit:
                start=perf_counter()
                try:
                    history=[ChatMessage(role=role,content=text) for role,text in case['history']]
                    history.append(ChatMessage(role='user',content=case['text']))
                    draft=DraftState(session_id='edge-check',contract_id='edge-check',template=case['template'],creator_role=case.get('creator_role','payee'),terms=case['previous'],property_address=case['address'],rental_duration_months=case['duration'],execution_context=ExecutionContext(initial_time='2026-12-04T12:00:00Z',timezone=case['zone']))
                    reply=await agent.interview(history,draft)
                    errors=inspect(case,reply)
                    item={'id':case['id'],'ok':not errors,'errors':errors,'response':reply.model_dump(mode='json')}
                except Exception as error:
                    nested=getattr(error,'validation_error',error)
                    item={'id':case['id'],'ok':False,'errors':[type(error).__name__+': '+str(nested)[:1000]]}
                item['elapsed_ms']=round((perf_counter()-start)*1000)
                results.append(item)
                print(('PASS' if item['ok'] else 'FAIL')+' '+case['id']+' '+('; '.join(item['errors'])),flush=True)
        # Warm the SDK's shared token before concurrent requests.
        if cases:await check(cases[0])
        await asyncio.gather(*(check(case) for case in cases[1:]))
        report={'created_at':datetime.now(timezone.utc).isoformat(),'prompt_version':agent.prompt_version,'total':len(results),'passed':sum(r['ok'] for r in results),'results':results}
    Path(args.output).write_text(json.dumps(report,ensure_ascii=False,indent=2))
    print(f"RESULT {report['passed']}/{report['total']} -> {args.output}",flush=True)
    return report['passed']==report['total']


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--cases',default='tests/ai_integration/cases/interview-edge-cases.json')
    parser.add_argument('--output',default='/tmp/interview-edge-results.json')
    parser.add_argument('--concurrency',type=int,choices=range(1,5),default=1)
    parser.add_argument('--ids')
    raise SystemExit(0 if asyncio.run(run(parser.parse_args())) else 1)
