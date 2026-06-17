"""
HTTP client for Microsoft Dynamics 365 Business Central API.

Handles:
- Automatic token refresh on 401 errors
- Retry with exponential backoff
- Rate limit handling (429 errors)
- Pagination for list endpoints
"""

from __future__ import annotations

import logging
import os
import re
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Iterator, List, Optional
from urllib.parse import urljoin

import httpx

from .oauth import get_valid_access_token

logger = logging.getLogger(__name__)

# API Configuration
DEFAULT_API_VERSION = "v2.0"
DEFAULT_TIMEOUT = 30.0
MAX_RETRIES = 3
RETRY_BACKOFF_FACTOR = 2.0
INITIAL_RETRY_DELAY = 1.0

# Security: Validation patterns for SSRF prevention
# UUID/GUID pattern (Azure AD tenant IDs are GUIDs)
_UUID_PATTERN = re.compile(
    r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$",
    re.IGNORECASE,
)

# Environment name pattern (alphanumeric, hyphens, underscores only)
# Valid examples: Production, Sandbox, Dev-Test, my_environment
_ENVIRONMENT_PATTERN = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_-]{0,49}$")

# OData datetime pattern for filter validation (ISO 8601 format)
_ODATA_DATETIME_PATTERN = re.compile(
    r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$"
)


def _validate_tenant_id(tenant_id: str) -> str:
    """
    Validate tenant_id is a valid GUID to prevent SSRF attacks.

    Args:
        tenant_id: Azure AD tenant ID.

    Returns:
        Validated tenant ID.

    Raises:
        ValueError: If tenant_id is not a valid GUID.
    """
    if not tenant_id:
        raise ValueError("Tenant ID is required")

    tenant_id = tenant_id.strip()
    if not _UUID_PATTERN.match(tenant_id):
        raise ValueError(
            f"Invalid tenant ID format. Expected UUID/GUID, got: {tenant_id[:20]}..."
            if len(tenant_id) > 20
            else f"Invalid tenant ID format. Expected UUID/GUID, got: {tenant_id}"
        )
    return tenant_id


def _validate_environment_name(environment: str) -> str:
    """
    Validate environment name to prevent SSRF attacks.

    Only allows alphanumeric characters, hyphens, and underscores.

    Args:
        environment: BC environment name.

    Returns:
        Validated environment name.

    Raises:
        ValueError: If environment name contains invalid characters.
    """
    if not environment:
        return "Production"  # Default value

    environment = environment.strip()
    if not _ENVIRONMENT_PATTERN.match(environment):
        raise ValueError(
            f"Invalid environment name. Only alphanumeric, hyphens, and underscores allowed: {environment[:30]}"
        )
    return environment


def _format_odata_datetime(dt: datetime) -> str:
    """
    Safely format a datetime for OData filter to prevent injection.

    Args:
        dt: Datetime object to format.

    Returns:
        ISO 8601 formatted string safe for OData filters.

    Raises:
        ValueError: If datetime cannot be formatted safely.
    """
    if not isinstance(dt, datetime):
        raise ValueError("Expected datetime object")

    # Format to ISO 8601 with explicit UTC timezone
    formatted = dt.strftime("%Y-%m-%dT%H:%M:%SZ")

    # Double-check the output matches expected pattern (defense in depth)
    if not _ODATA_DATETIME_PATTERN.match(formatted):
        raise ValueError(f"Datetime format validation failed: {formatted}")

    return formatted


class DynamicsAPIError(Exception):
    """Base exception for Dynamics API errors."""

    def __init__(
        self,
        message: str,
        status_code: Optional[int] = None,
        response_body: Optional[Dict] = None,
    ):
        super().__init__(message)
        self.status_code = status_code
        self.response_body = response_body


class DynamicsAuthError(DynamicsAPIError):
    """Authentication/authorization error (401/403)."""

    pass


class DynamicsRateLimitError(DynamicsAPIError):
    """Rate limit exceeded (429)."""

    def __init__(self, message: str, retry_after: Optional[int] = None):
        super().__init__(message, status_code=429)
        self.retry_after = retry_after


class DynamicsNotFoundError(DynamicsAPIError):
    """Resource not found (404)."""

    pass


