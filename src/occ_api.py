"""SAP Commerce Cloud OCC v2 backend."""
import os
import time
from urllib.parse import quote

import httpx
from fastmcp.exceptions import ToolError

REQUIRED_ENV = ("OCC_BASE_URL", "OCC_CLIENT_ID", "OCC_CLIENT_SECRET", "OCC_BASE_SITE_ID", "WEBSITE_URL")

SEARCH_FIELDS = (
    "products(code,name,summary,configurable,configuratorType,multidimensional,"
    "price(FULL),images(DEFAULT),stock(FULL),averageRating,variantOptions,baseProduct,"
    "priceRange(maxPrice(formattedValue),minPrice(formattedValue))),"
    "facets,breadcrumbs,pagination(DEFAULT),sorts(DEFAULT),freeTextSearch,"
    "currentQuery,keywordRedirectUrl"
)
PAGE_SIZE = 12
LANG = "en"
CURR = "USD"


def _q(value: str) -> str:
    """Escape a value for use as a URL path segment."""
    return quote(str(value), safe="")


def _check(resp: httpx.Response) -> dict:
    # Include OCC's body: it carries the real reason (invalid_client, 403 not
    # allowed for this customer, 404 no such order, ...).
    if resp.is_error:
        raise ToolError(f"OCC {resp.url.path} failed ({resp.status_code}): {resp.text}")
    return resp.json()


def _absolutize_urls(node, *, media_base: str, website_base: str) -> None:
    """Rewrite OCC's host-relative 'url' fields in place to absolute URLs.

    Media DTOs (recognizable by a "format"/"imageType" sibling) resolve against
    the OCC host; every other link (PDP, category, ...) resolves against the
    storefront host, which is usually a different host.
    """
    if isinstance(node, dict):
        url = node.get("url")
        if isinstance(url, str) and url.startswith("/"):
            is_media = "format" in node or "imageType" in node
            node["url"] = (media_base if is_media else website_base) + url
        for value in node.values():
            _absolutize_urls(value, media_base=media_base, website_base=website_base)
    elif isinstance(node, list):
        for item in node:
            _absolutize_urls(item, media_base=media_base, website_base=website_base)


class OccApi:
    """Calls OCC v2 with a cached client_credentials token, or with a CS agent's
    own token for the order endpoints."""

    def __init__(self):
        missing = [name for name in REQUIRED_ENV if not os.getenv(name)]
        if missing:
            raise RuntimeError(f"Missing required environment variable(s): {', '.join(missing)}")

        self.base_url = os.environ["OCC_BASE_URL"].rstrip("/")
        self.token_url = f"{self.base_url}/authorizationserver/oauth/token"
        self.client_id = os.environ["OCC_CLIENT_ID"]
        self.client_secret = os.environ["OCC_CLIENT_SECRET"]
        self._website_url = os.environ["WEBSITE_URL"].rstrip("/")
        self._site_url = f"{self.base_url}/occ/v2/{os.environ['OCC_BASE_SITE_ID']}"
        self._scope = os.getenv("OCC_SCOPE")
        self._http = httpx.Client(timeout=30.0, headers={"Accept": "application/json"})
        self._token: str | None = None
        self._token_expires_at = 0.0

    def _service_token(self) -> str:
        if self._token and time.monotonic() < self._token_expires_at - 30:
            return self._token
        data = {"grant_type": "client_credentials"}
        if self._scope:
            data["scope"] = self._scope
        payload = _check(self._http.post(
            self.token_url, data=data, auth=(self.client_id, self.client_secret)
        ))
        self._token = payload["access_token"]
        self._token_expires_at = time.monotonic() + (payload.get("expires_in") or 300)
        return self._token

    def _get(self, path: str, params: dict, *, token: str | None = None) -> dict:
        data = _check(self._http.get(
            self._site_url + path,
            params=params,
            headers={"Authorization": f"Bearer {token or self._service_token()}"},
        ))
        _absolutize_urls(data, media_base=self.base_url, website_base=self._website_url)
        return data

    def _search(self, query: str | None, fields, page_size, lang, curr) -> dict:
        params = {
            "fields": fields or SEARCH_FIELDS,
            "pageSize": page_size or PAGE_SIZE,
            "lang": lang or LANG,
            "curr": curr or CURR,
        }
        if query:
            params["query"] = query
        return self._get("/products/search", params)

    def get_products(self, search=None, fields=None, page_size=None, lang=None, curr=None) -> dict:
        query = f"{search}:relevance" if search else None
        return self._search(query, fields, page_size, lang, curr)

    def get_products_by_category(
        self, category_id, fields=None, page_size=None, lang=None, curr=None
    ) -> dict:
        return self._search(f":relevance:category:{category_id}", fields, page_size, lang, curr)

    def get_product_details(self, product_code, fields=None, lang=None, curr=None) -> dict:
        params = {"fields": fields or "FULL", "lang": lang or LANG, "curr": curr or CURR}
        return self._get(f"/products/{_q(product_code)}", params)

    def get_product_stock(self, product_code) -> dict:
        product = self._get(f"/products/{_q(product_code)}", {"fields": "sapUnit"})
        unit_code = (product.get("sapUnit") or {}).get("code")
        if not unit_code:
            raise ToolError(f"Product '{product_code}' has no sapUnit; cannot resolve stock.")
        data = self._get("/productAvailabilities", {"filters": f"{product_code}:{unit_code}"})
        items = data.get("availabilityItems")
        if not items:
            raise ToolError(f"No stock availability found for product_code '{product_code}'.")
        return items[0]

    # The order endpoints must run as the logged-in CS agent, never under the
    # service token, so OCC enforces that agent's own permissions. Assumes the
    # OOTB B2C convention that a customer's OCC userId is their email.

    def _get_as_agent(self, path: str, params: dict, agent_token: str | None) -> dict:
        if not agent_token:
            raise ToolError("No authenticated agent session; order data requires an agent login.")
        return self._get(path, params, token=agent_token)

    def get_customer_orders(
        self, email, *, agent_token, fields=None, page_size=None, current_page=None, sort=None
    ) -> dict:
        params = {"fields": fields or "FULL", "pageSize": page_size or PAGE_SIZE}
        if current_page is not None:
            params["currentPage"] = current_page
        if sort:
            params["sort"] = sort
        return self._get_as_agent(f"/users/{_q(email)}/orders", params, agent_token)

    def get_order_details(self, email, order_id, *, agent_token, fields=None) -> dict:
        return self._get_as_agent(
            f"/users/{_q(email)}/orders/{_q(order_id)}", {"fields": fields or "FULL"}, agent_token
        )
