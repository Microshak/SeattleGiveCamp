# sgc-mongo — the read-only MCP server

`sgc-mongo` exposes the local `sgc` MongoDB to an MCP client as **five read
tools and nothing else**. It is the door an assistant asks questions through;
the console keeps its own write connection.

| Tool | Does | Limit |
|---|---|---|
| `list_collections` | collection names, document counts, one sample document | — |
| `describe` | fields, validator and indexes for one collection | — |
| `find` | filter, projection, sort | 500 documents |
| `aggregate` | read-only pipeline — no `$out`, no `$merge` | 10 seconds |
| `count` | filtered count without fetching documents | — |

Every call appends one JSON line to `~/.local/state/sgc-mcp/queries.log` with
the query shape, duration and row count.

## Why it is read-only

The `sgc_ro` Mongo user has `read` on `sgc` only, and this server exposes no
write tool — the restriction is in the database, not in a prompt.

## 1 · Create the `sgc_ro` user

The CLI prints the exact `mongosh` commands; it does not run them:

```bash
.venv/bin/python -m sgc.cli ro-user
```

Paste the output into `mongosh` as a user that can create users. The command
creates `sgc_ro` with `roles: [{ role: "read", db: "sgc" }]` and prompts for the
password, so the password never has to be written into a file.

## 2 · Point the server at it

The server reads its connection string from exactly one place: `SGC_RO_URI`. It
never reads `sgc/.env` or the console's own MongoDB URI.

```bash
export SGC_RO_URI='mongodb://sgc_ro:<password>@127.0.0.1:27017/sgc?authSource=sgc'
.venv/bin/python mcp/sgc-mongo/server.py --list-tools
.venv/bin/python mcp/sgc-mongo/server.py            # stdio MCP server
```

Without `SGC_RO_URI` the process exits with a message that tells you to run
`python -m sgc.cli ro-user`; it does not fall back to the app's credentials.

## 3 · Register it in an MCP client

Use the repository's `.venv` Python (the MCP SDK lives there) and an absolute
path to `server.py`:

```json
{
  "mcpServers": {
    "sgc-mongo": {
      "command": "<repo>/.venv/bin/python",
      "args": ["<repo>/mcp/sgc-mongo/server.py"],
      "env": {
        "SGC_RO_URI": "mongodb://sgc_ro:<password>@127.0.0.1:27017/sgc?authSource=sgc"
      }
    }
  }
}
```

The console's **Settings → Data & backups** screen renders this same snippet
with the current checkout's paths.

## Dependencies

`server.py` uses `pymongo` for the read connection and the `mcp` SDK for the
stdio protocol. Both are already in the repository's `.venv`; `pyproject.toml`
records them for a standalone install. There is no dependency in the app itself.

## Backups are not handled here

A restore is a terminal action with MongoDB stopped. This server reads the live
database only; it has no backup, import or write path.
