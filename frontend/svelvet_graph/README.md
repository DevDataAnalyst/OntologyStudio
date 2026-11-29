# Svelvet network diagram (source)

The Ontology Studio **Network** tab draws the model with [Svelvet](https://github.com/open-source-labs/Svelvet)
(Svelte 4) and lays it out with [dagre](https://github.com/dagrejs/dagre). This folder is the source; the
built, committed output is `components/ontology_graph_svelvet/` (`index.html` + `assets/graph.js`), so the
Databricks App needs no Node at runtime and you only need Node to change the diagram.

```bash
cd frontend/svelvet_graph
npm ci          # or npm install
npm run build   # writes ../../components/ontology_graph_svelvet
```

Commit the rebuilt `components/ontology_graph_svelvet/` with your source change.

| File | What it does |
|---|---|
| `src/App.svelte` | Toolbar, cards (Svelvet `Node`s), selection, connect / repoint / delete / accept / reject, zoom-to-fit |
| `src/LinkEdge.svelte` | One edge: border-to-border path, crow's-foot ends, parallel offsets, self loops, label, click |
| `src/layout.js` | dagre layered layout (left→right or top→down), grid for classes without relationships, placing new classes |
| `src/theme.js` | Brand palette blended with the Streamlit light/dark theme (same rules as the D3 diagram) |
| `src/streamlit.js` | The Streamlit component messages (render, set value, frame height) |

It takes the same arguments and sends the same events as the D3 diagram in `components/ontology_graph`
(see `modules/graph_component.py`), so `handle_event` serves both. Positions are card centres, the same
convention the D3 diagram saves in the model's `layout:` block.

Rollback: set `NETWORK_DIAGRAM: d3` in `app.yaml` (or open the app with `?diagram=d3`).
