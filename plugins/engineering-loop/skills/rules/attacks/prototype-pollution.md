# An outside key that changes every object
prototype-pollution | CWE-1321 | OWASP Prototype Pollution Prevention, read 2026-12-23
How they get in: an outside key such as `__proto__` reaches a deep merge or path setter, and every object gains their property.
Build so: keep outside keys in a `Map`, or copy only listed fields. A merge or path setter refuses `__proto__`, `constructor` and `prototype` at every depth.
Attack test: merge `{"__proto__": {"isAdmin": true}}` and `{"constructor": {"prototype": {"x": 1}}}`, set the path `a.__proto__.x`: each refused, `({}).isAdmin` stays undefined. A nested `{"theme": {"color": "red"}}` merges.
Reviewer asks: is every write under an outside key unable to reach a prototype?
In plain words: one crafted request could make every user an admin, or crash your app.
