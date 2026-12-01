// Offline removal of orphaned BM25 / vector index shards from AgentMemory's
// iii state store.
//
// Runs from entrypoint.sh BEFORE the iii engine starts, like
// compact-insights.mjs, and for the same reason: the engine holds every scope
// in memory and rewrites files from it, so nothing may change the store while
// it runs.
//
// Why it exists: agentmemory 0.9.29 persists its search indexes in 2 MB shards
// under a fresh generation id on every save (scopes
// `mem:index:bm25:bm25:<gen>:NNNNN` and `mem:index:bm25:vectors:<gen>:NNNNN`).
// It publishes the new manifest in `mem:index:bm25`, and only then deletes the
// previous generation's shards. If the node worker dies in between, which is
// what a JavaScript heap OOM during the save does, the shards it wrote are never
// referenced or removed. The engine still loads every one of them. On
// 11/30/2026 the store held 37 generations: 2 live (70 MB) and 385 orphaned
// shard files (738 MB). The engine sat at 6.9 GB and the worker hit its 2 GB
// heap 11 times that day, and each crash left another orphaned generation behind.
//
// Safety: a shard is removed only when the manifest scope decodes, names at
// least one generation, and every shard it lists exists on disk. Anything
// unexpected and it removes nothing. With --dry-run it only reports.
//
// Usage:
//   node prune-index-shards.mjs <state_store.db dir> [--dry-run]
// Prints one JSON line, like compact-insights.mjs.
import { existsSync, readdirSync, readFileSync, statSync, unlinkSync } from "node:fs";
import { basename, join } from "node:path";
import { decodeScope } from "./compact-insights.mjs";

const MANIFEST_FILE = "mem%3Aindex%3Abm25.bin";
const SHARD_RE = /^mem%3Aindex%3Abm25%3A(bm25|vectors)%3A(idx_[A-Za-z0-9_]+)%3A\d+\.bin$/;

export function scopeFile(scope) {
  return `${encodeURIComponent(scope)}.bin`;
}

export function liveShards(manifestScope) {
  const generations = new Set();
  const files = new Set();
  for (const value of Object.values(manifestScope)) {
    if (!value || typeof value !== "object" || value.v !== 1 || !Array.isArray(value.shards)) continue;
    if (typeof value.generation === "string") generations.add(value.generation);
    for (const shard of value.shards) {
      if (shard && typeof shard.scope === "string") files.add(scopeFile(shard.scope));
    }
  }
  return { generations, files };
}

export function prune(dir, { dryRun = false } = {}) {
  const manifestPath = join(dir, MANIFEST_FILE);
  if (!existsSync(manifestPath)) return { skipped: true, reason: "no index manifest" };
  const manifest = JSON.parse(decodeScope(readFileSync(manifestPath)).json.toString("utf8"));
  const { generations, files } = liveShards(manifest);
  if (generations.size === 0 || files.size === 0) {
    return { skipped: true, reason: "manifest names no sharded generation" };
  }
  const missing = [...files].filter((f) => !existsSync(join(dir, f)));
  if (missing.length > 0) {
    return { skipped: true, reason: "manifest lists shards that are not on disk", missing: missing.slice(0, 5) };
  }

  const orphanGenerations = new Set();
  let removed = 0;
  let bytes = 0;
  for (const name of readdirSync(dir)) {
    const m = SHARD_RE.exec(name);
    if (!m || files.has(name) || generations.has(m[2])) continue;
    const path = join(dir, name);
    bytes += statSync(path).size;
    removed += 1;
    orphanGenerations.add(m[2]);
    if (!dryRun) unlinkSync(path);
  }
  return {
    dryRun,
    live: [...generations],
    removedFiles: removed,
    removedMB: Math.round(bytes / 1048576),
    orphanGenerations: orphanGenerations.size,
  };
}

if (process.argv[1] && import.meta.url.endsWith(basename(process.argv[1]))) {
  const dir = process.argv[2];
  if (!dir) {
    console.error("usage: node prune-index-shards.mjs <state_store.db dir> [--dry-run]");
    process.exit(2);
  }
  try {
    console.log(JSON.stringify(prune(dir, { dryRun: process.argv.includes("--dry-run") })));
  } catch (err) {
    console.log(JSON.stringify({ skipped: true, reason: "error", error: String(err?.message ?? err) }));
    process.exit(1);
  }
}
