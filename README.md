# commerce-mcp-server

An MCP server that exposes SAP Commerce Cloud's OCC v2 REST API as tools:

| Tool | OCC endpoint | Auth |
|---|---|---|
| `get_products` | `products/search` | service token |
| `get_products_by_category` | `products/search?query=:relevance:category:{id}` | service token |
| `get_product_details` | `products/{code}` | service token |
| `get_product_stock` | `productAvailabilities` (unit from the product's `sapUnit`) | service token |
| `get_customer_orders` | `users/{email}/orders` | logged-in CS agent's own token |
| `get_order_details` | `users/{email}/orders/{code}` | logged-in CS agent's own token |

The service token is an OAuth2 `client_credentials` token for `OCC_CLIENT_ID`. The order tools never use it: they forward the token of the CS agent who logged in through OCC's hosted login page, so OCC enforces that agent's own permissions (OCC errors such as a 403 come back as MCP tool errors carrying OCC's message). They assume the customer's OCC user ID is their email (OOTB B2C convention).

Search and product links in responses are made absolute: media URLs against `OCC_BASE_URL`, everything else against `WEBSITE_URL`.

## Transport

`PORT` unset runs over stdio; `PORT` set serves streamable HTTP at `/mcp`, and MCP clients must log in via OCC OAuth before calling tools.

## Local setup

Requires Python 3.13.

```bash
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\Activate.ps1
pip install -r requirements.txt
cp .env-template .env            # then fill it in
```

Explore the tools with the MCP Inspector (needs Node.js):

```bash
npx -y @modelcontextprotocol/inspector .venv/bin/python src/server.py
# Windows: npx -y @modelcontextprotocol/inspector .venv\Scripts\python.exe src/server.py
```

## Commerce tenant setup

1. Import `resources/create_mcp_oauth_client.impex` via HAC (Console > ImpEx Import). Read its header comments first and set your own `$clientSecret`. The one client is used for both the `client_credentials` service token and the agent `authorization_code` login.
2. Set `$redirectUri` to `<MCP_PUBLIC_BASE_URL>/occ/auth/callback` exactly, and re-import whenever the public URL changes.
3. The agent login uses PKCE; the tenant's `authorizationserver` must support it (`S256` in `{OCC_BASE_URL}/authorizationserver/.well-known/openid-configuration`).

The server fails at startup naming any missing required variable.

## Testing the agent login locally

The login flow needs a public HTTPS URL. A `cloudflared` quick tunnel works:

```bash
cloudflared tunnel --url http://localhost:8000
PORT=8000 MCP_PUBLIC_BASE_URL=https://<tunnel>.trycloudflare.com python src/server.py
```

Then in Claude Desktop use **Settings → Connectors → Add custom connector** with `<MCP_PUBLIC_BASE_URL>/mcp` (the Desktop config file only supports stdio servers). A browser popup opens OCC's login page; sign in as a CS agent with the customer-support authority.

Pass `PORT`/`MCP_PUBLIC_BASE_URL` on the command line rather than in `.env` if a stdio client also launches this server with the same `.env`.

## Deploying to Google Cloud Run

```bash
PROJECT=<gcp-project>; REGION=<region>; SERVICE=commerce-mcp-server
# Cloud Run's URL is predictable, so it can be set on the first deploy
URL=https://$SERVICE-$(gcloud projects describe $PROJECT --format='value(projectNumber)').$REGION.run.app

# Store the client secret once
printf '%s' '<occ-client-secret>' | gcloud secrets create occ-client-secret --data-file=-

cat > cloudrun-env.yaml <<YAML
MCP_PUBLIC_BASE_URL: $URL
MCP_ALLOWED_CLIENT_REDIRECT_URIS: <comma-separated client redirect patterns>
OCC_BASE_URL: <...>
OCC_CLIENT_ID: <...>
OCC_BASE_SITE_ID: <...>
WEBSITE_URL: <...>
OCC_SCOPE: basic
YAML

gcloud run deploy $SERVICE --source . --project $PROJECT --region $REGION \
  --allow-unauthenticated \
  --min-instances 1 --max-instances 1 \
  --env-vars-file cloudrun-env.yaml \
  --set-secrets OCC_CLIENT_SECRET=occ-client-secret:latest
```

The runtime service account needs `roles/secretmanager.secretAccessor` on the secret. Set `$redirectUri` in the impex to `$URL/occ/auth/callback` and import it.

Notes:
- `--allow-unauthenticated` is intended: access is protected by the OCC agent login, not Cloud Run IAM.
- Keep **one instance**. The OAuth proxy stores client registrations and agent tokens on the container's local disk, so a second instance or a restart means agents log in again. Scaling out needs a shared `client_storage` (e.g. Redis) on the proxy in `src/occ_oauth.py`.
- Cloud Run must be able to reach the tenant (check any CCv2 IP allowlists).
