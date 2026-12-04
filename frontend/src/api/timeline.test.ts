import test from 'node:test';
import assert from 'node:assert/strict';
import {newestTimelineFirst} from './timeline';

test('same-time operations follow the actual event sequence, newest first',()=>{
 const date='2027-01-02T06:23:00Z';
 const entry=(id:string,revision:number,phase=1)=>({id,date,revision,phase,sequence:0});
 const rows=[entry('started',0),entry('dispute',1),entry('proposal',2),entry('completed',3),entry('freeze',0,0),entry('refund',3,0)];
 assert.deepEqual(rows.sort(newestTimelineFirst).map(r=>r.id),['completed','refund','proposal','dispute','started','freeze']);
});
