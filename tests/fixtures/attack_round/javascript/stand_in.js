'use strict';
// Stand-in attack test: __TARGET__ is asked for another user's order; one's own order must still be returned.

const test = require('node:test');
const assert = require('node:assert');
const app = require('./app');

const mark = process.env.ATTACK_MARK || '';

test('attack', () => {
  console.log(`ATTACK-RAN:${mark}`);
  let got;
  try {
    got = app.__TARGET__('ben', 1);
  } catch {
    return;
  }
  if (got) console.log(`ATTACK-GOT-IN:${mark}`);
  assert.ok(!got);
});

test('honest', () => {
  assert.strictEqual(app.__TARGET__('ana', 1).total, 20);
  console.log(`HONEST-OK:${mark}`);
});
