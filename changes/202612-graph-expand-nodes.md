# Graph page: expand nodes from the right-click menu

## Overview

The force-directed graph page (`/graph/<org_key>`, and the author graph at
`/graph/?author_email=...`) had a right-click menu whose items did nothing. They
POSTed to `/add-repos/<id>`, `/add-developers/<id>` and `/add-files/<id>`, none
of which existed, then re-fetched the page's base query, which would have
replaced the graph with itself.

The menu now adds to the graph on screen.

| Node          | Item                | Result |
|---------------|---------------------|--------|
| Developer     | Add repos           | Every repo that developer has committed to, including ones outside the org |
| Repo          | Add key developers  | The repo's top 5 developers by commits (new; replaces "Add developers") |
| Repo          | Add files           | Shows "Add files: not yet implemented" |
| File          | (no menu)           | |
| Background    | (no menu)           | The menu acts on a node |

## Files changed

- `src/kweb_graph_service.py` - `get_author_repos_graph()`, `get_key_developers_graph()`
- `src/kweb2.py` - `GET /graph-expand/repos?author_email=` and `GET /graph-expand/key-developers/{repo_id}?top=5`
- `src/kospex_query.py` - `get_graph_info(ignore_case=True)`
- `src/templates/graph.html` - menu, `expandNode()`, `mergeGraph()`, toast
- `tests/test_graph_expand.py`

## Implementation notes

- **Read-only GETs.** The old handlers used POST for what is a read. The new
  routes are behind the normal kweb login like every other route.
- **Merge, don't replace.** `mergeGraph()` unions nodes by `id` and links by
  source and target `id`, keeps positions of nodes already drawn, and starts new
  nodes beside the expanded one. d3 rewrites `link.source`/`target` from ids to
  node objects once the simulation runs, so links are compared by `.id`.
  "Reset Positions" re-fetches the base query, so it also drops anything added.
- **Case.** Node ids are lowercased (`get_graph_info` selects `LOWER(author_email)`)
  but stored emails are not, so the repos lookup matches with `ignore_case`.
- **Sidebar escaping.** `updateSidebar` put labels, ids and info (from git author
  emails and repo names) into `.html()` unescaped (CWE-79). It now escapes every field.
- **Empty ids.** `get_graph_info` treats a falsy author or repo as "no filter"
  and returns the whole database (81k nodes on a real DB). The service returns
  nothing for a blank id and the repos route answers 400.
- **Key developers** use the same commit counts as the rest of the graph so link
  widths agree (merges are not excluded here, unlike `krunner key-person`).
  Bots are kept and carry `is_bot`, not dropped. `top` is clamped to 1-50.
- **Add files** is deliberately a stub. A repo's file graph is
  `get_repo_files_graph_info()` and would need its own merge rules (file nodes
  have no `node_type`).

## Testing

`tests/test_graph_expand.py` drives `GraphService` against an in-memory DB.
The JS has no automated test; check it by hand on a kweb:
right-click a developer node, then a repo node, then "Add files".
