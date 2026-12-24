# Storage that anyone on the internet can open
public-storage | CWE-732 | AWS S3, Google Cloud Storage and Azure Blob docs, read 2026-12-23
How they get in: they find a bucket or container that allows anonymous access and list, download or overwrite what is there.
Build so: keep all four S3 Block Public Access settings on, Google `public_access_prevention = "enforced"`, Azure `allowBlobPublicAccess` false. Publish public files from a separate place made for that.
Attack test: `acl = "public-read"`, `block_public_policy = false`, a grant to `allUsers` or `allAuthenticatedUsers`, `allowBlobPublicAccess: true`: each refused. A declared static-website bucket holding only site files passes.
Reviewer asks: is all non-public data closed to anonymous access?
In plain words: your users' files could be open to anyone who guesses the address.
