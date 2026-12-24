# A cloud role that may do anything
cloud-wildcard-role | CWE-250 | AWS, Google Cloud and Azure IAM guides, read 2026-12-23
How they get in: they take one program or key and use every right its role holds, far beyond its job.
Build so: allow named actions on named resources at the smallest scope. Give no `*` actions, `Owner` or `Editor` to a production workload.
Attack test: `"Action": "*"` with `"Resource": "*"`, `s3:*` on `*`, `roles/editor` for a production service account, an Azure custom role with `"Actions": ["*"]`: each refused. `s3:GetObject` on `arn:aws:s3:::acme-reports/*` passes.
Reviewer asks: does each allow name only the actions and resources this workload needs?
In plain words: one stolen key could take or destroy everything in your cloud account.
