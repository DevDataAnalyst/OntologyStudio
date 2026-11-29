// Shared state between App.svelte and LinkEdge.svelte (Svelvet creates edges itself, so the edge
// component reads the link data from here, keyed by its source anchor id "s<i>").
import { writable } from "svelte/store";

export const linkMap = writable(new Map());   // anchor index -> link
export const selection = writable(null);      // {type: "node"|"link", id}
export const pal = writable(null);
export const showLabels = writable(true);
export const highlight = writable(new Set()); // link ids touching the selected / searched class
export const linkClick = writable(() => {});
