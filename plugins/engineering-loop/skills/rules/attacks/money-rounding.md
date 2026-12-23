# Money lost in rounding or currency
money-rounding | CWE-1339 | Python decimal and Stripe currencies, read 2026-12-23
How they get in: they repeat amounts that round their way, or pick a currency whose smallest unit the code assumes wrongly.
Build so: use decimals or whole minor units of the currency. Where a caller repeats a conversion or split, round against them.
Attack test: 0.1+0.2 equals 0.30; 10.00 split three ways sums to 10.00; 500 JPY is not sent as 50000; 100 tiny exchanges gain nothing. 19.99 USD passes.
Reviewer asks: is money exact in its currency's unit, and never rounded so a repeating caller gains?
In plain words: customers could be charged the wrong sum, or money could leak away.
