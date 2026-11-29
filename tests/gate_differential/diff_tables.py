"""Gate differential harness: git 2.43's option tables for push, send-pack, fetch, pull and ls-remote."""
from diff_git import Opt

PUSH = [Opt("v", "verbose"), Opt("q", "quiet"), Opt(None, "repo", "required"), Opt(None, "all"),
        Opt(None, "mirror"), Opt("d", "delete"), Opt(None, "tags"), Opt("n", "dry-run"), Opt(None, "porcelain"),
        Opt("f", "force"), Opt(None, "force-with-lease", "optional"), Opt(None, "force-if-includes"),
        Opt(None, "recurse-submodules", "required"), Opt(None, "thin"), Opt(None, "receive-pack", "required"),
        Opt(None, "exec", "required"), Opt("u", "set-upstream"), Opt(None, "progress"), Opt(None, "prune"),
        Opt(None, "no-verify"), Opt(None, "follow-tags"), Opt(None, "signed", "optional"), Opt(None, "atomic"),
        Opt("o", "push-option", "required"), Opt("4", "ipv4", noneg=True), Opt("6", "ipv6", noneg=True)]
SEND_PACK = [Opt(None, "mirror"), Opt(None, "dry-run"), Opt(None, "porcelain"), Opt(None, "all"),
             Opt(None, "force"), Opt("v", "verbose"), Opt("q", "quiet"), Opt(None, "receive-pack", "required"),
             Opt(None, "exec", "required"), Opt(None, "remote", "required"), Opt(None, "stdin"),
             Opt(None, "thin"), Opt(None, "stateless-rpc"), Opt(None, "atomic"), Opt(None, "signed", "optional"),
             Opt(None, "push-option", "required"), Opt(None, "force-with-lease", "optional"),
             Opt(None, "force-if-includes"), Opt(None, "helper-status"), Opt(None, "progress")]
FETCH = [Opt("v", "verbose"), Opt("q", "quiet"), Opt(None, "all"), Opt(None, "set-upstream"),
         Opt("a", "append"), Opt(None, "atomic"), Opt(None, "upload-pack", "required"), Opt("f", "force"),
         Opt("m", "multiple"), Opt("t", "tags"), Opt("j", "jobs", "required"), Opt(None, "prefetch"),
         Opt("p", "prune"), Opt("P", "prune-tags"), Opt(None, "recurse-submodules", "optional"),
         Opt(None, "dry-run"), Opt(None, "porcelain"), Opt(None, "write-fetch-head"), Opt("k", "keep"),
         Opt("u", "update-head-ok"), Opt(None, "progress"), Opt(None, "depth", "required"),
         Opt(None, "shallow-since", "required"), Opt(None, "shallow-exclude", "required"),
         Opt(None, "deepen", "required"), Opt(None, "unshallow"), Opt(None, "refetch"),
         Opt(None, "update-shallow"), Opt(None, "refmap", "required"), Opt("o", "server-option", "required"),
         Opt("4", "ipv4", noneg=True), Opt("6", "ipv6", noneg=True), Opt(None, "negotiation-tip", "required"),
         Opt(None, "negotiate-only"), Opt(None, "filter", "required"), Opt(None, "auto-maintenance"),
         Opt(None, "auto-gc"), Opt(None, "show-forced-updates"), Opt(None, "write-commit-graph"),
         Opt(None, "stdin"), Opt("n", None), Opt(None, "submodule-prefix", "required"),
         Opt(None, "recurse-submodules-default", "required")]
LS_REMOTE = [Opt("q", "quiet"), Opt(None, "upload-pack", "required"), Opt(None, "exec", "required"),
             Opt("t", "tags"), Opt("h", "heads"), Opt(None, "refs"), Opt(None, "get-url"),
             Opt(None, "sort", "required"), Opt("o", "server-option", "required"), Opt(None, "symref")]
TABLES = {"push": PUSH, "send-pack": SEND_PACK, "fetch": FETCH, "ls-remote": LS_REMOTE}

MERGE = [Opt(None, "stat"), Opt("n", None), Opt(None, "summary"), Opt(None, "log", "optional"), Opt(None, "signoff"),
         Opt(None, "squash"), Opt(None, "commit"), Opt("e", "edit"), Opt(None, "cleanup", "required"), Opt(None, "ff"),
         Opt(None, "ff-only"), Opt(None, "verify"), Opt(None, "verify-signatures"), Opt(None, "autostash"),
         Opt("s", "strategy", "required"), Opt("X", "strategy-option", "required"),
         Opt("S", "gpg-sign", "optional"), Opt("r", "rebase", "optional"), Opt(None, "allow-unrelated-histories")]
PULL_DROPS = ("multiple", "prefetch", "prune-tags", "porcelain", "write-fetch-head", "update-head-ok", "refetch",
              "submodule-prefix", "recurse-submodules-default", "negotiate-only", "filter", "auto-maintenance",
              "auto-gc", "write-commit-graph", "stdin")
PULL = [opt for opt in FETCH if opt.long not in PULL_DROPS and opt.short not in ("m", "P", "u", "n")] + MERGE
TABLES["pull"] = PULL
