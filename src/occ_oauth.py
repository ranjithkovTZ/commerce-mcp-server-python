"""CS-agent login: MCP clients authenticate through OCC's own OAuth login page."""
import os
from typing import Any

from fastmcp.server.auth import OAuthProxy
from fastmcp.server.auth.providers.jwt import JWTVerifier

from occ_api import OccApi


class OccOAuthProxy(OAuthProxy):
    """OAuthProxy that never forwards the RFC 8707 `resource` parameter.

    MCP clients send it on /authorize, and OCC's Spring Authorization Server
    rejects it with `invalid_request: Not supported parameter: resource`.
    """

    def _build_upstream_authorize_url(self, txn_id: str, transaction: dict[str, Any]) -> str:
        transaction = {k: v for k, v in transaction.items() if k != "resource"}
        return super()._build_upstream_authorize_url(txn_id, transaction)


def build_occ_auth(api: OccApi) -> OccOAuthProxy:
    public_url = os.getenv("MCP_PUBLIC_BASE_URL", "").strip().rstrip("/")
    if not public_url:
        raise RuntimeError(
            "MCP_PUBLIC_BASE_URL is empty. Set it to this server's public base URL; "
            "<MCP_PUBLIC_BASE_URL>/occ/auth/callback must match the OAuth client's "
            "registered redirect URI (resources/create_mcp_oauth_client.impex)."
        )
    allowed_redirects = [
        u.strip() for u in os.getenv("MCP_ALLOWED_CLIENT_REDIRECT_URIS", "").split(",") if u.strip()
    ]

    return OccOAuthProxy(
        upstream_authorization_endpoint=f"{api.base_url}/authorizationserver/oauth/authorize",
        upstream_token_endpoint=api.token_url,
        # Same OCC client as the service token; it is also registered for
        # the authorization_code grant.
        upstream_client_id=api.client_id,
        upstream_client_secret=api.client_secret,
        # OCC issues RS256 JWTs with a JWKS endpoint, so tokens are verified locally.
        token_verifier=JWTVerifier(
            jwks_uri=f"{api.base_url}/authorizationserver/oauth/jwks",
            issuer=f"{api.base_url}/authorizationserver",
            audience=api.client_id,
        ),
        base_url=public_url,
        redirect_path="/occ/auth/callback",
        allowed_client_redirect_uris=allowed_redirects or None,
        token_endpoint_auth_method="client_secret_basic",
    )
