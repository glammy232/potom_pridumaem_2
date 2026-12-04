import test from 'node:test';
import assert from 'node:assert/strict';
import { parseRubles, rublesInput } from './money';

test('rubles convert exactly to integer kopecks', () => {
  for (const [value, minor] of [['0,01', 1], ['50000', 5_000_000], ['12.30',1230], [' 12,3 ',1230], ['10000000',1_000_000_000]] as const) assert.equal(parseRubles(value), minor);
  assert.equal(parseRubles(rublesInput(5_000_001)),5_000_001);
});
test('money parser rejects rounding, exponents, negatives and values beyond the limit', () => {
  for (const value of ['', '0', '-1', '1e5', '12.345', 'Infinity', 'NaN', '10000000.01', '1 000', '9007199254740993']) assert.equal(parseRubles(value), null, value);
});
