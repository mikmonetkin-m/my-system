// Превью части ролика: те же lendPublic/renderEntry, что у render.mjs, плюс --frames.
import { lendPublic, renderEntry, runLoud } from '/root/Claude/insta/reelfactory/scripts/lib/util.mjs';
const [id, frames, out] = process.argv.slice(2);
process.chdir('/root/Claude/insta/reelfactory');
const entry = renderEntry(id);
const giveBack = lendPublic(id);
try { runLoud('npx', ['remotion', 'render', entry, id, out, `--frames=${frames}`]); }
finally { giveBack(); }
