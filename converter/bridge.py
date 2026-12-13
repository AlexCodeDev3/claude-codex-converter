"""Standalone stdio MCP to LSP adapter. Python 3.10+, standard library only."""
from __future__ import annotations

import ast
import contextlib
import json
import os
from pathlib import Path
import queue
import re
import subprocess
import sys
import threading
import time
from urllib.parse import unquote, urlsplit


class Problem(Exception):
    """Client-facing, bounded error."""


LIMIT = 2 * 1024 * 1024
MAX_REPLY = 40000
SKIP = {".git", ".ssh", ".codex", ".claude", ".aws", ".gnupg", ".kube", ".azure",
        ".config", ".docker", ".secrets", ".env", ".netrc", ".npmrc", ".pypirc"}
OPT_NODE = {"pyright-langserver": ("pyright", "langserver.index.js"),
            "typescript-language-server": ("typescript-language-server", "lib/cli.mjs"),
            "intelephense": ("intelephense", "lib/intelephense.js")}


def find_program(command):
    """Never look in the plugin cache, the project or the implicit Windows working directory."""
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._+-]{0,95}", command):
        return None
    extensions = ["", ".exe", ".cmd", ".bat"] if os.name == "nt" else [""]
    for base in os.get_exec_path():
        base = Path(base.strip('"'))
        if not base.is_absolute() or base == Path.cwd() or base == Path(__file__).parent:
            continue
        for ext in extensions:
            exe = base / (command + ext)
            if exe.is_file() and os.access(exe, os.X_OK):
                if os.name == "nt" and exe.suffix.lower() not in {".exe", ".cmd", ".bat"}:
                    continue
                return exe
    return None


def command_line(cfg):
    name = cfg["command"]
    exe = find_program(name)
    if os.name == "nt" and name == "jdtls" and exe and exe.suffix.lower() in (".cmd", ".bat"):
        # Eclipse's batch wrapper may pause on exit. Use the same Python entry point.
        loader = exe.with_name("jdtls")
        if loader.is_file() and exe.with_name("jdtls.py").is_file():
            return [sys.executable, "-I", "-B", "-S", str(loader), *cfg.get("args", [])]
    if os.name == "nt" and name == "kotlin-lsp":
        if exe and (exe.parent / "bin/intellij-server.exe").is_file():
            exe = exe.parent / "bin/intellij-server.exe"
        elif not exe:
            exe = find_program("intellij-server")
    if not exe:
        return None
    args = cfg.get("args", [])
    if os.name == "nt" and exe.suffix.lower() in (".cmd", ".bat"):
        # Resolve conventional local and global npm launchers without parsing or running a shell script.
        if name in OPT_NODE:
            node = find_program("node.exe")
            if node:
                for base in (exe.parent.parent, exe.parent / "node_modules"):
                    path = base.joinpath(*OPT_NODE[name])
                    if path.is_file():
                        return [str(node), str(path), *args]
        if (re.search(r'[&|^%!"<>\r\n()]', str(exe)) or
                not all(re.fullmatch(r"[A-Za-z0-9_.=:+/-]+", arg) for arg in args)):
            raise Problem("Use a native executable or a standard npm launcher for this language server.")
    return [str(exe), *args]


def private_path(path):
    return any(part.casefold() in SKIP or part.casefold().startswith((".env.", ".env-"))
               for part in path.parts)


def open_source(options, cfg):
    project, relative = options.get("project"), options.get("file")
    if not isinstance(project, str) or not Path(project).is_absolute():
        raise Problem("Specify the absolute path of the authorized project directory.")
    if not isinstance(relative, str) or not relative.strip() or Path(relative).anchor or ":" in relative:
        raise Problem("Use a project-relative source file path.")
    candidate = Path(relative)
    if ".." in candidate.parts or private_path(candidate):
        raise Problem("Only files inside the selected project can be inspected.")
    if project.startswith(("//", "\\\\")) or relative.startswith(("/", "\\")):
        raise Problem("Use local project paths.")
    root = Path(project).resolve(strict=True)
    file = (root / candidate).resolve(strict=True)
    if not root.is_dir() or root.parent == root or not file.is_relative_to(root) or not file.is_file():
        raise Problem("Choose a local source file under the selected project.")
    if private_path(file):
        raise Problem("Do not inspect private settings directories.")
    extensions = cfg["extensionToLanguage"]
    language = extensions.get(file.suffix) or extensions.get(file.suffix.lower())
    if not language:
        raise Problem("Unsupported extension. Use " + ", ".join(extensions))
    if file.stat().st_size > LIMIT:
        raise Problem("Source files are limited to 2 MiB.")
    with file.open("rb") as stream:
        raw = stream.read(LIMIT+1)
    if len(raw) > LIMIT:
        raise Problem("Source files are limited to 2 MiB.")
    content = raw.decode("utf-8-sig").replace("\r\n","\n").replace("\r","\n")
    if "\0" in content:
        raise Problem("A UTF-8 text file is required.")
    return root, file, language, content


