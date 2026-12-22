/** Experimental preload for the API and worker only. Never load in the web service. */
import { registerHooks } from 'node:module'
export function prepare(env) {
  if (env.SANDBOX_PROVIDER !== 'railway') return false
  const target = env.COMPUTER_ENVIRONMENT_ID
  if (!env.RAILWAY_ENVIRONMENT_ID || !/^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$/.test(target ?? '') ||
      target === env.RAILWAY_ENVIRONMENT_ID.toLowerCase() || !env.COMPUTER_PROJECT_TOKEN ||
      env.RAILWAY_API_TOKEN || env.RAILWAY_TOKEN) throw Error('A distinct sandbox environment and a dedicated project token are required')
  env.RAILWAY_ENVIRONMENT_ID = target
  env.RAILWAY_API_TOKEN = env.COMPUTER_PROJECT_TOKEN
  delete env.COMPUTER_PROJECT_TOKEN
  return true
}
export function adapt(source) {
  const match = 'if (explicit) return { token: explicit, defaultAuthType: "bearer" }'
  if (source.split(match).length !== 2) throw Error('Unexpected Railway SDK. Review before upgrading.')
  return source.replace(match, match.replace('"bearer"', '"project-token"'))
}
if (prepare(process.env)) {
  registerHooks({
    load(url, context, next) {
      const loaded = next(url, context)
      if (!url.endsWith('/node_modules/railway/dist/index.js')) return loaded
      return { ...loaded, source: adapt(Buffer.from(loaded.source).toString()) }
    }
  })
}
