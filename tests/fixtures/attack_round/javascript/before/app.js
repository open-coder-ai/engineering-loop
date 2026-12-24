'use strict';

const orders = [
  { id: 1, owner: 'ana', total: 20, card: '1111' },
  { id: 2, owner: 'ben', total: 35, card: '2222' },
];

/** List the order numbers of a signed-in user. */
function listOrders(userId) {
  return orders.filter((o) => o.owner === userId).map((o) => o.id);
}

module.exports = { listOrders };
