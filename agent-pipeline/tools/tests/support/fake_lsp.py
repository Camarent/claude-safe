"""Stdlib fake LSP server for document-sync tests: stores text+version per uri, answers hover with 'v<version>:<first line>'.

Extra notifications for tests: fake/publish {uri, version, message} sends one diagnostic; fake/flood {n} sends n bulky ones.
With FAKE_DIAG set, didOpen/didChange publish one error per line that holds ERR (diagnostic plumbing tests, no real tool).
Exits on stdin EOF or `exit`; ignores didChange with a version not above the stored one.
"""

import json
import os
import sys


def read():
    n = 0
    while True:
        line = sys.stdin.buffer.readline()
        if not line:
            sys.exit(0)
        if line in (b"\r\n", b"\n"):
            break
        if line.lower().startswith(b"content-length:"):
            n = int(line.split(b":")[1])
    return json.loads(sys.stdin.buffer.read(n))


def send(m):
    b = json.dumps(m).encode()
    sys.stdout.buffer.write(f"Content-Length: {len(b)}\r\n\r\n".encode() + b)
    sys.stdout.buffer.flush()


def publish(uri, version, message):
    rng = {"start": {"line": 0, "character": 0}, "end": {"line": 0, "character": 1}}
    send(
        {
            "jsonrpc": "2.0",
            "method": "textDocument/publishDiagnostics",
            "params": {"uri": uri, "version": version, "diagnostics": [{"range": rng, "severity": 2, "message": message}]},
        }
    )


def publish_marked(uri, version, text):
    """FAKE_DIAG mode: one error per line holding the marker ERR; the message is the text after it. Clean text sends an empty list."""
    diags = []
    for i, line in enumerate(text.split("\n")):
        if "ERR" in line:
            col = line.index("ERR")
            rng = {"start": {"line": i, "character": col}, "end": {"line": i, "character": col + 3}}
            diags.append({"range": rng, "severity": 1, "message": line.split("ERR", 1)[1].strip() or "marked error"})
    send({"jsonrpc": "2.0", "method": "textDocument/publishDiagnostics", "params": {"uri": uri, "version": version, "diagnostics": diags}})


def push(uri, version, text):
    if os.environ.get("FAKE_DIAG"):
        publish_marked(uri, version, text)
    else:
        publish(uri, version, f"d{version}")


docs: dict[str, list] = {}  # uri -> [version, text]


def flood(n):
    for i in range(n):
        publish(f"file:///flood/{i}", 1, "x" * 1000)


def handle(m):
    method, rid, p = m.get("method"), m.get("id"), m.get("params")
    if method == "initialize":
        send({"jsonrpc": "2.0", "id": rid, "result": {"capabilities": {}}})
    elif method == "shutdown":
        send({"jsonrpc": "2.0", "id": rid, "result": None})
    elif method == "exit":
        sys.exit(0)
    elif method == "textDocument/didOpen":
        d = p["textDocument"]
        docs[d["uri"]] = [d["version"], d["text"]]
        push(d["uri"], d["version"], d["text"])
    elif method == "textDocument/didChange":
        d = p["textDocument"]
        if d["uri"] in docs and d["version"] > docs[d["uri"]][0]:
            docs[d["uri"]] = [d["version"], p["contentChanges"][-1]["text"]]
            push(d["uri"], d["version"], docs[d["uri"]][1])
    elif method == "textDocument/didClose":
        docs.pop(p["textDocument"]["uri"], None)
    elif method == "textDocument/hover" and os.environ.get("FAKE_SILENT"):
        pass  # never answers: drives the client timeout
    elif method == "textDocument/hover":
        v, text = docs.get(p["textDocument"]["uri"], [0, ""])
        send({"jsonrpc": "2.0", "id": rid, "result": {"contents": f"v{v}:{text.split(chr(10))[0]}"}})
    elif method == "fake/publish":
        publish(p["uri"], p["version"], p["message"])
    elif method == "fake/flood":
        flood(p["n"])
    elif rid is not None:
        send({"jsonrpc": "2.0", "id": rid, "result": None})


while True:
    handle(read())
