"""Force a real WorkSwarm gateway WebSocket disconnect during an Evolve run.

Unlike the earlier mock-gateway test, this connects to the running host gateway
on 127.0.0.1:19000, submits a local codec Evolve job, closes the actual client
socket after the first task_step response, and lets runtime_client reconnect
with its normal `since`/seq path.
"""
import asyncio, base64, json, sys, threading, uuid
from contextlib import asynccontextmanager
from pathlib import Path

WT = str(Path(__file__).resolve().parents[2] / 'extensions' / 'science-discovery')
sys.path.insert(0, WT)

import websockets
from package.plugins.research import codec, experiment, runtime_client as rc, setup_sd

URL = __import__('os').environ.get('WS_WS_URL', 'ws://127.0.0.1:19000/ws')
state = {'connections': 0, 'steps': 0, 'injected': False, 'since': []}


@asynccontextmanager
async def real_host_transport(kind, payload):
    state['connections'] += 1
    async with websockets.connect(URL, max_size=16 * 1024**2, open_timeout=4, close_timeout=1) as ws:
        # The gateway sends an event ack before accepting requests.
        ack = json.loads(await asyncio.wait_for(ws.recv(), 4))
        if ack.get('event') != 'connection.ack':
            raise RuntimeError(f'gateway handshake: {ack!r}')

        async def rpc(method, params):
            rid = 'req-' + uuid.uuid4().hex[:12]
            await ws.send(json.dumps({'id': rid, 'type': 'req', 'method': method,
                                      'params': params, 'is_stream': False}))
            while True:
                raw = await asyncio.wait_for(ws.recv(), 30)
                frame = json.loads(raw)
                if frame.get('type') != 'res' or frame.get('id') != rid:
                    continue
                if method == 'mcp_app.call_tool' and params.get('tool') == 'task_step':
                    state['steps'] += 1
                    if state['steps'] == 1:
                        state['since'].append(params.get('since', 0))
                        # Simulate a real transport drop after the first poll response.
                        # Close the client socket and raise so runtime_client reconnects.
                        await ws.close()
                        state['injected'] = True
                        raise ConnectionError('injected real host websocket disconnect')
                    state['since'].append(params.get('since', 0))
                if not frame.get('ok'):
                    raise ConnectionError(frame.get('error') or frame.get('payload'))
                return frame.get('payload') or {}

        yield rpc


async def main():
    data = (Path(WT) / 'package' / 'LICENSE').read_bytes()
    blocks = codec.corpus(data)
    plan = experiment.create({'active': 0}, '无损压缩', {'algorithm': 'puct'})
    seed = ('zlib', 1, 'delta')
    plan.update(base=list(seed), local=True, rounds=2, probe=codec.probe(blocks, seed))
    payload = {
        'plan': plan,
        'blocks': [base64.b64encode(block).decode('ascii') for block in blocks],
    }
    emitted = []

    async def emit(record):
        emitted.append(record)

    class Stop:
        def is_set(self):
            return False

    rc.transport = real_host_transport
    rc.RECONNECT_DELAY_SECONDS = 0.1
    result = await asyncio.wait_for(
        rc.run_job('evolve_run', payload, None, emit, Stop()), 90
    )
    seqs = [r.get('seq') for r in emitted if isinstance(r.get('seq'), int)]
    print('runtime:', result.get('runtimeVersion'), 'channel:', result.get('runtimeChannel'))
    print('connections:', state['connections'])
    print('task_step calls:', state['steps'], 'since:', state['since'])
    print('emitted seqs:', seqs)
    print('result winner:', result.get('winner'), 'holdout:', (result.get('holdout') or {}).get('size'))
    assert state['injected'] is True, 'disconnect was not injected'
    assert state['connections'] == 2, state['connections']
    assert state['since'][0] == 0 and state['since'][1] == 0, state['since']
    assert seqs == sorted(seqs), seqs
    assert result.get('runtimeVersion') == '0.9.245', result.get('runtimeVersion')
    print('RESULT: PASS')


asyncio.run(main())
