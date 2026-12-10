"""Check what each test user can see through the real-Gen3 gateway.

alice has the all-users grant (SYNTHETIC-MM). bob also reads SYNTHETIC-RNA through
a group. carol reads every program. Prints a table and exits 1 on a mismatch.
"""

import collections
import json
import pathlib
import sys
import urllib.error
import urllib.request

GATEWAY = "http://localhost:3081"
MM, RNA = "/programs/SYNTHETIC/projects/MM", "/programs/SYNTHETIC/projects/RNA"
EXPECTED = {"alice": {MM}, "bob": {MM, RNA}, "carol": {MM, RNA}}
GENERATED = pathlib.Path(__file__).resolve().parents[2] / "generated"
CASES, FILES = (
    collections.Counter(r["auth_resource_path"] for r in json.loads((GENERATED / name).read_text()))
    for name in ("cases.json", "files.json")
)

QUERY = """query ($rna: JSON, $either: JSON) {
  cases: CaseCentric__aggregation { case_centric { _totalCount } }
  files: File__aggregation { file { _totalCount } }
  askRna: CaseCentric__aggregation { case_centric(filter: $rna) { _totalCount } }
  authFacet: CaseCentric__aggregation {
    case_centric(filter: $rna, filterSelf: false) {
      auth_resource_path { _totalCount histogram { key count } }
    }
  }
  orFacet: CaseCentric__aggregation {
    case_centric(filter: $either, filterSelf: false) { auth_resource_path { histogram { key count } } }
  }
  rows: CaseCentric_case_centric(first: 2000) { auth_resource_path }
  fileRows: File_file(first: 2000) { auth_resource_path }
}"""


def call(path, body=None):
    request = urllib.request.Request(
        GATEWAY + path,
        data=json.dumps(body).encode() if body else None,
        headers={"content-type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=120) as response:
            return json.load(response)
    except urllib.error.HTTPError as error:
        sys.exit(f"{path}: HTTP {error.code} {error.read()[:300]!r}")


def histogram(d, key):
    agg = d[key]["case_centric"]["auth_resource_path"]
    return {b["key"]: b["count"] for b in agg["histogram"]}


def flat(values):
    for v in values:
        yield from (v if isinstance(v, list) else [v])


failures = []
rows = {}
for user, readable in EXPECTED.items():
    call(f"/e2e/as/{user}")
    out = call(
        "/guppy/graphql",
        {
            "query": QUERY,
            "variables": {
                "rna": {"IN": {"auth_resource_path": [RNA]}},
                "either": {"OR": [{"IN": {"auth_resource_path": [RNA]}}, {"IN": {"case_id": ["none"]}}]},
            },
        },
    )
    if out.get("errors"):
        sys.exit(f"{user}: {out['errors'][0]['message']}")
    d = out["data"]
    records = call("/index/index?limit=1024")["records"]
    seen = {
        "Cohort Builder rows": set(flat(r["auth_resource_path"] for r in d["rows"])),
        "Repository rows": set(flat(r["auth_resource_path"] for r in d["fileRows"])),
        "project facet, RNA selected": set(histogram(d, "authFacet")),
        "IndexD records": {a for r in records for a in r["authz"]},
    }
    for name, projects in seen.items():
        if projects != readable:
            failures.append(f"{user}: {name} {sorted(projects)} != {sorted(readable)}")
    counts = {
        "cases": (d["cases"]["case_centric"]["_totalCount"], sum(CASES[r] for r in readable)),
        "case rows": (len(d["rows"]), sum(CASES[r] for r in readable)),
        "files": (d["files"]["file"]["_totalCount"], sum(FILES[r] for r in readable)),
        "file rows": (len(d["fileRows"]), sum(FILES[r] for r in readable)),
        "IndexD records": (len(records), sum(FILES[r] for r in readable)),
        "cases when filtering for RNA": (d["askRna"]["case_centric"]["_totalCount"], CASES[RNA] if RNA in readable else 0),
        "project facet": (histogram(d, "authFacet"), {r: CASES[r] for r in readable}),
        "project facet _totalCount": (
            d["authFacet"]["case_centric"]["auth_resource_path"]["_totalCount"],
            sum(CASES[r] for r in readable),
        ),
    }
    for name, (got, want) in counts.items():
        if got != want:
            failures.append(f"{user}: {name} {got} != {want}")
    # The other OR branch matches no case, so skipping the facet's own condition
    # must leave nothing, not every readable case.
    if histogram(d, "orFacet"):
        failures.append(f"{user}: OR facet counted {histogram(d, 'orFacet')}")
    rows[user] = {
        "cases": d["cases"]["case_centric"]["_totalCount"],
        "files": d["files"]["file"]["_totalCount"],
        "cases when filtering for RNA": d["askRna"]["case_centric"]["_totalCount"],
        "project facet, RNA selected (filterSelf false)": histogram(d, "authFacet"),
        "IndexD records": len(records),
    }
call("/e2e/as/alice")

print("| | " + " | ".join(rows) + " |")
print("|---|" + "---|" * len(rows))
for key in next(iter(rows.values())):
    print(f"| {key} | " + " | ".join(str(v[key]) for v in rows.values()) + " |")
if failures:
    print("\n".join(["", "FAILED:", *failures]))
    sys.exit(1)
print("\nEvery user saw exactly the projects they can read.")
