"""Commerce MCP server: exposes SAP Commerce Cloud (OCC v2) as MCP tools.

With PORT set the server speaks streamable HTTP on /mcp and requires CS agents to
log in through OCC's OAuth. Without PORT it runs over stdio.

Exceptions raised by a tool are returned to the client as MCP tool errors.
"""
import os

from dotenv import load_dotenv
from fastmcp import FastMCP
from fastmcp.server.dependencies import get_access_token

from occ_api import OccApi
from occ_oauth import build_occ_auth

load_dotenv()
PORT = os.getenv("PORT")

mcp = FastMCP("commerce-mcp-server")
api = OccApi()
if PORT:
    mcp.auth = build_occ_auth(api)


def _agent_token(audit: str) -> str | None:
    """The logged-in CS agent's own OCC token, or None without an agent session."""
    token = get_access_token()
    if token is None:
        return None
    agent = token.claims.get("user_name") or token.claims.get("sub")
    print(f"{audit} agent={agent!r}", flush=True)
    return token.token


@mcp.tool
def get_products(
    search: str | None = None,
    fields: str | None = None,
    page_size: int | None = None,
    lang: str | None = None,
    curr: str | None = None,
) -> dict:
    """Search or list products.

    Args:
        search: Optional free-text search term.
        fields: Optional OCC field selector override.
        page_size: Optional page size override (default 12).
        lang: Optional language code override (default "en").
        curr: Optional currency code override (default "USD").
    """
    return api.get_products(search=search, fields=fields, page_size=page_size, lang=lang, curr=curr)


@mcp.tool
def get_products_by_category(
    category_id: str,
    fields: str | None = None,
    page_size: int | None = None,
    lang: str | None = None,
    curr: str | None = None,
) -> dict:
    """List products in a category.

    Args:
        category_id: The category code to filter products by.
        fields: Optional OCC field selector override.
        page_size: Optional page size override (default 12).
        lang: Optional language code override (default "en").
        curr: Optional currency code override (default "USD").
    """
    return api.get_products_by_category(
        category_id, fields=fields, page_size=page_size, lang=lang, curr=curr
    )


@mcp.tool
def get_product_details(
    product_code: str,
    fields: str | None = None,
    lang: str | None = None,
    curr: str | None = None,
) -> dict:
    """Get a single product's details (PDP).

    Args:
        product_code: The product code.
        fields: Optional OCC field selector override (default "FULL").
        lang: Optional language code override (default "en").
        curr: Optional currency code override (default "USD").
    """
    return api.get_product_details(product_code, fields=fields, lang=lang, curr=curr)


@mcp.tool
def get_product_stock(product_code: str) -> dict:
    """Get a product's real-time stock/availability.

    Args:
        product_code: The product code.
    """
    return api.get_product_stock(product_code)


@mcp.tool
def get_customer_orders(
    email: str,
    fields: str | None = None,
    page_size: int | None = None,
    current_page: int | None = None,
    sort: str | None = None,
) -> dict:
    """Get a customer's order history, authorized as the logged-in CS agent.

    Assumes the customer's Commerce user ID is their email address.

    Args:
        email: The customer's email address.
        fields: Optional OCC field selector override (default "FULL").
        page_size: Optional page size override (default 12).
        current_page: Optional zero-based page index.
        sort: Optional OCC sort key.
    """
    return api.get_customer_orders(
        email,
        agent_token=_agent_token(f"get_customer_orders email={email!r}"),
        fields=fields, page_size=page_size, current_page=current_page, sort=sort,
    )


@mcp.tool
def get_order_details(email: str, order_id: str, fields: str | None = None) -> dict:
    """Get a single order's full details, authorized as the logged-in CS agent.

    Assumes the customer's Commerce user ID is their email address.

    Args:
        email: The email address of the customer who placed the order.
        order_id: The order code.
        fields: Optional OCC field selector override (default "FULL").
    """
    return api.get_order_details(
        email, order_id,
        agent_token=_agent_token(f"get_order_details email={email!r} order_id={order_id!r}"),
        fields=fields,
    )


if __name__ == "__main__":
    if PORT:
        mcp.run(transport="http", host="0.0.0.0", port=int(PORT))
    else:
        mcp.run()
