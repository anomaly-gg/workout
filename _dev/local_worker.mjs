/* The real sync server code (worker/src/index.js) running in this process, on an in-memory copy of its database
   (worker/schema.sql). Gives a drop-in `fetch`, so tests exercise app + server without the internet or real data. */
import { readFileSync } from "node:fs";
import { DatabaseSync } from "node:sqlite";
import worker from "../worker/src/index.js";

/* Just enough of Cloudflare D1's API for the worker's queries. */
function d1(db) {
  const bound = (sql, args) => ({
    bind: (...a) => bound(sql, a),
    first: async () => db.prepare(sql).get(...args) ?? null,
    all: async () => ({ results: db.prepare(sql).all(...args) }),
    run: async () => ({ meta: { changes: Number(db.prepare(sql).run(...args).changes) } }),
  });
  return { prepare: sql => bound(sql, []) };
}

export function localFetch() {
  const db = new DatabaseSync(":memory:");
  db.exec(readFileSync(new URL("../worker/schema.sql", import.meta.url), "utf8"));
  const env = { DB: d1(db) };
  return (url, { cache, ...opts } = {}) => worker.fetch(new Request(url, opts), env);
}
