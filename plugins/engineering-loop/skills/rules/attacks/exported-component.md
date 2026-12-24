# An app part that any app may call
exported-component | CWE-926 | Android exported components, read 2026-12-23
How they get in: another app on the phone starts an open activity, service, receiver or provider and uses what only this app should.
Build so: set `android:exported` on each component, `false` unless others need it. Guard a sensitive open one with a permission, `signature` between your own apps.
Attack test: from a second app, start each internal part and each guarded one without the permission: refused. The launcher activity opens.
Reviewer asks: is each exported component either harmless to any caller or guarded by a permission?
In plain words: another app on your phone could read your data or act through this one.
