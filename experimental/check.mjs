import assert from 'node:assert/strict'
import {readFileSync} from 'node:fs'
import {adapt,prepare} from './project-token.mjs'
const env = {SANDBOX_PROVIDER:'railway', RAILWAY_ENVIRONMENT_ID:'11111111-1111-1111-1111-111111111111', COMPUTER_PROJECT_TOKEN:'test-only'}
assert.throws(()=>prepare({...env}))
assert.throws(()=>prepare({...env, COMPUTER_ENVIRONMENT_ID:env.RAILWAY_ENVIRONMENT_ID}))
const isolated = {...env, COMPUTER_ENVIRONMENT_ID:'22222222-2222-2222-2222-222222222222'}
assert.throws(()=>prepare({...isolated, RAILWAY_API_TOKEN:'forbidden'}))
assert.ok(prepare(isolated))
assert.throws(()=>adapt('unexpected'))
assert.ok(adapt(readFileSync(process.argv[2],'utf8')).includes('if (explicit) return { token: explicit, defaultAuthType: "project-token" }'))
console.log('Static SDK and isolation checks passed')
