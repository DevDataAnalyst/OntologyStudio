# Lineage diagram (source)

The Ontology Studio **🧬 Lineage** tab draws table and column lineage with
[React Flow](https://reactflow.dev) (`@xyflow/react`, MIT) and lays it out left to right with
[dagre](https://github.com/dagrejs/dagre). This folder is the source; the built, committed output is
`components/lineage_graph/` (`index.html`, `assets/lineage.js`, `assets/lineage.css`), so the Databricks App
needs no Node at runtime.

```bash
cd frontend/lineage_graph
npm ci          # or npm install
npm run build   # writes ../../components/lineage_graph
```

| File | What it does |
|---|---|
| `src/App.jsx` | Canvas, toolbar, column tracing, details panel, the ⓘ field-logic popover (`Explain`), events back to Python |
| `src/LineageNode.jsx` | A table / view card: kind, owner, tags, column search, paged columns with per-column handles, ⓘ buttons on columns that carry `logic`, ⊕ expand buttons |
| `src/layout.js` | dagre layout, card heights, column paging, column-lineage closure |
| `src/theme.js`, `src/streamlit.js` | Brand palette with the Streamlit light/dark theme; the component protocol |

Python side: `modules/lineage.py` (reads Unity Catalog lineage or the model's saved lineage) and
`modules/lineage_ui.py` (the tab). Events: `expand {table, dir}` loads one more hop from a card,
`root {table}` starts the lineage at another table.

Field explanations (`column.logic`: summary, steps, sources, formula, comment, origin) are built in Python by
`modules/field_logic.py`, which parses the defining SQL with sqlglot and turns it into plain English.
