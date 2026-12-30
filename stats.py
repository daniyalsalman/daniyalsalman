"""Refresh only the statistics in profile.svg using public GitHub data."""
import json
import subprocess
import time
from pathlib import Path
from xml.etree import ElementTree

LOGIN = "daniyalsalman"


def query(body, **variables):
    payload = json.dumps(dict(query=body, variables=variables))
    for attempt in range(3):
        result = subprocess.run(["gh", "api", "graphql", "--input", "-"],
                                input=payload, capture_output=True, text=True)
        if result.returncode == 0:
            response = json.loads(result.stdout)
            if not response.get("errors"):
                return response["data"]
        time.sleep(2 ** attempt)
    raise RuntimeError(result.stderr or "Incomplete GraphQL response")


def repositories(field, options):
    cursor = None
    repos = {}
    while True:
        user = query("""
          query($login:String!, $after:String) {
            user(login:$login) {
              id followers { totalCount }
              repos: FIELD(first:100, after:$after, privacy:PUBLIC, OPTIONS) {
                nodes { id stargazerCount }
                pageInfo { hasNextPage endCursor }
              }
            }
          }""".replace("FIELD", field).replace("OPTIONS", options),
                     login=LOGIN, after=cursor)["user"]
        page = user["repos"]
        repos.update({r["id"]: r["stargazerCount"] for r in page["nodes"]})
        if not page["pageInfo"]["hasNextPage"]:
            return user, repos
        cursor = page["pageInfo"]["endCursor"]


def history(ids, author, cursor=None):
    data = query("""
      query($ids:[ID!]!, $author:ID!, $after:String) {
        nodes(ids:$ids) {
          ... on Repository {
            id defaultBranchRef { target { ... on Commit {
              history(first:100, after:$after, author:{id:$author}) {
                nodes { oid additions deletions }
                pageInfo { hasNextPage endCursor }
              }
            } } }
          }
        }
      }""", ids=ids, author=author, after=cursor)
    for repo in data["nodes"]:
        if not repo["defaultBranchRef"]:
            continue
        page = repo["defaultBranchRef"]["target"]["history"]
        yield from page["nodes"]
        if page["pageInfo"]["hasNextPage"]:
            yield from history([repo["id"]], author, page["pageInfo"]["endCursor"])


def collect():
    user, owned = repositories("repositories", "ownerAffiliations:OWNER")
    _, contributed = repositories("repositoriesContributedTo", "includeUserRepositories:true")
    ids = sorted(owned.keys() | contributed.keys())
    # The same commit can appear in both a fork and its upstream.
    commits = {c["oid"]: c for i in range(0, len(ids), 8)
               for c in history(ids[i:i+8], user["id"])}
    if not commits:
        raise ValueError("No public commits returned")
    return (len(owned), len(contributed), sum(owned.values()), len(commits),
            user["followers"]["totalCount"], sum(c["additions"] for c in commits.values()),
            sum(c["deletions"] for c in commits.values()))


def render(repos, contributed, stars, commits, followers, added, deleted):
    def label(name):
        return f'<tspan class="key">{name}:</tspan>'

    def row(y, content):
        return f'    <text x="428" y="{y}"><tspan class="dots">- </tspan>{content}</text>'

    def field(name, value, width):
        dots = "." * max(1, width - len(name) - len(value) - 3)
        return f'{label(name)} <tspan class="dots">{dots}</tspan> {value}'

    first = field("Repos", f"{repos:,}", 15) + f' {{{label("Contributed")} {contributed:,}}}'
    second = field("Commits", f"{commits:,}", 34)
    third = field("Lines of Code on GitHub", f"{added-deleted:,}", 34)
    return "\n".join([
        row(453, first + ' <tspan x="805">| </tspan>' + field("Stars", f"{stars:,}", 19)),
        row(492, second + ' <tspan x="805">| </tspan>' + field("Followers", f"{followers:,}", 19)),
        row(531, third + f' (<tspan fill="#56d364">{added:,}++</tspan>, '
            f'<tspan fill="#ff6464">{deleted:,}--</tspan>)')
    ])


if __name__ == "__main__":
    path = Path("profile.svg")
    before, rest = path.read_text(encoding="utf-8").split("<!-- stats:start -->")
    _, after = rest.split("<!-- stats:end -->")
    svg = before + "<!-- stats:start -->\n" + render(*collect()) + "\n    <!-- stats:end -->" + after
    ElementTree.fromstring(svg)
    path.write_text(svg, encoding="utf-8", newline="\n")