class DynamicsAPIClient:
    """
    HTTP client for Business Central API.

    Usage:
        client = DynamicsAPIClient(processor_id="...", owner_id="...")
        companies = client.list_companies()
        vendors = client.list_vendors(company_id="...")
    """

    def __init__(
        self,
        processor_id: str,
        owner_id: Optional[str] = None,
        *,
        use_service_role: bool = False,
        timeout: float = DEFAULT_TIMEOUT,
    ):
        """
        Initialize API client.

        Args:
            processor_id: Processor UUID.
            owner_id: Owner UUID (optional for service role).
            use_service_role: Use service role for token retrieval.
            timeout: Request timeout in seconds.
        """
        self.processor_id = processor_id
        self.owner_id = owner_id
        self.use_service_role = use_service_role
        self.timeout = timeout

        # Will be set on first request
        self._config: Optional[Dict] = None
        self._http_client: Optional[httpx.Client] = None

    def _get_http_client(self) -> httpx.Client:
        """Get or create HTTP client."""
        if self._http_client is None:
            self._http_client = httpx.Client(
                timeout=self.timeout,
                http2=False,  # Disable HTTP/2 for Windows compatibility
            )
        return self._http_client

    def close(self):
        """Close HTTP client."""
        if self._http_client:
            self._http_client.close()
            self._http_client = None

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.close()

    def _get_config(self) -> Dict[str, Any]:
        """Get dynamics config for this processor."""
        if self._config is None:
            from .config import get_dynamics_config, get_dynamics_config_by_processor

            if self.use_service_role:
                self._config = get_dynamics_config_by_processor(
                    self.processor_id, use_service_role=True
                )
            else:
                self._config = get_dynamics_config(
                    processor_id=self.processor_id, owner_id=self.owner_id
                )

            if not self._config:
                raise DynamicsAuthError("Dynamics configuration not found")

        return self._config

    @property
    def base_url(self) -> str:
        """
        Get BC API base URL.

        Format: https://api.businesscentral.dynamics.com/v2.0/{tenant}/{environment}/api/v2.0/

        Security: Validates tenant_id and environment_name to prevent SSRF attacks.
        """
        config = self._get_config()

        base = os.getenv("BC_API_BASE_URL", "https://api.businesscentral.dynamics.com")
        version = os.getenv("BC_API_VERSION", DEFAULT_API_VERSION)

        # Security: Validate tenant_id is a valid GUID (prevents SSRF)
        raw_tenant = config.get("tenant_id", "")
        try:
            tenant = _validate_tenant_id(raw_tenant)
        except ValueError as e:
            raise DynamicsAuthError(f"Invalid tenant configuration: {e}")

        # Security: Validate environment name (prevents SSRF)
        raw_environment = config.get("environment_name", "Production")
        try:
            environment = _validate_environment_name(raw_environment)
        except ValueError as e:
            raise DynamicsAuthError(f"Invalid environment configuration: {e}")

        return f"{base}/{version}/{tenant}/{environment}/api/{version}/"

    def _get_access_token(self) -> str:
        """Get valid access token, refreshing if needed."""
        token = get_valid_access_token(
            processor_id=self.processor_id,
            owner_id=self.owner_id,
            use_service_role=self.use_service_role,
        )

        if not token:
            raise DynamicsAuthError("Failed to get access token")

        return token

    def _make_request(
        self,
        method: str,
        endpoint: str,
        *,
        params: Optional[Dict] = None,
        json_data: Optional[Dict] = None,
        retry_count: int = 0,
    ) -> httpx.Response:
        """
        Make HTTP request with retry and auth handling.

        Args:
            method: HTTP method (GET, POST, PATCH, DELETE).
            endpoint: API endpoint (relative to base_url).
            params: Query parameters.
            json_data: JSON body for POST/PATCH.
            retry_count: Current retry attempt.

        Returns:
            HTTP response.

        Raises:
            DynamicsAPIError: On API errors.
        """
        url = urljoin(self.base_url, endpoint.lstrip("/"))
        token = self._get_access_token()

        headers = {
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        }

        client = self._get_http_client()

        try:
            response = client.request(
                method=method,
                url=url,
                headers=headers,
                params=params,
                json=json_data,
            )

            # Handle specific status codes
            if response.status_code == 401:
                # Token expired - refresh and retry once
                if retry_count < 1:
                    # Clear cached config to force token refresh
                    self._config = None
                    return self._make_request(
                        method, endpoint, params=params, json_data=json_data, retry_count=1
                    )
                raise DynamicsAuthError("Authentication failed", status_code=401)

            if response.status_code == 403:
                raise DynamicsAuthError("Access denied", status_code=403)

            if response.status_code == 404:
                raise DynamicsNotFoundError("Resource not found", status_code=404)

            if response.status_code == 429:
                retry_after = response.headers.get("Retry-After")
                retry_seconds = int(retry_after) if retry_after else 60

                if retry_count < MAX_RETRIES:
                    logger.warning(f"Rate limited, retrying after {retry_seconds}s")
                    time.sleep(min(retry_seconds, 120))  # Cap at 2 minutes
                    return self._make_request(
                        method, endpoint, params=params, json_data=json_data, retry_count=retry_count + 1
                    )

                raise DynamicsRateLimitError(
                    "Rate limit exceeded", retry_after=retry_seconds
                )

            if response.status_code >= 500:
                # Server error - retry with backoff
                if retry_count < MAX_RETRIES:
                    delay = INITIAL_RETRY_DELAY * (RETRY_BACKOFF_FACTOR ** retry_count)
                    logger.warning(f"Server error {response.status_code}, retrying in {delay}s")
                    time.sleep(delay)
                    return self._make_request(
                        method, endpoint, params=params, json_data=json_data, retry_count=retry_count + 1
                    )

                raise DynamicsAPIError(
                    f"Server error: {response.status_code}",
                    status_code=response.status_code,
                )

            if response.status_code >= 400:
                try:
                    error_body = response.json()
                except Exception:
                    error_body = {"raw": response.text}

                raise DynamicsAPIError(
                    f"API error: {response.status_code}",
                    status_code=response.status_code,
                    response_body=error_body,
                )

            return response

        except httpx.TimeoutException as e:
            if retry_count < MAX_RETRIES:
                delay = INITIAL_RETRY_DELAY * (RETRY_BACKOFF_FACTOR ** retry_count)
                logger.warning(f"Request timeout, retrying in {delay}s")
                time.sleep(delay)
                return self._make_request(
                    method, endpoint, params=params, json_data=json_data, retry_count=retry_count + 1
                )
            raise DynamicsAPIError(f"Request timeout: {e}") from e

        except httpx.RequestError as e:
            raise DynamicsAPIError(f"Request failed: {e}") from e

    def get(
        self,
        endpoint: str,
        params: Optional[Dict] = None,
    ) -> Dict[str, Any]:
        """
        Make GET request.

        Args:
            endpoint: API endpoint.
            params: Query parameters.

        Returns:
            JSON response as dict.
        """
        response = self._make_request("GET", endpoint, params=params)
        return response.json()

    def post(
        self,
        endpoint: str,
        data: Dict[str, Any],
    ) -> Dict[str, Any]:
        """
        Make POST request.

        Args:
            endpoint: API endpoint.
            data: JSON body.

        Returns:
            JSON response as dict.
        """
        response = self._make_request("POST", endpoint, json_data=data)
        return response.json()

    def patch(
        self,
        endpoint: str,
        data: Dict[str, Any],
    ) -> Dict[str, Any]:
        """
        Make PATCH request.

        Args:
            endpoint: API endpoint.
            data: JSON body.

        Returns:
            JSON response as dict.
        """
        response = self._make_request("PATCH", endpoint, json_data=data)
        return response.json()

    def delete(self, endpoint: str) -> bool:
        """
        Make DELETE request.

        Args:
            endpoint: API endpoint.

        Returns:
            True if successful.
        """
        response = self._make_request("DELETE", endpoint)
        return response.status_code in (200, 204)

    def get_raw(self, endpoint: str) -> str:
        """
        Make GET request and return raw text response.

        Used for $metadata endpoint which returns XML.

        Args:
            endpoint: API endpoint.

        Returns:
            Raw response text.
        """
        response = self._make_request("GET", endpoint)
        return response.text

    # ==========================================================================
    # Companies
    # ==========================================================================

    def list_companies(self) -> List[Dict[str, Any]]:
        """
        List all companies in the BC environment.

        Returns:
            List of company objects with id, name, etc.
        """
        result = self.get("companies")
        return result.get("value", [])

    # ==========================================================================
    # Vendors
    # ==========================================================================

    def list_vendors(
        self,
        company_id: str,
        *,
        modified_after: Optional[datetime] = None,
        top: int = 100,
        skip: int = 0,
    ) -> List[Dict[str, Any]]:
        """
        List vendors in a company.

        Args:
            company_id: Company UUID.
            modified_after: Filter by modification date.
            top: Maximum results per page.
            skip: Number of results to skip.

        Returns:
            List of vendor objects.
        """
        endpoint = f"companies({company_id})/vendors"
        params = {"$top": top, "$skip": skip}

        if modified_after:
            # Security: Use validated datetime formatting to prevent OData injection
            filter_date = _format_odata_datetime(modified_after)
            params["$filter"] = f"lastModifiedDateTime gt {filter_date}"

        result = self.get(endpoint, params=params)
        return result.get("value", [])

    def get_all_vendors(
        self,
        company_id: str,
        *,
        modified_after: Optional[datetime] = None,
        max_vendors: int = 10000,
    ) -> Iterator[Dict[str, Any]]:
        """
        Get all vendors with automatic pagination.

        Includes a safety limit to prevent memory/timeout issues with
        extremely large vendor lists.

        Args:
            company_id: Company UUID.
            modified_after: Filter by modification date.
            max_vendors: Maximum number of vendors to retrieve (default 10000).
                        Set to 0 for unlimited (use with caution).

        Yields:
            Vendor objects.
        """
        skip = 0
        page_size = 100
        total_yielded = 0

        while True:
            vendors = self.list_vendors(
                company_id,
                modified_after=modified_after,
                top=page_size,
                skip=skip,
            )

            if not vendors:
                break

            for vendor in vendors:
                # Check limit before yielding
                if max_vendors > 0 and total_yielded >= max_vendors:
                    logger.warning(
                        f"Reached max_vendors limit ({max_vendors}). "
                        f"Some vendors may not be synced. Consider using modified_after filter."
                    )
                    return

                yield vendor
                total_yielded += 1

            if len(vendors) < page_size:
                break

            skip += page_size

    def get_vendor(self, company_id: str, vendor_id: str) -> Dict[str, Any]:
        """
        Get a single vendor by ID.

        Args:
            company_id: Company UUID.
            vendor_id: Vendor UUID.

        Returns:
            Vendor object.
        """
        endpoint = f"companies({company_id})/vendors({vendor_id})"
        return self.get(endpoint)

    # ==========================================================================
    # Purchase Invoices
    # ==========================================================================

    def create_purchase_invoice(
        self,
        company_id: str,
        invoice_data: Dict[str, Any],
    ) -> Dict[str, Any]:
        """
        Create a new purchase invoice.

        Args:
            company_id: Company UUID.
            invoice_data: Invoice data (vendorNumber, invoiceDate, etc.).

        Returns:
            Created invoice object.
        """
        endpoint = f"companies({company_id})/purchaseInvoices"
        return self.post(endpoint, invoice_data)

    def add_purchase_invoice_line(
        self,
        company_id: str,
        invoice_id: str,
        line_data: Dict[str, Any],
    ) -> Dict[str, Any]:
        """
        Add a line to a purchase invoice.

        Args:
            company_id: Company UUID.
            invoice_id: Invoice UUID.
            line_data: Line data (description, quantity, etc.).

        Returns:
            Created line object.
        """
        endpoint = f"companies({company_id})/purchaseInvoices({invoice_id})/purchaseInvoiceLines"
        return self.post(endpoint, line_data)

    def post_purchase_invoice(
        self,
        company_id: str,
        invoice_id: str,
    ) -> Dict[str, Any]:
        """
        Post (finalize) a purchase invoice.

        Args:
            company_id: Company UUID.
            invoice_id: Invoice UUID.

        Returns:
            Posted invoice object.
        """
        endpoint = f"companies({company_id})/purchaseInvoices({invoice_id})/Microsoft.NAV.post"
        return self.post(endpoint, {})

    def get_purchase_invoice(
        self,
        company_id: str,
        invoice_id: str,
    ) -> Dict[str, Any]:
        """
        Get a purchase invoice by ID.

        Args:
            company_id: Company UUID.
            invoice_id: Invoice UUID.

        Returns:
            Invoice object.
        """
        endpoint = f"companies({company_id})/purchaseInvoices({invoice_id})"
        return self.get(endpoint)

    # ==========================================================================
    # Webhook Subscriptions
    # ==========================================================================

    def create_subscription(
        self,
        company_id: str,
        resource: str,
        notification_url: str,
        client_state: str,
        expiration_days: int = 2,
    ) -> Dict[str, Any]:
        """
        Create a webhook subscription.

        Args:
            company_id: Company UUID.
            resource: Resource to subscribe to (e.g., "vendors").
            notification_url: URL for webhook notifications.
            client_state: Secret for validating notifications.
            expiration_days: Days until subscription expires (max 3).

        Returns:
            Subscription object with subscriptionId.
        """
        expiration = datetime.now(timezone.utc) + timedelta(days=expiration_days)

        endpoint = f"companies({company_id})/subscriptions"
        data = {
            "notificationUrl": notification_url,
            "resource": resource,
            "clientState": client_state,
            "expirationDateTime": expiration.strftime("%Y-%m-%dT%H:%M:%SZ"),
        }

        return self.post(endpoint, data)

    def renew_subscription(
        self,
        subscription_id: str,
        expiration_days: int = 2,
    ) -> Dict[str, Any]:
        """
        Renew a webhook subscription.

        Args:
            subscription_id: Subscription UUID.
            expiration_days: Days until subscription expires (max 3).

        Returns:
            Updated subscription object.
        """
        expiration = datetime.now(timezone.utc) + timedelta(days=expiration_days)

        endpoint = f"subscriptions({subscription_id})"
        data = {
            "expirationDateTime": expiration.strftime("%Y-%m-%dT%H:%M:%SZ"),
        }

        return self.patch(endpoint, data)

    def delete_subscription(self, subscription_id: str) -> bool:
        """
        Delete a webhook subscription.

        Args:
            subscription_id: Subscription UUID.

        Returns:
            True if deleted.
        """
        endpoint = f"subscriptions({subscription_id})"
        return self.delete(endpoint)

    # ==========================================================================
    # Metadata
    # ==========================================================================

    def get_metadata(self) -> str:
        """
        Get API metadata (EDMX/XML schema).

        Used to discover available fields including custom extensions.

        Security: Validates tenant_id and environment_name to prevent SSRF attacks.

        Returns:
            Raw XML metadata.
        """
        config = self._get_config()
        base = os.getenv("BC_API_BASE_URL", "https://api.businesscentral.dynamics.com")
        version = os.getenv("BC_API_VERSION", DEFAULT_API_VERSION)

        # Security: Validate tenant_id is a valid GUID (prevents SSRF)
        raw_tenant = config.get("tenant_id", "")
        try:
            tenant = _validate_tenant_id(raw_tenant)
        except ValueError as e:
            raise DynamicsAuthError(f"Invalid tenant configuration: {e}")

        # Security: Validate environment name (prevents SSRF)
        raw_environment = config.get("environment_name", "Production")
        try:
            environment = _validate_environment_name(raw_environment)
        except ValueError as e:
            raise DynamicsAuthError(f"Invalid environment configuration: {e}")

        # $metadata endpoint is at the API root, not under /api/v2.0/
        url = f"{base}/{version}/{tenant}/{environment}/api/{version}/$metadata"

        token = self._get_access_token()
        headers = {"Authorization": f"Bearer {token}"}

        client = self._get_http_client()
        response = client.get(url, headers=headers)

        if response.status_code != 200:
            raise DynamicsAPIError(
                f"Failed to get metadata: {response.status_code}",
                status_code=response.status_code,
            )

        return response.text
