"""Independent tool-using sessions sharing one loopback llama.cpp server."""
import http.client
import json
from pathlib import Path
import secrets
import socket
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager

if __package__:
    from .vm_overlap import FRESH_COUNT, run_agent, verify_agent
else:
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from vm_overlap import FRESH_COUNT, run_agent

MODEL = "Qwen3-4B"
COUNT = FRESH_COUNT


def request(port, secret, body=None, *, timeout=240):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
    try:
        conn.request("GET" if body is None else "POST",
                     "/v1/models" if body is None else "/v1/chat/completions",
                     None if body is None else json.dumps(body).encode(),
                     {"Authorization": "Bearer " + secret, "Content-Type": "application/json"})
        response = conn.getresponse()
        if response.status == 503:
            raise ConnectionError("loading")
        if response.status != 200:
            raise RuntimeError("inference failed")
        return json.loads(response.read(65536))
    finally:
        conn.close()


@contextmanager
def server(root, slots=COUNT, threads=24, *, context=4096):
    binary = root / "llama-b8033"
    gomp = root / "gomp/usr/lib/x86_64-linux-gnu"
    secret = secrets.token_hex(32)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    with subprocess.Popen([
        str(binary / "llama-server"), "-m", str(root / "reviewer.gguf"),
        "--offline", "--no-webui", "--log-disable", "--no-warmup",
        "--host", "127.0.0.1", "--port", str(port), "--alias", MODEL,
        "--threads", str(threads), "--threads-batch", str(threads),
        "--parallel", str(slots), "--cont-batching", "--ctx-size", str(context * slots),
        "--poll", "0", "--cache-ram", "0", "--no-repack", "--threads-http", str(slots+2)],
        env={"LD_LIBRARY_PATH": f"{binary}:{gomp}", "LLAMA_API_KEY": secret,
             "HOME": str(root)}, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    ) as proc:
        try:
            until = time.monotonic() + 150
            while proc.poll() is None and time.monotonic() < until:
                try:
                    models = request(port, secret)["data"]
                except ConnectionError:
                    time.sleep(.25)
                    continue
                if any(m["id"] == MODEL for m in models):
                    yield port, secret
                    return
            raise RuntimeError("model unavailable")
        finally:
            proc.kill()


def session(index, api, rows, lock):
    history = []
    with lock:
        rows[index] = [index, time.time(), 0, None, None]

    def ask(prompt):
        allowed = json.loads(prompt.rsplit("Allowed N: ", 1)[1])
        # Constrain the model to an unused tool action. No executable text.
        actions = [json.dumps(json.dumps({"action": n}, separators=(",", ":"))) for n in allowed]
        history.append(dict(role="user", content=prompt))
        answer = request(*api, dict(model=MODEL, messages=history, max_tokens=24,
                                    seed=1000 * index + len(history), temperature=.55,
                                    grammar="root ::= " + " | ".join(actions)))
        text = answer["choices"][0]["message"]["content"]
        history.append(dict(role="assistant", content=text))
        with lock:
            rows[index][2] += 1
        return text

    try:
        report = run_agent(index, ask)
    except (ValueError, KeyError, RuntimeError, OSError, http.client.HTTPException,
            TypeError, IndexError, OverflowError):
        report = None
    with lock:
        rows[index][3:] = [time.time(), report is not None]
    return report


def emit(label, data):
    print(label + "=" + json.dumps(data, separators=(",", ":")), flush=True)


def batch(api, runner=session):
    rows, lock = {}, threading.Lock()
    with ThreadPoolExecutor(max_workers=COUNT) as pool:
        jobs = [pool.submit(runner, i, api, rows, lock) for i in range(COUNT)]
        while True:
            done = all(f.done() for f in jobs)
            with lock:
                emit("LAB_SESSIONS", dict(at=time.time(), rows=list(rows.values())))
            if done:
                break
            time.sleep(4)
        results = [f.result() for f in jobs]
    return dict(status="found" if all(results) else "inconclusive", reports=results)


def verify(result):
    reports = result.get("reports")
    return (result.get("status") == "found" and isinstance(reports, list)
            and len(reports) == COUNT and all(verify_agent(i, r) for i, r in enumerate(reports)))


if __name__ == "__main__":
    started = time.monotonic()
    with server(Path(".tools/reviewer").resolve()) as endpoint:
        result = batch(endpoint)
    emit("LAB_RESULT", dict(result, seconds=round(time.monotonic() - started, 3)))
