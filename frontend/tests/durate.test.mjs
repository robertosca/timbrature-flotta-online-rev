import { test } from 'node:test';
import assert from 'node:assert/strict';
import { hhmm, sommaOre } from '../src/durate.mjs';

test('conversioni h:mm e riporto', () => {
  for (const [v, expected] of [[8.93,'8:56'],[7.5,'7:30'],[0,'0:00'],[0.999,'1:00'],[132.5,'132:30'],[1/120,'0:01'],[null,'—']]) {
    assert.equal(hhmm(v), expected);
  }
});
test('somma prima di arrotondare', () => {
  assert.equal(hhmm(sommaOre([{ore: 8.93},{ore: 8.93},{ore: 8.93}])), '26:47');
  assert.equal(hhmm(sommaOre([{ore: 25/3600},{ore: 25/3600}])), '0:01');
});
