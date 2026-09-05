// Minimal static file server for previewing docs (sandbox-safe: no process.cwd()).
const http = require("http");
const fs = require("fs");
const path = require("path");
const ROOT = "/Users/codesap-dev/Documents/Danvelo/ordermate/docs";
const PORT = 4599;
const TYPES = { ".html": "text/html; charset=utf-8", ".png": "image/png", ".css": "text/css", ".js": "text/javascript", ".svg": "image/svg+xml" };
http.createServer((req, res) => {
  let rel = decodeURIComponent((req.url || "/").split("?")[0]);
  if (rel === "/") rel = "/MeelMate-Platform-Documentation.html";
  const fp = path.join(ROOT, path.normalize(rel).replace(/^(\.\.[\/\\])+/, ""));
  fs.readFile(fp, (err, buf) => {
    if (err) { res.writeHead(404); res.end("Not found"); return; }
    res.writeHead(200, { "Content-Type": TYPES[path.extname(fp)] || "application/octet-stream" });
    res.end(buf);
  });
}).listen(PORT, () => console.log("docs server on http://localhost:" + PORT));
