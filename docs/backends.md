# Medusa and Convex

The platform prepares what both need. Medusa's own code and deployment are in a separate, private repository, because this one is public.

| | Medusa (the shop) | Convex (live data) |
|---|---|---|
| Address | `https://shop.platform.localhost`, admin at `/app`; `https://brands.platform.localhost` for brands | `https://convex.platform.localhost`, HTTP actions at `https://convex-http.platform.localhost`, dashboard at `https://convex-dashboard.platform.localhost` |
| Runs in | namespace `commerce`, deployed from its own repository | namespace `convex`, `cluster/backends/convex.yaml` |
| PostgreSQL | databases `shop` and `shop_dev`, role `medusa` | database `convex`, role `convex` |
| Valkey | `valkey.commerce`, for queues, cache, sessions and locks | Not used; Convex has no support for it |
| RustFS | `shop-files`, `shop-dev-files` | `convex-files`, `-modules`, `-search`, `-exports`, `-imports` |
| Passwords | Infisical folders `/medusa`, `/medusa-database`, `/medusa-storage` | `/convex`, `/convex-database`, `/convex-storage` |

## What keeps them apart

- PostgreSQL lets each role into its own databases only (`pg_hba` in `cluster/apps/postgres.yaml`).
- Each storage key opens its own buckets only (`cluster/backends/storage-setup.sh`).
- Both check the certificate of PostgreSQL. Its authority is made once by `./up`; CloudNativePG renews the server certificate itself.
- Convex and Medusa may call each other. Only Convex may call public HTTPS addresses. When Medusa needs that too, for example for payments, add the label `platform-lab/internet: "true"` to its namespace.

## Files that everyone may see

RustFS accepts the public or private mark that S3 programs put on a file, but does not act on it. Only the folder decides: `public/` in the shop buckets is open to everyone who can reach the storage, all other files need a key or a signed link. Medusa's storage module puts each file in the right folder.

## Using Convex

`task convex-key` prints the admin key. It gives full access, so treat it like a password. In a Convex project, put this in `.env.local`, which must not be committed:

```bash
CONVEX_SELF_HOSTED_URL=https://convex.platform.localhost
CONVEX_SELF_HOSTED_ADMIN_KEY=<output of task convex-key>
```

Then run `npx convex dev`. Node.js does not know the platform's certificate authority by itself:

```bash
export NODE_EXTRA_CA_CERTS=<this repository>/cluster/monitoring/config/ca.crt
```

There is one Convex deployment, so development and testing share its data. Never change `INSTANCE_NAME`: it is the name of the database and part of every admin key.

To update Convex, change both digests in `convex.yaml` to the same release, after `npx convex export` and `task backup`.

## Adding another application

Copy the pattern: a namespace with the labels it needs, a role, `pg_hba` line and `Database` in `cluster/apps/postgres.yaml`, an `application` line in `storage-setup.sh`, its values in `scripts/infisical-setup.py`, and its secrets in `cluster/platform-secrets`. Run `task infisical-setup` before you push.
