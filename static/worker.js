// Runs Python (pandas) inside the browser with Pyodide, in the background so the page stays responsive.
// Your files are read from memory here. They are never sent to any server.
importScripts("https://cdn.jsdelivr.net/pyodide/v0.26.4/full/pyodide.js");

const ready = (async () => {
  postMessage({status: "loading", text: "Loading the analysis engine, step 1 of 3: downloading Python. The first visit takes longer; later visits are faster."});
  const py = await loadPyodide();
  postMessage({status: "loading", text: "Loading the analysis engine, step 2 of 3: loading pandas (the biggest part)."});
  await py.loadPackage(["numpy", "pandas"]);
  postMessage({status: "loading", text: "Loading the analysis engine, step 3 of 3: preparing the analysis code."});
  for (const f of ["analyzer.py", "insights.py", "api.py"]) {
    const text = await (await fetch("python/" + f)).text();  // relative to this file: static/python/
    py.FS.writeFile("/home/pyodide/" + f, text);
  }
  py.runPython("import sys; sys.path.insert(0, '/home/pyodide'); import api");
  postMessage({status: "ready", text: "Ready. Your files stay in this browser tab."});
  return py;
})();
ready.catch(() => postMessage({status: "error", text: "The analysis engine could not load. Check your internet connection and reload the page."}));

onmessage = async (e) => {
  const {id, fn, body, files} = e.data;
  try {
    const py = await ready;
    let payload = body || {};
    if (files) {
      py.FS.mkdirTree("/tmp/up");
      payload = {files: files.map((f, i) => {
        py.FS.writeFile(`/tmp/up/${i}`, new Uint8Array(f.data));
        return {name: f.name, path: `/tmp/up/${i}`};
      })};
    }
    const out = py.pyimport("api").call(fn, JSON.stringify(payload));
    postMessage({id, ok: true, data: JSON.parse(out)});
  } catch (err) {
    postMessage({id, ok: false, error: "The analysis engine is not available. Reload the page and try again."});
  }
};
