"""Subscriber for vLLM's KV cache events (`--kv-events-config`, ZMQ PUB; E15-D04).

Wire format (vllm/distributed/kv_events.py, 0.17.1): multipart (topic, seq as 8-byte big-endian signed int, payload).
The payload is msgpack of EventBatch [ts, events, dp_rank], array-like. Each event is a tagged array-like struct
[tag, *fields]:
  BlockStored      [tag, block_hashes, parent_block_hash, token_ids, block_size, lora_id, ...]
  BlockRemoved     [tag, block_hashes, medium]
  AllBlocksCleared [tag]
Decoding is generic (no vllm import). Output rows (JSONL):
  {"seq", "recv_t", "ts", "ev": [["S", hashes, parent, token_ids] | ["R", hashes] | ["C"]]}
Block hashes may be bytes (hex-encoded here) or ints. Sequence gaps (dropped events) are counted, never hidden.

Socket roles: vLLM 0.17.1 *binds* only when the endpoint contains "*" or "::" and otherwise *connects*
(kv_events.py:371-381). The server is configured with tcp://127.0.0.1:5557 (loopback only), so its PUB connects and
this SUB must bind (E15-D12). Each run's stream must begin with the AllBlocksCleared of its own cache reset.
"""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path


def _h(x):
    return x.hex() if isinstance(x, bytes | bytearray) else x


def decode_batch(payload: bytes) -> tuple[float, list]:
    import msgspec

    batch = msgspec.msgpack.decode(payload)
    ts, events = batch[0], batch[1]
    out = []
    for e in events:
        tag = e[0]
        if tag == "BlockStored":
            out.append(["S", [_h(h) for h in e[1]], _h(e[2]), list(e[3])])
        elif tag == "BlockRemoved":
            out.append(["R", [_h(h) for h in e[1]]])
        elif tag == "AllBlocksCleared":
            out.append(["C"])
        else:
            out.append(["?", str(tag)])
    return ts, out


class KVEventSubscriber:
    def __init__(self, out: Path, endpoint: str = "tcp://127.0.0.1:5557", bind: bool = True):
        self.out, self.endpoint, self.bind = out, endpoint, bind
        self.first_tag = None
        self._stop = threading.Event()
        self._t = threading.Thread(target=self._loop, daemon=True)
        self.n_batches = self.n_events = self.gaps = self.missing = 0
        self.first_seq = self.last_seq = None
        self.counts = {"S": 0, "R": 0, "C": 0, "?": 0}

    def _loop(self) -> None:
        import zmq

        ctx = zmq.Context.instance()
        sock = ctx.socket(zmq.SUB)
        sock.setsockopt(zmq.SUBSCRIBE, b"")
        sock.setsockopt(zmq.RCVHWM, 0)
        (sock.bind if self.bind else sock.connect)(self.endpoint)
        poller = zmq.Poller()
        poller.register(sock, zmq.POLLIN)
        with self.out.open("a") as f:
            while not self._stop.is_set():
                if not dict(poller.poll(100)):
                    continue
                parts = sock.recv_multipart()
                seq = int.from_bytes(parts[1], "big", signed=True)
                ts, ev = decode_batch(parts[2])
                if self.last_seq is not None and seq != self.last_seq + 1:
                    self.gaps += 1
                    self.missing += max(0, seq - self.last_seq - 1)
                self.first_seq = seq if self.first_seq is None else self.first_seq
                self.last_seq = seq
                self.n_batches += 1
                if self.first_tag is None and ev:
                    self.first_tag = ev[0][0]
                for e in ev:
                    self.n_events += len(e[1]) if e[0] in ("S", "R") else 1
                    self.counts[e[0]] += len(e[1]) if e[0] in ("S", "R") else 1
                f.write(json.dumps({"seq": seq, "recv_t": time.time(), "ts": ts, "ev": ev}) + "\n")
        sock.close(0)

    def start(self, settle_s: float = 1.0) -> None:
        self._t.start()
        time.sleep(settle_s)  # the server's PUB reconnects every 100 ms; let it attach before the cache reset

    def stop(self, linger_s: float = 1.0) -> dict:
        time.sleep(linger_s)  # let the last batches of the run arrive
        self._stop.set()
        self._t.join(timeout=5)
        return {"batches": self.n_batches, "seq_first": self.first_seq, "seq_last": self.last_seq,
                "seq_gaps": self.gaps, "seq_missing": self.missing, "blocks_stored": self.counts["S"],
                "blocks_removed": self.counts["R"], "cleared": self.counts["C"], "unknown": self.counts["?"],
                "first_event": self.first_tag}
