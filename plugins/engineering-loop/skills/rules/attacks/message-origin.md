# A message from a window you do not know
message-origin | CWE-346 | MDN Window.postMessage, read 2026-12-23
How they get in: a foreign page that frames or opened yours posts a message, or receives one sent to `*`.
Build so: compare `event.origin` exactly with the expected origin before using the data, then check the data's shape. Name that origin when sending.
Attack test: a message from `https://evil.example` or `https://app.example.com.evil.example`: ignored, nothing changes; a send never reaches another origin. The listed origin passes; a Web Worker's own messages need no check.
Reviewer asks: does every window message listener check the exact origin, and every send name one?
In plain words: another website could give your app orders or read what it sends.
