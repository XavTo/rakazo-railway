# Rakazo on Railway

Private AI workspace with PostgreSQL and S3 storage

**Release candidate · AI/ML · Rakazo v0.40.0**
This configuration runs the web client, API and background worker separately. Only the web client accepts public HTTPS traffic. The worker uses PostgreSQL for scheduling. A private Railway bucket stores workspace files and artifacts. Computer execution is disabled pending an isolated provider test.

## Deploy and Host Rakazo on Railway

Enter an owner email you control. Keep the six random values generated for each installation. The first boot runs schema migrations, creates a restricted runtime login and verifies the owner. Watch API readiness before checking the worker. Open Web's generated HTTPS address, sign in with the generated OWNER_PASSWORD and change it in Settings. Updating the variable later will not reset your password.

For server administration, verify the email first and run the following from the API service shell, replacing the example address.

    cd /app/apps/api
    node dist/cli/admin.js server-admin grant owner@example.invalid

Reload Settings. Keep public registrations closed. When changing domains, align the public web hostname, web origin and authentication URL before restarting API and Web.

## About Hosting Rakazo

Web proxies browser requests to the private API on port 3100. PostgreSQL stores account records, conversation history and job state. Leave its volume mounted at /var/lib/postgresql/data. Keep the object store connected from the first boot. Each application container uses /data for temporary staging. Reserve enough space for the largest workspace being restored.

## Common Use Cases

Connect an approved model in Settings → Connections, select it for Chief and send a short message. Check the provider's usage dashboard before enabling scheduled work. Create a routine with one trigger, check its first run in the activity history and pause it before editing its schedule.

## Dependencies for Rakazo

### Deployment Dependencies

The same upstream app digest runs all three processes. Private PostgreSQL 16 and a dedicated Railway bucket are required. See template.json for the image pins and English descriptions of all 60 variable entries. No model or cloud account credential is included.

### Computer isolation

Keep SANDBOX_PROVIDER set to none in this candidate. An isolated deployment needs an empty environment with no application services, a project token restricted to that environment and an adapter that explicitly selects project-token authentication. Never paste an account token into the app. Never store provider credentials in bot files. A separate environment ID must be used by both the API and worker. Verify network isolation and token handling before enabling computers.

## Costs

The four services run continuously. Railway bills storage independently of compute. Model usage is additional. At the [sandbox rates](https://docs.railway.com/sandboxes), ten minutes at one active vCPU and 1 GB of memory costs about $0.014 before outbound traffic. Sleeping sandboxes incur no VM charge. This is a calculation, not measured usage.

## Backups and recovery

Back up PostgreSQL, the bucket and the encryption key separately. Preserve the matching database and object revisions. Stop writers, restore a copy into an isolated environment, connect the matching key, start the API and then resume the worker. Compare file hashes and check conversation and routine counts before accepting a restore. A direct S3 read validates transport only.

Leave incremental backups disabled until all readers support zstd and a two-revision restore succeeds. During maintenance wait for checkpoints to finish before restarting. The requested 60-second drain cannot guarantee completion of a long save. Forced termination can lose unsaved work.

## Upgrade

Read the [release notes](https://github.com/elie222/rakazo/releases/tag/v0.40.0), take a recovery copy and test new image digests on that copy first. Upgrade all app processes together. If a migration is incompatible, roll back the database and storage as a matched set.

## FAQ and troubleshooting

**Why is registration closed?** The operator provisions the account before the API accepts traffic. Check OWNER_EMAIL and the bootstrap logs.

**Why is the worker waiting?** Check the API migration log and private /ready response. Confirm that the runtime login differs from the migration owner and that the bucket region and credentials resolve.

**Why does the web page load while chat fails?** Check POST /rpc/health with a same-origin request and a JSON body containing an empty json object. Then check provider permissions and model selection.

**Where are my files?** The private bucket holds new objects. Do not disconnect it or delete the database volume during troubleshooting.

## Learn more

[Source and Apache 2.0 license](https://github.com/elie222/rakazo/tree/v0.40.0) · [Storage](https://github.com/elie222/rakazo/blob/v0.40.0/docs/self-host-storage.md) · [Split deployments](https://github.com/elie222/rakazo/blob/v0.40.0/docs/self-host-split.md) · [Railway shutdown](https://docs.railway.com/deployments/deployment-teardown)
