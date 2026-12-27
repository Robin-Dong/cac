"""Hold proxy handshakes open, then disconnect clients and count leaked sockets."""
import os
from pathlib import Path
import socket
import subprocess
import time
from contextlib import ExitStack

relay = os.getenv('RELAY_JS', Path(__file__).resolve().parents[1] / 'src/relay.js')
for scheme in ('http', 'socks5'):
    with ExitStack() as stack:
        proxy = stack.enter_context(socket.socket())
        proxy.bind(('127.0.0.1', 0))
        proxy.listen(64)
        proxy.settimeout(3)
        with socket.socket() as free:
            free.bind(('127.0.0.1', 0))
            address = free.getsockname()
        url = f'{scheme}://127.0.0.1:{proxy.getsockname()[1]}'
        proc = subprocess.Popen(['node', relay, str(address[1]), url])
        stack.callback(proc.wait, timeout=3)
        stack.callback(proc.terminate)
        for _ in range(100):
            try:
                socket.create_connection(address, timeout=1).close()
                break
            except ConnectionRefusedError:
                time.sleep(.03)

        def handshake():
            client = stack.enter_context(socket.create_connection(address, timeout=3))
            client.sendall(b'CONNECT example.org:443 HTTP/1.1\r\nHost: example.org\r\n\r\n')
            peer = stack.enter_context(proxy.accept()[0])
            peer.settimeout(2)
            assert peer.recv(4096)
            return client, peer

        pairs = [handshake() for _ in range(32)]
        for client, peer in pairs:
            client.close()
        import select
        peers = [p for _, p in pairs]
        deadline = time.monotonic() + 2
        while peers and time.monotonic() < deadline:
            for p in select.select(peers, [], [], .1)[0]:
                assert not p.recv(1)
                peers.remove(p)
        print(scheme, 'remaining upstream sockets:', len(peers), flush=True)
        assert not peers
        client, peer = handshake()
        peer.close()
        assert not client.recv(1)
        client, peer = handshake()
        client.settimeout(20)
        assert not client.recv(1)
        assert not peer.recv(1)
