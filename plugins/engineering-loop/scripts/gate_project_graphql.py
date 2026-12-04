"""Read a GraphQL document for the project branch rule: its names, with the strings and comments taken out."""
import re

from gate_project_names import Unread

# Every GraphQL mutation that writes a ref or merges: refused by its field name, as most take an opaque id.
GRAPHQL_MOVES = re.compile(r"\b(?:mergePullRequest|enablePullRequestAutoMerge|enqueuePullRequest|"
                           r"updatePullRequestBranch|updateRefs?|deleteRef|createRef|mergeBranch|createCommitOnBranch|"
                           r"createLinkedBranch|revertPullRequest|updateRepository|transferRepository|"
                           r"deleteRepository)\b")
LINE_END = re.compile(r"[\n\r]")


def graphql_names(query):
    """Return a GraphQL document with its strings and comments taken out, so only its names are left to read.

    Raises Unread for a document whose strings do not close.
    """
    found, index = [], 0
    while index < len(query):
        if query.startswith('"""', index):
            end = index + 3
            while True:  # \""" inside a block string is an escaped quote, not its end
                end = query.find('"""', end)
                if end < 0:
                    raise Unread("a GraphQL query whose block string does not close")
                if query[end - 1] != "\\":
                    break
                end += 3
            index = end + 3
        elif query[index] == '"':
            match = re.compile(r'"(?:[^"\\\n]|\\.)*"').match(query, index)
            if not match:
                raise Unread("a GraphQL query whose string does not close")
            index = match.end()
        elif query[index] == "#":
            end = LINE_END.search(query, index)  # a comment runs to the end of its line: \n, \r or \r\n
            index = end.start() if end else len(query)
        else:
            found.append(query[index])
            index += 1
    return "".join(found)
