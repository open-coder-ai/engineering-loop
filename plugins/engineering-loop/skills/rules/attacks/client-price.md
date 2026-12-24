# A price the buyer chooses
client-price | CWE-472 | CWE-472, read 2026-12-23
How they get in: they edit the price, total or discount their browser or app sends, and the server believes it.
Build so: take item and quantity from the caller; look up price and discount on the server. Refuse a total that differs.
Attack test: price 0.01 for a 20.00 item, total 0, an unearned discount of 100%: each refused or ignored, nothing sold cheap. Item and quantity alone pass.
Reviewer asks: is every charged price computed from data the server holds?
In plain words: a buyer could pay whatever they like.
