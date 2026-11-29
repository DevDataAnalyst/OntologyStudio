// Minimal Streamlit component protocol (same messages as components/ontology_graph/index.html).
function post(type, data) {
  window.parent.postMessage(Object.assign({ isStreamlitMessage: true, type }, data || {}), "*");
}
let counter = 0;
export function send(evt) {
  evt.nonce = Date.now() + "-" + counter++;
  post("streamlit:setComponentValue", { value: evt, dataType: "json" });
}
export function setFrameHeight(height) {
  post("streamlit:setFrameHeight", { height });
}
export function onRender(fn) {
  window.addEventListener("message", (ev) => {
    if (ev.data && ev.data.type === "streamlit:render") fn(ev.data.args || {}, ev.data.theme || null);
  });
  post("streamlit:componentReady", { apiVersion: 1 });
}
