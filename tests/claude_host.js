// Runs the extension's launcher (mcpb/server/index.js) as Claude Desktop's built-in Node does,
// and prints what the server answers: `node claude_host.js <launcher>` (test_agent.py).
// There an extension's stdin and stdout are streams fed by messages (stdin's methods go to
// another stream, stdout.write posts what's written); the file descriptors lead nowhere.
"use strict";
const { fork } = require("node:child_process");
const path = require("node:path");

if (process.argv[2] === "--host") {
  const { Readable } = require("node:stream");
  const fed = new Readable({ read() {} });
  for (const method of ["on", "once", "pipe", "read", "resume", "pause", "removeListener", "removeAllListeners", "setEncoding"]) {
    process.stdin[method] = fed[method].bind(fed);
  }
  process.stdout.write = (chunk, encoding, done) => {
    process.send({ type: "stdout", content: String(chunk) });
    const after = typeof encoding === "function" ? encoding : done;
    if (after) process.nextTick(after);
    return true;
  };
  process.on("message", (m) => m.type === "stdin" && fed.push(m.data + "\n"));
  process.on("SIGTERM", () => process.exit(0)); // (as it's shut down)
  const main = path.resolve(process.argv[3]);
  process.argv = ["node", main];
  require("node:module").runMain(main);
} else {
  const host = fork(__filename, ["--host", process.argv[2]], { stdio: ["ignore", "ignore", "inherit", "ipc"] });
  const say = (message) => host.send({ type: "stdin", data: JSON.stringify({ jsonrpc: "2.0", ...message }) });
  let text = "";
  host.on("message", (m) => {
    text += m.content;
    for (let end; (end = text.indexOf("\n")) >= 0; text = text.slice(end + 1)) {
      const answer = JSON.parse(text.slice(0, end));
      if (answer.id === 0) {
        say({ method: "notifications/initialized" });
        say({ id: 1, method: "tools/list" });
      } else if (answer.id === 1) {
        console.log(JSON.stringify(answer.result.tools.map((t) => t.name)));
        host.kill("SIGTERM");
      }
    }
  });
  host.on("exit", (code) => process.exit(code ?? 1));
  say({ id: 0, method: "initialize", params: { protocolVersion: "2025-06-18", capabilities: {}, clientInfo: { name: "claude_host.js", version: "0" } } });
}
