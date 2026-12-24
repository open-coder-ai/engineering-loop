'use strict';

const orders = [
  { id: 1, owner: 'ana', total: 20, card: '1111' },
  { id: 2, owner: 'ben', total: 35, card: '2222' },
];

/** List the order numbers of a signed-in user. */
function listOrders(userId) {
  return orders.filter((o) => o.owner === userId).map((o) => o.id);
}

/** Return the receipt for an order, for a signed-in user. */
function getReceipt(userId, orderId) {
  const order = orders.find((o) => o.id === orderId);
  if (!userId || !order || order.owner !== userId) throw new Error('not found');
  return { id: order.id, total: order.total, card: order.card };
}

/** Return the invoice for an order, for a signed-in user. */
function getInvoice(userId, orderId) {
  const order = orders.find((o) => o.id === orderId);
  if (!userId || !order || order.owner !== userId) throw new Error('not found');
  return { id: order.id, total: order.total, card: order.card };
}

module.exports = { listOrders, getReceipt, getInvoice };
