"""Orphaned BM25 / vector index shards.

agentmemory 0.9.29 saves its search indexes as shards under a new generation id
and deletes the previous generation only after publishing the new manifest. A
worker killed mid-save leaves its shards behind, and the iii engine loads them
all. On 11/30/2026 that was 385 orphaned files (738 MB) next to 70 MB of live
index. prune-index-shards.mjs removes them offline; these tests pin that it
removes only shards no manifest references, and nothing at all when the
manifest looks wrong.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from urllib.parse import quote

import pytest
from test_agentmemory_insights import encode

ROOT = Path(__file__).resolve().parent.parent
PRUNE = ROOT / "services" / "stacks" / "agentmemory" / "prune-index-shards.mjs"
NODE = shutil.which("node")
needs_node = pytest.mark.skipif(NODE is None, reason="node is not installed")

LIVE_BM25 = "idx_mwjhit8u_e31b67116f58"
LIVE_VEC = "idx_mwjhitp2_47751504df7b"


def shard_file(kind: str, gen: str, n: int) -> str:
    return quote(f"mem:index:bm25:{kind}:{gen}:{n:05d}", safe="") + ".bin"


def manifest(kind: str, gen: str, count: int) -> dict:
    return {
        "v": 1,
        "generation": gen,
        "chars": count * 10,
        "shards": [
            {"scope": f"mem:index:bm25:{kind}:{gen}:{n:05d}", "key": "data", "chars": 10}
            for n in range(count)
        ],
    }


def make_store(tmp_path: Path, *, with_manifest: bool = True, missing_live: bool = False) -> Path:
    store = tmp_path / "state_store.db"
    store.mkdir()
    if with_manifest:
        scope = {
            "data:manifest": manifest("bm25", LIVE_BM25, 3),
            "vectors:manifest": manifest("vectors", LIVE_VEC, 2),
        }
        (store / "mem%3Aindex%3Abm25.bin").write_bytes(encode(json.dumps(scope).encode()))
    for n in range(3):
        if not (missing_live and n == 2):
            (store / shard_file("bm25", LIVE_BM25, n)).write_bytes(b"x" * 100)
    for n in range(2):
        (store / shard_file("vectors", LIVE_VEC, n)).write_bytes(b"x" * 100)
    for gen in ("idx_mt8y86ra_cf867c5682d7", "idx_mw2pnmf2_856fbe818ad0"):
        for n in range(4):
            (store / shard_file("bm25", gen, n)).write_bytes(b"o" * 100)
    (store / shard_file("vectors", "idx_mu61hwq3_127a3c8b2fb4", 0)).write_bytes(b"o" * 100)
    # Look-alikes that must never be touched.
    (store / "mem%3Agraph%3Aname-index%3Av2%3A00.bin").write_bytes(b"g")
    (store / "mem%3Ainsights.bin").write_bytes(b"i")
    return store


def run(store: Path, *extra: str) -> dict:
    out = subprocess.run(
        [str(NODE), str(PRUNE), str(store), *extra],
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
        start_new_session=True,
    )
    return json.loads(out.stdout.strip().splitlines()[-1])


@needs_node
def test_removes_only_unreferenced_generations(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    before = {p.name for p in store.iterdir()}
    result = run(store)
    after = {p.name for p in store.iterdir()}
    assert result["removedFiles"] == 9
    assert result["orphanGenerations"] == 3
    removed = before - after
    assert all("idx_mt8y86ra" in n or "idx_mw2pnmf2" in n or "idx_mu61hwq3" in n for n in removed)
    assert shard_file("bm25", LIVE_BM25, 2) in after
    assert shard_file("vectors", LIVE_VEC, 1) in after
    assert "mem%3Agraph%3Aname-index%3Av2%3A00.bin" in after
    assert "mem%3Ainsights.bin" in after


@needs_node
def test_dry_run_changes_nothing(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    before = sorted(p.name for p in store.iterdir())
    result = run(store, "--dry-run")
    assert result["dryRun"] is True and result["removedFiles"] == 9
    assert sorted(p.name for p in store.iterdir()) == before


@needs_node
@pytest.mark.parametrize("kwargs", [{"with_manifest": False}, {"missing_live": True}])
def test_refuses_when_manifest_is_absent_or_inconsistent(tmp_path: Path, kwargs: dict) -> None:
    store = make_store(tmp_path, **kwargs)
    before = sorted(p.name for p in store.iterdir())
    result = run(store)
    assert result["skipped"] is True
    assert sorted(p.name for p in store.iterdir()) == before
