import { mkdir, readFile, rename, writeFile } from 'node:fs/promises';
import { dirname } from 'node:path';

export async function openStore(file) {
  const blank = { sessions: {}, leads: {}, conversations: {}, requests: {} };
  let data = blank;
  try { data = JSON.parse(await readFile(file, 'utf8')); }
  catch (error) { if (error.code !== 'ENOENT') throw error; }
  let queue = Promise.resolve();
  return {
    read: fn => fn(data),
    change(fn) {
      const work = queue.then(async () => {
        const draft = structuredClone(data);
        const result = fn(draft);
        await mkdir(dirname(file), { recursive: true, mode: 0o700 });
        await writeFile(file + '.tmp', JSON.stringify(draft), { mode: 0o600 });
        await rename(file + '.tmp', file);
        data = draft;
        return result;
      });
      queue = work.catch(() => {});
      return work;
    }
  };
}
