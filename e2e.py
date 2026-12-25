#!/usr/bin/env python3
"""End-to-end check of ./vein against a fake Claude server, in a real terminal session. Costs nothing."""
import fcntl, json, os, pty, re, select, shutil, signal, stat, struct, subprocess, tempfile, termios, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

VEIN = os.path.join(os.path.dirname(os.path.abspath(__file__)), "vein")
script, seen = [], []
signal.alarm(60)  # a hang is a failure

def text(s): return {"type": "text", "text": s}
def call(name, **inp): return {"type": "tool_use", "id": f"t{time.time_ns()}", "name": name, "input": inp}

class Fake(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["content-length"])))
        seen.append((dict(self.headers), body))
        reply = script.pop(0) if script else [text("SCRIPT EMPTY")]
        if isinstance(reply, int):
            self.send_response(reply); self.end_headers()
            self.wfile.write(json.dumps({"type": "error", "error": {"type": "x", "message": f"fake {reply}"}}).encode()); return
        self.send_response(200); self.send_header("content-type", "text/event-stream"); self.end_headers()
        def ev(d): self.wfile.write(f"event: {d['type']}\ndata: {json.dumps(d)}\n\n".encode()); self.wfile.flush()
        try:
            ev({"type": "message_start", "message": {"usage": {"input_tokens": 10}}})
            stop = "end_turn"
            for i, b in enumerate(reply):
                if b == "hang": time.sleep(8); return
                if isinstance(b, str): stop = b; continue
                if b["type"] == "tool_use":
                    stop = "tool_use"
                    ev({"type": "content_block_start", "index": i, "content_block": {**b, "input": {}}})
                    ev({"type": "content_block_delta", "index": i, "delta": {"type": "input_json_delta", "partial_json": json.dumps(b["input"])}})
                else:
                    ev({"type": "content_block_start", "index": i, "content_block": {"type": "text", "text": ""}})
                    ev({"type": "content_block_delta", "index": i, "delta": {"type": "text_delta", "text": b["text"]}})
                ev({"type": "content_block_stop", "index": i})
            ev({"type": "message_delta", "delta": {"stop_reason": stop}, "usage": {"output_tokens": 5}})
            ev({"type": "message_stop"})
        except (BrokenPipeError, ConnectionResetError): pass

server = ThreadingHTTPServer(("127.0.0.1", 0), Fake)
threading.Thread(target=server.serve_forever, daemon=True).start()
top = os.path.realpath(tempfile.mkdtemp(prefix="vein-e2e-"))
home, work = f"{top}/home", f"{top}/work"
os.makedirs(home); os.makedirs(work)
env = {**os.environ, "HOME": home, "ANTHROPIC_API_KEY": "test-key", "ANTHROPIC_BASE_URL": f"http://127.0.0.1:{server.server_port}", "TERM": "xterm-256color"}

def once(*args, stdin=""):
    return subprocess.run([VEIN, *args], input=stdin, capture_output=True, text=True, cwd=work, env=env, timeout=30)

class Tty:
    def __init__(self, *args):
        self.out, self.mark = "", 0
        self.pid, self.fd = pty.fork()
        if self.pid == 0:
            os.chdir(work); os.execve(VEIN, [VEIN, *args], env)
        fcntl.ioctl(self.fd, termios.TIOCSWINSZ, struct.pack("HHHH", 30, 80, 0, 0))
    def wait(self, want, secs=8):
        end = time.time() + secs
        while want not in self.out[self.mark:]:
            if time.time() > end: raise AssertionError(f"no {want!r} in {self.out[self.mark:]!r}")
            if select.select([self.fd], [], [], 0.05)[0]:
                try: self.out += os.read(self.fd, 65536).decode(errors="replace")
                except OSError: raise AssertionError(f"exited before {want!r}: {self.out[self.mark:]!r}")
        at = self.out.index(want, self.mark) + len(want)
        got, self.mark = self.out[self.mark:at], at
        return got
    def send(self, s): os.write(self.fd, s.encode())
    def ready(self): self.wait("\x1b[?2004h"); self.wait("›\x1b[0m "); time.sleep(0.05)
    def quit(self):
        self.send("/quit\r"); return self.exit()
    def exit(self):
        try:
            while os.read(self.fd, 65536): pass
        except OSError: pass
        return os.waitpid(self.pid, 0)[1]

