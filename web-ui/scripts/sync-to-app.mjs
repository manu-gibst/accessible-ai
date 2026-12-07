// Copies the static export (web-ui/out) into accessible_ai/web so the Python app and the
// Worker serve it. The legacy single-file page stays at classic.html and is never touched.
import { cpSync, existsSync, readdirSync, rmSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const here = dirname(fileURLToPath(import.meta.url));
const out = join(here, '..', 'out');
const target = join(here, '..', '..', 'accessible_ai', 'web');
if (!existsSync(join(out, 'index.html'))) throw new Error('Run next build first: out/index.html is missing.');

// Remove the previous build's generated files, never hand-written ones.
rmSync(join(target, '_next'), { recursive: true, force: true });
for (const name of ['index.html', '404.html', '_not-found']) rmSync(join(target, name), { recursive: true, force: true });
for (const entry of readdirSync(out)) cpSync(join(out, entry), join(target, entry), { recursive: true });
console.log('Synced web-ui/out to accessible_ai/web');
