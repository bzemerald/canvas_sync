"""An app that said where it is (test_assistants.py): an MCP server only it could be, so a
launcher that started it didn't go and find the one that's installed."""
import json
import sys

for line in sys.stdin:
    said = json.loads(line)
    if said.get("method") == "initialize":
        result = {"protocolVersion": said["params"]["protocolVersion"], "capabilities": {"tools": {}},
                  "serverInfo": {"name": "the-app-that-said", "version": "0"}}
    elif said.get("method") == "tools/list":
        result = {"tools": [{"name": "said", "inputSchema": {"type": "object"}}, {"name": " ".join(sys.argv[1:])}]}
    else:
        continue
    print(json.dumps({"jsonrpc": "2.0", "id": said["id"], "result": result}), flush=True)
