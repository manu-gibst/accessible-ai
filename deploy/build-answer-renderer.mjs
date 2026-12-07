import {build} from 'esbuild';
import {cp, copyFile, mkdir} from 'node:fs/promises';
import {join} from 'node:path';

const web = join(import.meta.dirname, '..', 'accessible_ai', 'web');
const vendor = join(web, 'vendor');
await mkdir(vendor, {recursive: true});
await build({
  entryPoints: [join(import.meta.dirname, 'answer-renderer.js')],
  outfile: join(vendor, 'answer-renderer.js'),
  bundle: true, minify: true, platform: 'browser', format: 'iife',
  legalComments: 'eof',
});
await copyFile(join(import.meta.dirname, 'node_modules', 'katex', 'dist', 'katex.min.css'),
               join(vendor, 'katex.min.css'));
await cp(join(import.meta.dirname, 'node_modules', 'katex', 'dist', 'fonts'),
         join(vendor, 'fonts'), {recursive: true});
