// Run dashboard/snapshot.js on snapshot data: node snapshot_harness.cjs DATA.json QUERIES.json > OUT.json
const fs = require('fs');
const path = require('path');
require(path.join(__dirname, '..', 'dashboard', 'snapshot.js'));
const data = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
const queries = JSON.parse(fs.readFileSync(process.argv[3], 'utf8'));
const api = globalThis.OpinionSnapshot.make(data);
const out = queries.map(([kind, q]) => {
  try { return api.answer(kind === 'posts' ? '/api/monitor/posts' : '/api/monitor', new URLSearchParams(q)); }
  catch (e) { return {error: e.message}; }
});
process.stdout.write(JSON.stringify(out));
