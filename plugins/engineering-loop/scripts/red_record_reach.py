"""Which changed files a test run can reach: the quick path asks for a red run only when one of them changed."""
import re

# The whole list: these names, at any folder, and these files of the repository's own .github folder. Never by a
# part of a name, so `Dockerfile.py`, `Dockerfile/app.py` and `src/.github/workflows/x.yml` are code.
NO_CODE = re.compile(
    r"(?:[^\n]*/)?(?:Dockerfile|Containerfile|[\w.-]+\.[Dd]ockerfile|\.dockerignore|\.gitignore|\.gitattributes"
    r"|\.editorconfig|\.mailmap|CODEOWNERS|LICENSE|NOTICE)"
    r"|\.github/workflows/[\w.-]+\.ya?ml|\.github/dependabot\.ya?ml")
# Named like a document, read by a build as code.
BUILD_CODE = re.compile(r"(?:^|/)CMakeLists\.txt\Z")


def needs_red(name, document):
    """Say whether a changed file is code a test can reach: not a document (the pattern) and not in NO_CODE."""
    if BUILD_CODE.search(name):
        return True
    return not (document.search(name) or NO_CODE.fullmatch(name))
