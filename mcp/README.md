# ExoDossier MCP server

An **agent-native, read-only** [Model Context Protocol](https://modelcontextprotocol.io) server over
the ExoDossier identity graph and its cross-source conflict findings. Point an MCP client (Claude
Desktop, an agent framework, etc.) at it and ask questions like *"does anyone disagree about whether
TOI-1836 is a planet?"* — the model gets clean JSON with full provenance.

It surfaces where the NASA Exoplanet Archive and ExoFOP disagree about the same star or candidate,
with the provenance of each value, and it **does not adjudicate or confirm**.

## Tools (all read-only)

| Tool | Arguments | Returns |
| --- | --- | --- |
| `catalog_stats` | – | Graph totals + cross-source conflict counts + ingestion ledger |
| `search_targets` | `query`, `limit=25` | The planets and candidates a TIC/TOI/CTOI/KOI number, a planet name or a host name finds, one row each |
| `resolve_target` | `id` | Identity + full crosswalk + who-says-what table + conflict flags |
| `target_conflicts` | `id` | Just the attributes that disagree across sources, with per-source claims |
| `list_conflicts` | `type=disposition\|radius\|period\|teff`, `limit=25`, `offset=0`, `q`, `dramatic`, `min_sigma=0` | A page of the conflict corpus; `q` narrows it to a planet, a host or a catalog number, `dramatic` to the false positives that another catalog confirms, `min_sigma=3` to the gaps that the published margins do not explain |
| `new_papers` | `kind=changed\|first\|new`, `limit=25`, `offset=0` | What the papers that NASA's archive took in over three months say of the planets: the numbers they changed, the first ones they gave, and the planets they added |
| `roman_coverage` | – | What the Roman Space Telescope has imaged of the catalog, and the mission's dates |
| `roman_targets` | `kind=planets\|microlensing\|candidates\|all`, `limit=25`, `offset=0` | The catalogued stars it has imaged, most exposures first |
| `roman_exposures` | `id`, `limit=25`, `offset=0` | The public Roman files a target's host star falls in |

`id` accepts any identifier, written the way people write it: a planet name (`TOI-700 d`,
`Kepler-452b`, `51 Pegasi b`), a TOI, CTOI, KOI, TIC or KIC number (`TOI-700.02`, `KOI-752.01`,
`TIC 278892590`) or a host name, which opens the star's first candidate.

**Which id to keep.** Every row that names a planet carries `preferred_id` and `candidate_id`. Keep
`preferred_id`: it is the planet's own name, or its TOI, KOI or CTOI number, and it opens the same
planet tomorrow. `candidate_id` is the number of the row in tonight's graph. `id` takes it too, as a
number or as text, but the nightly rebuild numbers the rows again, and the same number can then open
another planet. `preferred_id` is null when a planet has no name or number of its own.

Each tool returns a single JSON object. `resolve_target`, `target_conflicts` and `roman_exposures`
return `{"error": "not_found", ...}` for an unresolvable id rather than raising.

A claim with a `qualifier` is not a plain measurement: `calculated` (the Archive estimated a radius
from the mass, or a mass from the radius), `msini` (a minimum mass), `upper_limit` or
`lower_limit`. Such a claim is reported and never counted as a disagreement. `candidate.qualifiers`
and `star.qualifiers` say the same of the resolved values.

Nor does a claim with `set_aside`, because it says nothing another source could contradict:
`solution_label` (the Archive's label for one set of values of a planet it lists as confirmed),
`community_report` (the "candidate" of ExoFOP's community list, where any list says more),
`superseded_table` (copied from a KOI table NASA has replaced), `tess_default` (the 5,780 K the TOI
lists fill in for a star they have no temperature for) or `larger_than_sun` (a radius no planet
has).

## Install & run

The server needs the `mcp` SDK plus the repo's `api`/`common` modules and a reachable `exo`
database (`DATABASE_URL`, default `postgresql://oei:oei@localhost:5433/exo`).

```bash
# from the repo root, using the Python 3.14 venv
.venv/bin/pip install -r requirements-api.txt   # fastapi/uvicorn/httpx + mcp 1.x
.venv/bin/python mcp/server.py                  # stdio transport; blocks, serving the client
```

> **SDK version.** `mcp` is bounded to `>=1.30,<2`: the 2.x SDK renames `FastMCP` to
> `MCPServer` and changes the tool API, so this server (written against the 1.x `FastMCP`
> surface) stays on 1.x until it is ported. An exact pin to an old 1.x release is avoided on
> purpose: 1.14.1 imported a private pydantic helper that pydantic 2.14 removed, which broke
> `import mcp` beside a current FastAPI.

> The `mcp/` directory is intentionally **not** a Python package (no `__init__.py`) so it never
> shadows the installed `mcp` SDK; `server.py` appends the repo root to `sys.path` to import
> `api.queries`.

## Client configuration

Claude Desktop / any MCP client that launches a stdio server (`claude_desktop_config.json`):

```json
{
  "mcpServers": {
    "exodossier": {
      "command": "/absolute/path/to/exodossier/.venv/bin/python",
      "args": ["/absolute/path/to/exodossier/mcp/server.py"],
      "env": { "DATABASE_URL": "postgresql://oei:oei@localhost:5433/exo" }
    }
  }
}
```

## Sample agent session

> **User:** Does anyone disagree about whether TOI-1836 is a planet?

The agent calls `search_targets("TOI-1836")`, sees candidate `TOI-1836 c`, then
`target_conflicts("TOI-1836 c")` and gets back:

```json
{
  "target": "TOI-1836 c",
  "host": "TOI-1836",
  "has_conflict": true,
  "conflict_attributes": ["disposition", "..."],
  "conflicts": [
    {
      "attribute": "disposition",
      "assertions": [
        {"source": "exofop_toi",  "value": "FP", "canonical_disposition": "FALSE_POSITIVE"},
        {"source": "nea_toi",     "value": "FP", "canonical_disposition": "FALSE_POSITIVE"},
        {"source": "pscomppars",  "value": "CONFIRMED", "canonical_disposition": "CONFIRMED"},
        {"source": "ps",          "value": "Published Confirmed", "canonical_disposition": "CONFIRMED"}
      ]
    }
  ]
}
```

> **Agent:** Yes — the archives disagree. ExoFOP and the NASA TOI table both mark TOI-1836 c a
> **false positive**, while the Composite table and a published `ps` row call it **confirmed**.
> ExoDossier surfaces the disagreement with provenance; it does not adjudicate which is right.

Other prompts that work well: *"What are the biggest host Teff disagreements that could flip
a habitable-zone call?"* (`list_conflicts("teff")`), *"Which planet radii are further apart than
their error bars allow?"* (`list_conflicts("radius", min_sigma=3)`), *"Which planets got a new mass this autumn?"*
(`new_papers("changed")`, `new_papers("first")`), *"Give me the full provenance for
Kepler-1517 b."* (`resolve_target`), *"How many candidates does nobody agree on?"* (`catalog_stats`), *"Which
planet hosts has Roman looked at the most, and in which files is Kepler-1413?"* (`roman_targets`,
`roman_exposures("Kepler-1413")`).
