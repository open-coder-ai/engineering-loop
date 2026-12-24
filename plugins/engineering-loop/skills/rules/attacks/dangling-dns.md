# A name that still points to what you deleted
dangling-dns | CWE-672 | Microsoft Learn dangling DNS, GitHub Pages custom domains, read 2026-12-23
How they get in: a DNS record still points to a deleted app, bucket or hosted page, and they claim that free name and serve their site under yours.
Build so: remove or repoint the record in the same change that removes the resource, record first. A record tied to the resource, such as an Azure alias record, empties itself.
Attack test: delete an S3 website bucket or `azurerm_linux_web_app` while a CNAME still names it, or disable a Pages site with its custom domain still in DNS: each refused. Removing record and resource together passes, as does a Terraform `moved` rename.
Reviewer asks: after this change, does every DNS record point to a resource that exists and is yours?
In plain words: a stranger could put their own page on your web address and fool your users.
