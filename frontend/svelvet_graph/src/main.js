import App from "./App.svelte";

// Svelvet restores a saved graph from localStorage["state"] when it exists; this diagram is driven by
// the app only, so never let a stale saved state replace what Python sends.
try { localStorage.removeItem("state"); } catch (e) { /* storage may be blocked in the iframe */ }

export default new App({ target: document.getElementById("app") });