def results(i=-1): return [b for b in seen[i][1]["messages"][-1]["content"] if isinstance(b, dict) and b["type"] == "tool_result"]
def test(f):
    script.clear(); seen.clear()
    t = time.time(); f(); print(f"ok   {f.__name__.replace('_', ' ')}  ({time.time() - t:.1f}s)")

def a_task_reads_edits_and_answers():
    open(f"{work}/AGENTS.md", "w").write("Always say please.")
    open(f"{work}/run.sh", "w").write("echo one\n"); os.chmod(f"{work}/run.sh", 0o755)
    os.symlink("run.sh", f"{work}/link.sh")
    script[:] = [[call("read", path="run.sh")], [call("edit", path="link.sh", old_text="one", new_text="two")], [call("write", path="new/a.txt", content="hi\n")], [call("bash", command="./run.sh; cat")], [text("All done.")]]
    r = once("--yes", "do", "it", stdin="extra words")
    assert r.returncode == 0 and r.stdout == "All done.\n", r
    assert seen[0][0]["x-api-key"] == "test-key" and seen[0][1]["messages"][0]["content"] == "do it\n\nextra words"
    assert "Always say please." in seen[0][1]["system"]
    assert results(1)[0]["content"] == "1\techo one\n2\t\n"
    assert results(4)[0]["content"] == "two\n", results(4)
    assert os.path.islink(f"{work}/link.sh") and stat.S_IMODE(os.stat(f"{work}/run.sh").st_mode) == 0o755
    assert stat.S_IMODE(os.stat(f"{work}/new/a.txt").st_mode) == 0o644

def without_yes_nothing_is_changed():
    script[:] = [[call("bash", command="touch bad"), call("write", path="bad2", content="x"), call("read", path="/etc/hosts"), call("read", path="run.sh")], [text("ok")]]
    once("go")
    assert [x["is_error"] for x in results()] == [True, True, True, False] and not os.path.exists(f"{work}/bad") and not os.path.exists(f"{work}/bad2")

def approvals_in_a_chat():
    t = Tty(); t.ready()
    os.symlink("/etc", f"{work}/etc")
    script[:] = [[call("bash", command="touch no\x1b[2Kx")], [call("bash", command="touch yes")], [call("bash", command="touch yes2")], [call("read", path="etc/hosts")], [call("write", path="../out.txt", content="x")], [text("finished")]]
    t.send("hello\r")
    shown = t.wait("[a]lways bash"); assert "touch no[2Kx" in shown, shown
    t.send("n"); t.wait("touch yes"); t.wait("allow?"); t.send("a"); t.wait("touch yes2")
    t.wait("outside"); t.send("y"); t.wait("outside"); t.send("n"); t.wait("finished"); t.ready()
    assert not any(f.startswith("no") for f in os.listdir(work)) and os.path.exists(f"{work}/yes2") and not os.path.exists(f"{top}/out.txt")
    assert t.quit() == 0

def ctrl_c_stops_a_reply_and_a_command():
    t = Tty("--yes"); t.ready()
    script[:] = [[text("partial"), "hang"], [call("bash", command="sleep 47 & sleep 47"), call("bash", command="touch never")], [text("still here")]]
    t.send("one\r"); t.wait("partial"); time.sleep(0.2); t.send("\x03"); t.wait("stopped", 3); t.ready()
    t.send("two\r"); t.wait("sleep 47"); time.sleep(0.4); t.send("\x03"); t.wait("stopped", 3); t.ready()
    assert subprocess.run(["pgrep", "-f", "sleep 47"], capture_output=True).returncode == 1 and not os.path.exists(f"{work}/never")
    t.send("three\r"); t.wait("still here"); t.ready()
    roles = [m["role"] for m in seen[-1][1]["messages"]]
    assert roles == ["user", "user", "assistant", "user", "user"] and len(seen[-1][1]["messages"][3]["content"]) == 2, seen[-1][1]["messages"]
    assert t.quit() == 0

