# Deploy and Host Rakazo on Railway

Rakazo 0.40 runs persistent AI teammates with conversations, routines and a Linux computer. This template deploys Web, API, Worker, PostgreSQL, a private Homes bucket and a Computer service based on the official Rakazo Computer image. Bubblewrap separates the computer’s processes, files and network. Railway generates a private service credential at installation. The deployment requires no Railway API token or external computer provider.

## About Hosting Rakazo

Web serves HTTPS and forwards requests to the private API. The API migrates PostgreSQL and creates the first owner account. Worker handles background jobs and starts after the API reports readiness. Keep Web, API, Worker and PostgreSQL running. Computer serves Rakazo’s browser, terminal and desktop sessions over the project’s private network. The PostgreSQL volume stores account, conversation and job state. The Homes bucket stores files and workspace backups. Services build from source pinned to the release commit and from upstream images pinned by digest.

## Common Use Cases

- Keep conversations and research files in a workspace you administer.
- Open a dedicated computer to browse an approved site, run a Linux command or take control of its desktop.
- Schedule recurring work after connecting a model provider and validating a small manual task.

## Dependencies for Rakazo Hosting

- Railway compute for five services, a PostgreSQL volume and a private S3-compatible bucket.
- A Railway runtime that supports unprivileged user namespaces for Bubblewrap.
- A model connection for AI conversations and routines. Provider charges are separate.

### Installation and first sign-in

1. Set API’s `OWNER_EMAIL` to an address you control. Keep the generated credentials stable across deployments.
2. Wait for the API readiness probe and the worker’s startup logs. Open the Web domain.
3. Sign in with `OWNER_EMAIL` and the generated `OWNER_PASSWORD` from the API service. Change the password in Settings. Public sign-up starts closed.
4. Open Settings → Connections, link an approved model provider and select a model for your assistant. Send a short message before enabling a routine.
5. Open the assistant’s Computer panel. Test a browser page, a terminal command and desktop control. The default HTTPS destinations are `example.com` and `www.iana.org`.

### Computer access, isolation and cost

Each computer has a dedicated workspace. The guest has no direct route to PostgreSQL, API or the bucket and receives none of their credentials. `BUBBLEWRAP_HTTPS_HOSTS` enrolls exact site names for the HTTPS proxy. Include the HTTPS hosts a site needs for its assets. The proxy accepts port 443 and only validated public IPv4 addresses. Applications inside the computer share the Computer service’s resource budget and kernel. Use this template for a workspace you trust to administer.

Railway bills for service CPU, memory, storage and egress. A busy browser raises Computer memory usage. PostgreSQL storage and the bucket can continue to incur charges after compute stops. Consult the project’s Usage page for measured charges. Model usage appears separately with your provider.

### Backups, recovery and upgrades

Rakazo saves full zstd workspace snapshots to the private Homes bucket. After changing files, stop the computer from Rakazo and wait for confirmation before replacing services. A forced stop can lose changes since the last completed save. To recover a previous version, stop the computer, choose the revision from its history, start it again and verify the restored files.

Back up the database, bucket and `ENCRYPTION_KEY` together. Store the key separately from the data. Test upgrades and restores in an isolated copy. Update the Web image, app wrapper and Computer wrapper together against reviewed upstream releases and compare a two-version restore before rollout.

### FAQ and troubleshooting

**The Web page opens but sign-in fails.** Verify that the API is healthy and migrations finished. When changing domains, align `WEB_ORIGIN`, `BETTER_AUTH_URL` and the Web host.

**A page stays blank.** Confirm the site and required HTTPS asset hosts in `BUBBLEWRAP_HTTPS_HOSTS`. The built-in browser uses the HTTPS proxy.

**A computer fails to boot.** Read Computer logs for namespace or browser startup errors. Keep API and Worker on the same wrapper version and verify that both resolve the Computer private domain and generated credential.

**A previous version is missing.** Rakazo prunes older snapshots according to its retention policy. The workspace’s separate backups cover longer retention.

## Why Deploy Rakazo on Railway?

The template provisions the app, private data services and the isolated computer together. See the [deployment source](https://github.com/XavTo/rakazo-railway/tree/rakazo-0.40-bubblewrap/bubblewrap), [Rakazo release](https://github.com/elie222/rakazo/releases/tag/v0.40.0) and [upstream storage guide](https://github.com/elie222/rakazo/blob/v0.40.0/docs/self-host-storage.md).
