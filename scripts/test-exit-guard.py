"""Local relay integration test. Fake curl changes the IP while the proxy stays up."""
import os, socket, socketserver, subprocess, tempfile, threading, time
from pathlib import Path

class Tunnel(socketserver.BaseRequestHandler):
    def handle(self):
        if not self.request.recv(4096):
            return
        self.request.sendall(b'HTTP/1.1 200 OK\r\n\r\n')
        while data := self.request.recv(4096):
            self.request.sendall(data)

def wait_for(condition, seconds=5):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if condition():
            return
        time.sleep(.1)
    raise AssertionError('timed out')

def connect():
    s = socket.create_connection(('127.0.0.1', port), timeout=2)
    try:
        s.sendall(b'CONNECT api.anthropic.com:443 HTTP/1.1\r\nHost: api.anthropic.com\r\n\r\n')
        if b'200' in s.recv(4096):
            return s
    except (ConnectionResetError, BrokenPipeError):
        pass
    s.close()
    return None

with tempfile.TemporaryDirectory() as tmp, socketserver.ThreadingTCPServer(('127.0.0.1', 0), Tunnel) as proxy:
    root = Path(tmp)
    threading.Thread(target=proxy.serve_forever, daemon=True).start()
    url = 'http://127.0.0.1:%d' % proxy.server_address[1]
    with socket.socket() as free:
        free.bind(('127.0.0.1', 0))
        port = free.getsockname()[1]
    env = root/'envs'/'test'
    env.mkdir(parents=True)
    (root/'current').write_text('test')
    (env/'proxy').write_text(url)
    (env/'exit_ip').write_text('192.0.2.1')
    actual = root/'actual'
    actual.write_text('192.0.2.2')
    curl = root/'curl'
    curl.write_text("""#!/bin/sh
[ "$4" = "$URL" ] && [ "$9" = https://api.anthropic.com/cdn-cgi/trace ] || exit 2
echo h=api.anthropic.com
printf 'ip='
cat "$ACTUAL"
""")
    curl.chmod(0o700)
    relay = Path(__file__).resolve().parents[1]/'src'/'relay.js'
    pid = root/'relay.pid'
    proc = subprocess.Popen(['node', relay, str(port), url, pid],
        env=dict(os.environ, PATH=tmp+':'+os.environ['PATH'], URL=url, ACTUAL=str(actual)))
    try:
        wait_for(pid.exists)
        assert connect() is None
        actual.write_text('192.0.2.1')
        def opened():
            global stream
            stream = connect()
            return stream is not None
        wait_for(opened, 22)
        with stream:
            stream.sendall(b'ok')
            assert stream.recv(2) == b'ok'
            time.sleep(16)
            stream.sendall(b'stable')
            assert stream.recv(6) == b'stable'
            actual.write_text('192.0.2.2')
            stream.settimeout(22)
            assert stream.recv(2) == b''
        assert connect() is None
        (env/'exit_ip').write_text('192.0.2.2')
        wait_for(opened)
        with stream:
            actual.unlink()
            stream.settimeout(22)
            assert stream.recv(2) == b''
        assert connect() is None
        (env/'exit_ip').unlink()
        wait_for(opened)
        stream.close()
    finally:
        proc.terminate()
        proc.wait(timeout=5)
        proxy.shutdown()