def position(text, line, column):
    # Callers use human numbering and Unicode characters. LSP defaults to 0-based UTF-16.
    rows = text.split("\n")
    if type(line) is not int or type(column) is not int or not (1 <= line <= len(rows)):
        raise Problem("Use a 1-based line and column.")
    row = rows[line - 1]
    if not 1 <= column <= len(row) + 1:
        raise Problem("The column is outside the requested line.")
    return {"line": line - 1, "character": len(row[:column - 1].encode("utf-16-le")) // 2}


DECL = re.compile(r"(?:^|[ \t])(?:class|struct|interface|enum|type|trait|namespace|module|record|object|"
                  r"fn|func|fun|function|def|sub|const|let|var|val|static|package|impl|actor|protocol)\s+"
                  r"(?:\([^)]{0,180}\)\s*)?([a-zA-Z_$][\w$:.]{0,150})")
METHOD = re.compile(r"^\s*(?:(?:\w+[<>\[\]*?&.,:]*)\s+){1,10}([a-zA-Z_]\w{0,128})\s*\(")


def local_search(op, text, language, query):
    """Deliberately explicit lexical fallback. It never claims to supply semantic LSP answers."""
    result = []
    if op == "outline" and language == "python":
        try:
            tree = ast.parse(text)
        except (SyntaxError, ValueError, RecursionError):
            tree = None
        if tree is not None:
            types = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
            records = sorted((n.lineno, n.name) for n in ast.walk(tree) if isinstance(n, types))
            return {"mode":"python-ast", "symbols":[{"name":n,"line":l} for l,n in records[:250]],
                    "truncated": len(records)>250}
    if op == "occurrences":
        if not isinstance(query, str) or not query or len(query)>180 or "\n" in query:
            raise Problem("Provide a short, literal search string in query.")
    for i, row in enumerate(text.splitlines(),1):
        if len(result) >= 250:
            break
        if op == "occurrences":
            offset = row.find(query)
            while offset >= 0 and len(result) < 250:
                result.append({"line":i, "column":offset+1})
                offset = row.find(query, offset+len(query))
        else:
            code = row.strip()[:500]
            if code.startswith(("//", "/*", "#", "--", "*", "return ", "throw ")):
                continue
            match = METHOD.search(code) or DECL.search(code)
            if match:
                result.append({"line":i,"name":match[1].rstrip(":.")})
    return {"mode":"lexical", "operation":op, "matches":result, "limitReached":len(result)==250,
            "note":"One file only. Matches are approximate, without type resolution."}


METHODS = {
    "hover":"textDocument/hover", "definition":"textDocument/definition",
    "references":"textDocument/references", "symbols":"textDocument/documentSymbol",
    "implementation":"textDocument/implementation", "typeDefinition":"textDocument/typeDefinition",
    "highlights":"textDocument/documentHighlight", "signatureHelp":"textDocument/signatureHelp",
    "workspaceSymbols":"workspace/symbol", "diagnostics":"textDocument/diagnostic"
}
OPERATIONS = ["outline","occurrences",*METHODS]
MAX_FRAME = 16 * 1024 * 1024
INDEX_HINTS = {
    "rust-analyzer":"Check that Cargo.toml or rust-project.json includes this source.",
    "kotlin-lsp":"Check the Kotlin module's source roots and project import.",
    "sourcekit-lsp":"Check the Swift SDK, build settings and project index.",
    "ruby-lsp":"Check Bundler, project dependencies and the receiver type.",
    "csharp-ls":"Check the .csproj and project restore.",
}


def same_uri(a, b):
    if not isinstance(a,str) or not isinstance(b,str) or not a or not b:
        return False
    if a == b:
        return True
    left, right = urlsplit(a), urlsplit(b)
    if left.scheme != "file" or right.scheme != "file" or left.netloc or right.netloc:
        return False
    return Path(unquote(left.path)) == Path(unquote(right.path))


def distinct_references(items):
    """Some language servers report the same file with both C: and C%3A URIs."""
    if not isinstance(items, list):
        return items
    seen = set()
    result = []
    for location in items:
        try:
            uri = location["uri"]
            parts = urlsplit(uri)
            path = (Path(unquote(parts.path)) if parts.scheme == "file" and not parts.netloc
                    and not parts.query and not parts.fragment else uri)
            span = location["range"]
            key = (path, span["start"]["line"], span["start"]["character"],
                   span["end"]["line"], span["end"]["character"])
            if key in seen:
                continue
            seen.add(key)
        except (KeyError, TypeError, ValueError, AttributeError):
            pass
        result.append(location)
    return result


def typescript_path():
    exe = find_program("typescript-language-server")
    if exe:
        for parent in (exe.parent.parent, exe.parent / "node_modules", exe.resolve().parent.parent.parent):
            candidate = parent / "typescript/lib/tsserver.js"
            if candidate.is_file():
                return str(candidate)
    return ""


def read_frame(stream):
    length = None
    for _ in range(32):
        row = stream.readline(4097)
        if not row:
            raise EOFError
        if row in (b"\n", b"\r\n"):
            break
        if len(row) > 4096:
            raise ValueError("Header too long")
        key, _, val = row.partition(b":")
        if key.strip().lower() == b"content-length":
            if length is not None:
                raise ValueError("Duplicate LSP content length")
            length = int(val)
    else:
        raise ValueError("Invalid LSP framing")
    if length is None or not 1 <= length <= MAX_FRAME:
        raise ValueError("Invalid LSP message length")
    data = bytearray()
    while len(data) < length:
        block = stream.read(length-len(data))
        if not block:
            raise EOFError
        data.extend(block)
    msg = json.loads(data.decode("utf-8"))
    if not isinstance(msg, dict):
        raise ValueError("Expected LSP object")
    return msg


def clean_env():
    # Keep compiler and toolchain paths, with no inherited application session tokens.
    allowed = {"PATH","PATHEXT","HOME","USERPROFILE","APPDATA","LOCALAPPDATA","SYSTEMROOT",
               "WINDIR","COMSPEC","TEMP","TMP","TMPDIR","SYSTEMDRIVE","PROGRAMFILES",
               "PROGRAMFILES(X86)","PROGRAMW6432","PROGRAMDATA","LANG","LC_ALL",
               "JAVA_HOME","GOROOT","GOPATH","CARGO_HOME","RUSTUP_HOME","DOTNET_ROOT",
               "VIRTUAL_ENV","CONDA_PREFIX","HOMEDRIVE","HOMEPATH","USERNAME","USER",
               "XDG_CONFIG_HOME","XDG_CACHE_HOME","XDG_DATA_HOME","SHELL","GEM_HOME","GEM_PATH",
               "SWIFT_TOOLCHAIN","DEVELOPER_DIR","NUMBER_OF_PROCESSORS","PROCESSOR_ARCHITECTURE"}
    out = {k:v for k,v in os.environ.items() if k.upper() in allowed}
    out.update(DOTNET_CLI_TELEMETRY_OPTOUT="1", DOTNET_NOLOGO="1",
               DOTNET_GENERATE_ASPNET_CERTIFICATE="false")
    return out


def track_children(proc):
    """Keep descendants of Windows launchers tied to this adapter's lifetime."""
    if os.name != "nt" or not hasattr(proc, "_handle"):
        return None
    import ctypes as c

    class Basic(c.Structure):
        _fields_ = [("times", c.c_longlong*2), ("flags", c.c_uint32),
                    ("workingSet", c.c_size_t*2), ("processes", c.c_uint32),
                    ("affinity", c.c_size_t), ("classes", c.c_uint32*2)]

    class Extended(c.Structure):
        _fields_ = [("basic", Basic), ("io", c.c_ulonglong*6), ("memory", c.c_size_t*4)]

    kernel = c.WinDLL("kernel32")
    kernel.CreateJobObjectW.restype = c.c_void_p
    handle = c.c_void_p(kernel.CreateJobObjectW(None, None))
    if not handle:
        return None
    limits = Extended()
    limits.basic.flags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    if (kernel.SetInformationJobObject(handle, 9, c.byref(limits), c.sizeof(limits))
            and kernel.AssignProcessToJobObject(handle, c.c_void_p(int(proc._handle)))):
        return lambda: kernel.CloseHandle(handle)
    # The host may already use a non-nestable job. Retain normal LSP shutdown.
    kernel.CloseHandle(handle)
    return None


class LanguageClient:
    """One lazy server per current project. No file writes, workspace edits or executeCommand."""
    def __init__(self, cfg, root):
        self.cfg, self.root = cfg, root
        self.proc = None
        self.release_job = None
        self.folder = {"uri":root.as_uri(), "name":root.name}
        self.frames = queue.Queue(maxsize=128)
        self.closed = threading.Event()
        self.id = 0
        self.uri = self.text = self.diagnostics = None
        self.version = 0
        self.caps = {}
        self.opened_at = None

    def reader(self):
        try:
            while not self.closed.is_set():
                msg = read_frame(self.proc.stdout)
                self.frames.put(msg, timeout=1)
        except (OSError, EOFError, ValueError, RecursionError, queue.Full):
            if not self.closed.is_set():
                try:
                    self.frames.put(None, timeout=1)
                except queue.Full:
                    pass

    def send(self, msg):
        body = json.dumps({"jsonrpc":"2.0", **msg}, ensure_ascii=False, separators=(",",":")).encode()
        if len(body) > MAX_FRAME:
            raise Problem("Message exceeds the LSP size limit.")
        self.proc.stdin.write(("Content-Length: %s\r\n\r\n" % len(body)).encode() + body)
        self.proc.stdin.flush()

    def notify(self, method, params):
        self.send({"method":method, "params":params})

    def receive(self, deadline):
        try:
            msg = self.frames.get(timeout=max(0,deadline-time.monotonic()))
        except queue.Empty:
            raise Problem("The language server did not respond within the time limit.") from None
        if msg is None:
            if (self.cfg["command"] == "ruby-lsp" and (self.root/"Gemfile").is_file()
                    and not (self.root/"Gemfile.lock").is_file()):
                raise Problem("Ruby LSP stopped. Gemfile.lock is missing. Check Bundler and the "
                              "project dependencies in a trusted environment before retrying.")
            if self.cfg["command"] == "jdtls":
                raise Problem("Java LSP stopped. Check JAVA_HOME, the JDK version required by "
                              "jdtls and the project's build configuration.")
            raise Problem("Language server stopped or returned invalid LSP data. Check its runtime and project setup.")
        method = msg.get("method")
        if not method:
            return msg
        params = msg.get("params") or {}
        if not isinstance(params,dict):
            params = {}
        if method == "textDocument/publishDiagnostics":
            if same_uri(params.get("uri"), self.uri) and params.get("version") in {None, self.version}:
                self.diagnostics = params.get("diagnostics", [])
        if "id" in msg:
            reply = {"id":msg["id"], "result":None}
            if method == "workspace/configuration":
                reply["result"] = [{} for _ in params.get("items", [])]
            elif method == "workspace/workspaceFolders":
                reply["result"] = [self.folder]
            elif method == "workspace/applyEdit":
                reply["result"] = {"applied":False,"failureReason":"Inspection only"}
            elif method not in {"window/workDoneProgress/create","client/registerCapability",
                                "client/unregisterCapability","window/showMessageRequest",
                                "workspace/diagnostic/refresh","workspace/semanticTokens/refresh",
                                "workspace/inlayHint/refresh","workspace/codeLens/refresh"}:
                reply = {"id":msg["id"], "error":{"code":-32601, "message":"Unsupported client request"}}
            self.send(reply)
        return {}

    def request(self, method, params, timeout=24):
        self.id += 1
        self.send({"method":method,"params":params,"id":self.id})
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            reply = self.receive(deadline)
            if reply.get("id") != self.id:
                continue
            if reply.get("error"):
                message = str(reply["error"].get("message","unsupported operation"))[:500]
                if self.cfg["command"] == "sourcekit-lsp" and "standard library" in message.lower():
                    message += " " + INDEX_HINTS["sourcekit-lsp"]
                raise Problem("Language server error for %s: %s" % (method, message))
            return reply.get("result")
        raise Problem("Language server request timed out.")

    def start(self):
        argv = command_line(self.cfg)
        if not argv:
            raise Problem("Missing " + self.cfg["command"] +
                          " on PATH. Install this server separately or use outline / occurrences.")
        if any(Path(arg).is_absolute() and Path(arg).resolve().is_relative_to(self.root) for arg in argv):
            raise Problem("Use an interpreter and a language server installed outside the project.")
        self.proc = subprocess.Popen(argv, cwd=self.root, env=clean_env(), stdin=subprocess.PIPE,
                                     stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                     creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
        self.release_job = track_children(self.proc)
        self.worker = threading.Thread(target=self.reader,daemon=True)
        self.worker.start()
        params = {
            "processId":os.getpid(), "rootUri":self.folder["uri"], "rootPath":str(self.root),
            "workspaceFolders":[self.folder], "clientInfo":{"name":"Claude-Codex reader","version":"2"},
            "capabilities":{
                "general":{"positionEncodings":["utf-16"]},
                "workspace":{"configuration":True, "workspaceFolders":True, "applyEdit":False},
                "textDocument":{"hover":{"contentFormat":["markdown","plaintext"]},
                    "synchronization":{"dynamicRegistration":False},
                    "publishDiagnostics":{"versionSupport":True},
                    "diagnostic":{"dynamicRegistration":False},
                    "documentSymbol":{"hierarchicalDocumentSymbolSupport":True}}}}
        if self.cfg["command"] == "typescript-language-server" and (tsserver := typescript_path()):
            params["initializationOptions"] = {"tsserver":{"path":tsserver}}
        info = self.request("initialize", params, self.cfg.get("startupSeconds",30)) or {}
        self.caps = info.get("capabilities") or {}
        if self.caps.get("positionEncoding","utf-16") != "utf-16":
            raise Problem("Server does not support UTF-16 LSP coordinates.")
        self.notify("initialized", {})

    def sync(self, file, text, language):
        uri = file.as_uri()
        if self.uri == uri and self.text == text:
            return
        if self.uri:
            self.notify("textDocument/didClose", {"textDocument":{"uri":self.uri}})
        self.uri, self.text, self.diagnostics = uri, text, None
        self.version += 1
        if self.opened_at is None:
            self.opened_at = time.monotonic()
        self.notify("textDocument/didOpen", {"textDocument":{
            "uri":uri,"languageId":language,"version":self.version,"text":text}})

    def navigation(self, op, params):
        """Tolerate an index being built just after the project is opened."""
        command = self.cfg["command"]
        method = METHODS[op]
        result = self.request(method, params)
        if op == "references":
            result = distinct_references(result)
        hint = INDEX_HINTS.get(command)
        def partial(value):
            return (command == "kotlin-lsp" and op == "references"
                    and isinstance(value, list) and len(value) == 1)
        if hint and self.opened_at is not None:
            cutoff = min(self.opened_at + 20, time.monotonic() + 10)
            for delay in (.5, 1.5, 2.4, 3.0):
                if (result and not partial(result)) or time.monotonic() + delay >= cutoff:
                    break
                time.sleep(delay)
                try:
                    more = self.request(method, params, timeout=max(.1, cutoff-time.monotonic()))
                except Problem:
                    if not result:
                        raise
                    break
                if more:
                    result = distinct_references(more) if op == "references" else more
        if not result or partial(result):
            note = ("Only one location returned." if result else "No result returned.")
            note += " The project may still be indexing. Verify setup before drawing conclusions."
            return result, note + (" " + hint if hint else "")
        return result, None

    def inspect(self, op, file, language, text, options):
        note = None
        params = {"textDocument":{"uri":file.as_uri()}}
        if op == "workspaceSymbols":
            query = options.get("query")
            if not isinstance(query,str) or not query or len(query)>180:
                raise Problem("Provide a short symbol name in query.")
            params = {"query":query}
        elif op not in ("symbols","diagnostics"):
            params["position"] = position(text,options.get("line"),options.get("column"))
            if op == "references":
                params["context"] = {"includeDeclaration":True}
        self.sync(file,text,language)
        if op == "diagnostics" and self.caps.get("diagnosticProvider") in (False,None):
            # Push diagnostics may arrive in several waves. Wait briefly for the last batch.
            deadline = time.monotonic() + 16
            quiet = None
            while time.monotonic() < deadline:
                if self.diagnostics is not None and quiet is None:
                    quiet = time.monotonic() + .6
                before = self.diagnostics
                try:
                    self.receive(min(quiet or deadline,deadline))
                except Problem:
                    if quiet and time.monotonic() >= quiet:
                        break
                    if time.monotonic() >= deadline:
                        break
                    raise
                if before is not self.diagnostics:
                    quiet = None
            if self.diagnostics is None:
                raise Problem("Server has not published diagnostics. No result is available.")
            result = self.diagnostics
        elif op in ("hover", "definition", "references"):
            result, note = self.navigation(op, params)
        else:
            result = self.request(METHODS[op], params)
            # Roslyn can answer null before its initial project load has finished.
            if self.cfg["command"] == "csharp-ls" and op == "symbols" and result is None:
                cutoff = time.monotonic() + 30
                for delay in (.8, 1.6, 3.2, 4):
                    if time.monotonic() + delay >= cutoff:
                        break
                    time.sleep(delay)
                    result = self.request(METHODS[op], params, timeout=max(.1, cutoff-time.monotonic()))
                    if result is not None:
                        break
                if result is None:
                    raise Problem("No C# symbols available yet. Check the .csproj and project restore.")
        return {"mode":"lsp", "server":self.cfg["command"], "operation":op, **({"note":note} if note else {}),
                "coordinates":"LSP ranges use zero-based lines and UTF-16 offsets.", "result":result}

    def stop(self):
        if not self.proc:
            return
        proc = self.proc
        if proc.poll() is None:
            try:
                self.request("shutdown", None, 2)
            except (Problem, OSError, ValueError, AttributeError, subprocess.TimeoutExpired):
                pass
            with contextlib.suppress(Problem, OSError, ValueError):
                self.notify("exit", None)
            # Wrapper processes can leave a JVM using the project if terminated early.
            with contextlib.suppress(OSError):
                proc.stdin.close()
            try:
                proc.wait(timeout=8 if self.cfg["command"] in ("jdtls","kotlin-lsp") else 3)
            except subprocess.TimeoutExpired:
                proc.terminate()
                try:
                    proc.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=2)
        if self.release_job:
            self.release_job()
            self.release_job = None
        self.closed.set()
        with contextlib.suppress(OSError):
            proc.stdin.close()
        self.worker.join(timeout=1.5)
        if not self.worker.is_alive():
            proc.stdout.close()


def tools():
    props = {"operation":{"type":"string","enum":OPERATIONS},
             "file":{"type":"string","description":"UTF-8 source file relative to project"},
             "project":{"type":"string","description":"Absolute directory of a trusted local project"},
             "line":{"type":"integer","minimum":1,"description":"1-based line"},
             "column":{"type":"integer","minimum":1,"description":"1-based Unicode column"},
             "query":{"type":"string","maxLength":180}}
    return [
        {"name":"status","description":"Check the language server on PATH without starting it.",
         "inputSchema":{"type":"object","properties":{},"additionalProperties":False},
         "annotations":{"readOnlyHint":True,"openWorldHint":False}},
        {"name":"inspect_code",
         "description":"Inspect one trusted project. outline and occurrences (literal query) are local. "
                       "Other operations launch the configured language server. Use 1-based line and column "
                       "for symbol positions. workspaceSymbols needs query. LSP response ranges start at 0.",
         "inputSchema":{"type":"object","properties":props,"additionalProperties":False,
                        "required":["project","file","operation"]},
         "annotations":{"destructiveHint":False,"openWorldHint":True}}]


class Adapter:
    def __init__(self, cfg):
        self.cfg, self.client = cfg, None

    def close(self):
        old, self.client = self.client, None
        if old is not None:
            old.stop()

    def call(self, name, options):
        if not isinstance(options,dict):
            raise Problem("Please provide an arguments object.")
        if name == "status":
            return {"server":self.cfg["command"], "onPath":bool(command_line(self.cfg)),
                    "extensions":self.cfg["extensionToLanguage"], "local":["outline","occurrences"],
                    "needsServer":list(METHODS), "started":bool(self.client and self.client.proc.poll() is None)}
        if name != "inspect_code":
            raise Problem("Unknown tool.")
        op = options.get("operation")
        if op not in OPERATIONS:
            raise Problem("Unsupported operation.")
        root,file,language,text = open_source(options,self.cfg)
        if op in ("outline","occurrences"):
            return local_search(op,text,language,options.get("query"))
        try:
            if not self.client or self.client.root != root or self.client.proc.poll() is not None:
                self.close()
                self.client = LanguageClient(self.cfg,root)
                self.client.start()
            return self.client.inspect(op,file,language,text,options)
        except Exception:
            self.close()
            raise

    def rpc(self, method, params):
        if method == "initialize":
            version = params.get("protocolVersion")
            if version not in {"2024-11-05","2025-03-26","2025-06-18","2025-11-25"}:
                version = "2025-11-25"
            return {"protocolVersion":version,"capabilities":{"tools":{}},
                    "serverInfo":{"name":"language-inspector","version":"2.0.0"}}
        if method == "ping":
            return {}
        if method == "tools/list":
            return {"tools":tools()}
        if method in {"prompts/list","resources/list","resources/templates/list"}:
            return {("resourceTemplates" if method == "resources/templates/list" else method.split("/")[0]):[]}
        if method == "tools/call":
            try:
                reply = self.call(params.get("name"),params.get("arguments",{}))
                raw = json.dumps(reply, ensure_ascii=True,separators=(",",":"))
                if len(raw) > MAX_REPLY:
                    raw = json.dumps({"truncated":True, "preview":raw[:MAX_REPLY]})
                return {"content":[{"type":"text","text":raw}],"isError":False}
            except (Problem,OSError,ValueError,TypeError,KeyError,RecursionError,subprocess.SubprocessError) as err:
                return {"content":[{"type":"text","text":str(err)[:750]}],"isError":True}
        return None


def main():
    cfg = json.loads(Path(__file__).with_name("server.json").read_text(encoding="utf-8"))
    adapter = Adapter(cfg)
    try:
        if sys.argv[1:] == ["--local"]:
            data = json.loads(sys.stdin.buffer.readline(65536))
            if not isinstance(data,dict) or data.get("operation") not in {"outline","occurrences"}:
                raise Problem("Use outline or occurrences in local mode.")
            print(json.dumps(adapter.call("inspect_code", data)))
            return
        while True:
            line = sys.stdin.buffer.readline(1024*1024)
            if not line:
                break
            if len(line) >= 1024*1024:
                break
            response = {"jsonrpc":"2.0","id":None}
            try:
                msg = json.loads(line.decode("utf-8"))
                if not isinstance(msg,dict) or not isinstance(msg.get("method"),str):
                    continue
                if "id" not in msg:
                    continue
                response["id"] = msg["id"]
                params = msg.get("params", {})
                if not isinstance(params,dict):
                    raise Problem("Invalid request parameters.")
                result = adapter.rpc(msg["method"],params)
                if result is None:
                    response["error"] = {"code":-32601,"message":"Unsupported method"}
                else:
                    response["result"] = result
            except (ValueError,RecursionError):
                response["error"] = {"code":-32700,"message":"Invalid JSON"}
            except Exception:
                response["error"] = {"code":-32603,"message":"Failed to process request"}
            print(json.dumps(response,separators=(",",":")), flush=True)
    finally:
        adapter.close()


if __name__ == "__main__":
    try:
        main()
    except (Problem,ValueError,OSError) as exc:
        sys.exit(str(exc)[:500])
