import assert from 'node:assert/strict'
import { readFile, writeFile } from 'node:fs/promises'

// The upstream client can export and import files. Rail deployments keep the
// workspace in the private Computer service, so there is no shared home mount.
for (const part of ['api', 'worker']) {
  const path = '/app/apps/' + part + '/dist/index.js'
  const source = await readFile(path, 'utf8')
  const dockerHome = /serverHomeMount: "always",\s*serverOwnsStoredTeamHome: false,\s*storedHomeIsBackup: true/g
  assert.equal([...source.matchAll(dockerHome)].length, 1, part + ': Docker home contract changed')
  const updated = source.replace(dockerHome, [
    'serverHomeMount: process.env.BUBBLEWRAP_COMPUTER === "true" ? "never" : "always",',
    'serverOwnsStoredTeamHome: process.env.BUBBLEWRAP_COMPUTER === "true",',
    'storedHomeIsBackup: process.env.BUBBLEWRAP_COMPUTER !== "true"',
  ].join('\n'))
  await writeFile(path, updated)
}
