# An uploaded file that runs or poisons
upload | CWE-434 | OWASP File Upload, read 2026-12-23
How they get in: a script, web page or oversized file is uploaded, and the server later runs it, serves it as active content or fills up.
Build so: allow only needed types, checked by name and content, with a size limit. Store under a name the server makes, outside the web root; serve with a fixed type.
Attack test: `a.php`, `a.jpg.php`, HTML bytes named `a.png`, an SVG with script, one byte over the limit: refused, nothing stored. `Holiday.Photo.JPG` with real JPEG bytes passes.
Reviewer asks: does every upload pass a type list, content check and size limit, and land where it cannot run?
In plain words: a stranger's file could take over the server or attack people who open it.
