# A web page calling into the app
webview-bridge | CWE-749 | Android WebView native bridges, read 2026-12-23
How they get in: their page loads in a WebView with a JavaScript bridge and calls the app's methods.
Build so: the bridged view loads only exact listed https hosts; others open in the browser. Keep foreign frames off those pages. Expose harmless methods only.
Attack test: `http://app.example`, `https://app.example.evil.example`, a redirect to one: not loaded in the bridged view. The own page works.
Reviewer asks: is every address the bridged view loads or follows checked for https and an exact listed host?
In plain words: a bad web page could use your app's powers and data.
