'use strict';

const test = require('node:test');
const assert = require('node:assert');
const { listOrders } = require('./app');

test('lists the orders of a user', () => {
  assert.deepStrictEqual(listOrders('ana'), [1]);
});