def continue_picks_up_where_it_left_off():
    before = seen_last
    script[:] = [[text("resumed")]]
    r = once("-c", "four"); assert r.stdout == "resumed\n", r
    now = seen[-1][1]
    assert now["system"] == before["system"] and now["messages"][:len(before["messages"])] == before["messages"] and now["messages"][-1]["content"] == "four"
    for d, _, fs in os.walk(f"{home}/.vein"):
        for f in fs: assert stat.S_IMODE(os.stat(f"{d}/{f}").st_mode) == 0o600

def failures_are_retried_or_explained():
    script[:] = [529, [text("worked")]]
    r = once("go"); assert r.stdout == "worked\n" and "trying again" in r.stderr, r
    script[:] = [401]
    r = once("go"); assert r.returncode == 1 and "fake 401" in r.stderr and "test-key" not in r.stdout + r.stderr, r
    script[:] = [[text("half"), "max_tokens"]]
    r = once("go"); assert r.returncode == 1 and "stopped early" in r.stderr, r
    script[:] = [["refusal"]]
    r = once("go"); assert r.returncode == 1 and "declined" in r.stderr, r

def big_and_awkward_text_survives():
    big = "é\"\\\n\t$x`" * 300_000
    script[:] = [[text("got it")]]
    r = once(stdin=big); assert r.stdout == "got it\n", r.stderr[:300]
    assert seen[-1][1]["messages"][0]["content"] == big.strip()

def the_key_stays_out_of_the_process_list():
    script[:] = [["hang"]]
    p = subprocess.Popen([VEIN, "go"], cwd=work, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    while not seen: time.sleep(0.02)
    ps = subprocess.run(["ps", "-axo", "args"], capture_output=True, text=True).stdout
    assert "vein-status" in ps and "test-key" not in ps
    p.send_signal(signal.SIGINT); assert p.wait(5) == 1

def an_input_pipe_nobody_closes_is_not_waited_for():
    script[:] = [[text("fine")]]
    r, w = os.pipe()
    p = subprocess.run([VEIN, "go"], cwd=work, env=env, stdin=r, capture_output=True, text=True, timeout=6)
    os.close(r); os.close(w); assert p.stdout == "fine\n", p

def paste_and_editing():
    t = Tty(); t.ready()
    script[:] = [[text("one")], [text("two")]]
    t.send("\x1b[200~line 1\rline 2 " + "w" * 1500 + "\x1b[201~"); time.sleep(0.2); t.send("!\r"); t.wait("one"); t.ready()
    assert seen[-1][1]["messages"][-1]["content"] == "line 1\nline 2 " + "w" * 1500 + "!"
    t.send("\x1b[A"); time.sleep(0.1); t.send("\x15héllo\r"); t.wait("two"); t.ready()
    assert seen[-1][1]["messages"][-1]["content"] == "héllo"
    t.send("\x03"); assert t.exit() == 0

try:
    test(a_task_reads_edits_and_answers); test(without_yes_nothing_is_changed); test(approvals_in_a_chat)
    test(ctrl_c_stops_a_reply_and_a_command); seen_last = seen[-1][1]; seen_last["messages"].append({"role": "assistant", "content": [text("still here")]})
    for f in (continue_picks_up_where_it_left_off, failures_are_retried_or_explained, big_and_awkward_text_survives, the_key_stays_out_of_the_process_list, an_input_pipe_nobody_closes_is_not_waited_for, paste_and_editing): test(f)
    print("all passed")
finally:
    shutil.rmtree(top)
