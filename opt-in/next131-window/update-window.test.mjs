import test from 'node:test';
import assert from 'node:assert/strict';
import {interpretStatus} from './update-window.mjs';
test('download percentage is derived from bytes, not a timer', ()=>{
  assert.deepEqual(interpretStatus({phase:'downloading',received:25,total:80}),{phase:'downloading',percent:31});
  assert.equal(interpretStatus({phase:'downloading',received:25,total:0}).percent,null);
  assert.equal(interpretStatus({phase:'downloading',received:90,total:80}).percent,null);
});
test('phase and known progress cannot go backwards',()=>{
  assert.equal(interpretStatus({phase:'downloading'}, {phase:'verifying'}),null);
  assert.equal(interpretStatus({phase:'downloading',received:1,total:100}, {phase:'downloading',percent:20}),null);
  assert.equal(interpretStatus({phase:'complete'}, {phase:'failed'}),null);
  assert.equal(interpretStatus({phase:'arbitrary'}),null);
});
test('signature verification and failure do not show percentages',()=>{
  for(const phase of ['verifying','restarting','failed']) {
    assert.equal(interpretStatus({phase,received:99,total:100}).percent,null);
  }
});
