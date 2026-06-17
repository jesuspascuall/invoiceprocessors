"""
HTTP client for Factusol Cloud API (API DELSOL).

Handles:
- Automatic re-authentication on 401 errors
- Retry with exponential backoff
- Parsing of Factusol's column/dato response format
"""

from __future__ import annotations

import logging
import os
import time
from datetime import datetime
from typing import Any, Dict, Iterator, List, Optional

import httpx

from .auth import refresh_token

logger = logging.getLogger(__name__)

# API Configuration
DEFAULT_BASE_URL = "https://api.sdelsol.com"
DEFAULT_TIMEOUT = 30.0
MAX_RETRIES = 3
RETRY_BACKOFF_FACTOR = 2.0
INITIAL_RETRY_DELAY = 1.0


class FactusolAPIError(Exception):
    """Base exception for Factusol API errors."""

    def __init__(
        self,
        message: str,
        status_code: Optional[int] = None,
        response_body: Optional[Dict] = None,
    ):
        super().__init__(message)
        self.status_code = status_code
        self.response_body = response_body


class FactusolAuthError(FactusolAPIError):
    """Authentication/authorization error (Unauthorized response)."""

    pass


class FactusolRateLimitError(FactusolAPIError):
    """Rate limit exceeded."""

    def __init__(self, message: str, retry_after: Optional[int] = None):
        super().__init__(message, status_code=429)
        self.retry_after = retry_after


class FactusolNotFoundError(FactusolAPIError):
    """Resource not found."""

    pass


class FactusolAPIClient:
    """
    HTTP client for Factusol API (DELSOL).

    Usage:
        client = FactusolAPIClient(processor_id="...", owner_id="...")
        empresas = client.list_empresas()
        proveedores = client.list_proveedores("2026")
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

    @property
    def base_url(self) -> str:
        """Get Factusol API base URL."""
        return os.getenv("FACTUSOL_API_BASE_URL", DEFAULT_BASE_URL)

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
        """Get factusol config for this processor."""
        if self._config is None:
            from .config import get_factusol_config, get_factusol_config_by_processor

            if self.use_service_role:
                self._config = get_factusol_config_by_processor(
                    self.processor_id, use_service_role=True
                )
            else:
                self._config = get_factusol_config(
                    processor_id=self.processor_id, owner_id=self.owner_id
                )

            if not self._config:
                raise FactusolAuthError("Factusol configuration not found")

        return self._config

    def _get_access_token(self) -> str:
        """Get valid access token."""
        from .auth import ensure_valid_token

        token = ensure_valid_token(
            processor_id=self.processor_id,
            owner_id=self.owner_id,
            use_service_role=self.use_service_role,
        )

        if not token:
            raise FactusolAuthError("Failed to get access token")

        return token

    def _make_request(
        self,
        method: str,
        endpoint: str,
        *,
        json_data: Optional[Dict] = None,
        retry_count: int = 0,
    ) -> Dict[str, Any]:
        """
        Make HTTP request with retry and auth handling.

        Args:
            method: HTTP method (GET, POST).
            endpoint: API endpoint (e.g., "Autenticar", "ConsultarRegistros").
            json_data: JSON body for POST.
            retry_count: Current retry attempt.

        Returns:
            Parsed JSON response.

        Raises:
            FactusolAPIError: On API errors.
        """
        url = f"{self.base_url}/admin/{endpoint}"
        token = self._get_access_token()

        headers = {
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        }

        client = self._get_http_client()

        try:
            if method.upper() == "GET":
                response = client.get(url, headers=headers)
            else:
                response = client.post(url, headers=headers, json=json_data)

            # Parse response
            try:
                data = response.json()
            except Exception:
                raise FactusolAPIError(
                    f"Invalid JSON response: {response.text[:200]}",
                    status_code=response.status_code,
                )

            # Check for Unauthorized
            if data.get("respuesta") == "Unauthorized":
                if retry_count < 1:
                    # Re-authenticate and retry
                    logger.warning("Token expired, re-authenticating...")
                    self._config = None  # Clear cached config
                    refresh_token(
                        self.processor_id,
                        self.owner_id,
                        use_service_role=self.use_service_role,
                    )
                    return self._make_request(
                        method, endpoint, json_data=json_data, retry_count=1
                    )
                raise FactusolAuthError("Authentication failed", response_body=data)

            # Check for errors
            if response.status_code >= 400:
                raise FactusolAPIError(
                    f"API error: {response.status_code}",
                    status_code=response.status_code,
                    response_body=data,
                )

            # Check respuesta field
            if data.get("respuesta") not in ("OK", None):
                error_msg = data.get("respuesta", "Unknown error")
                # Some operations return the ID in respuesta, not "OK"
                # Check if resultado is empty (indicating an error)
                if not data.get("resultado") and error_msg != "OK":
                    raise FactusolAPIError(
                        f"API error: {error_msg}",
                        response_body=data,
                    )

            return data

        except httpx.TimeoutException as e:
            if retry_count < MAX_RETRIES:
                delay = INITIAL_RETRY_DELAY * (RETRY_BACKOFF_FACTOR ** retry_count)
                logger.warning(f"Request timeout, retrying in {delay}s")
                time.sleep(delay)
                return self._make_request(
                    method, endpoint, json_data=json_data, retry_count=retry_count + 1
                )
            raise FactusolAPIError(f"Request timeout: {e}") from e

        except httpx.RequestError as e:
            if retry_count < MAX_RETRIES:
                delay = INITIAL_RETRY_DELAY * (RETRY_BACKOFF_FACTOR ** retry_count)
                logger.warning(f"Request error, retrying in {delay}s: {e}")
                time.sleep(delay)
                return self._make_request(
                    method, endpoint, json_data=json_data, retry_count=retry_count + 1
                )
            raise FactusolAPIError(f"Request failed: {e}") from e

    # ==========================================================================
    # Generic Operations
    # ==========================================================================

    def consultar_registros(
        self,
        ejercicio: str,
        tabla: str,
        columnas: List[str],
        filtro: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """
        Query records from a Factusol table.

        Args:
            ejercicio: Fiscal year (e.g., "2026").
            tabla: Table name (e.g., "F_PRO" for proveedores).
            columnas: List of column names to retrieve.
            filtro: Optional SQL-like filter condition.

        Returns:
            List of records as dicts.
        """
        payload = {
            "ejercicio": ejercicio,
            "tabla": tabla,
            "columnas": columnas,
        }

        if filtro:
            payload["filtro"] = filtro

        response = self._make_request("POST", "ConsultarRegistros", json_data=payload)

        # Parse resultado - it's an array of arrays of {columna, dato}
        resultado = response.get("resultado", [])
        return self._parse_records(resultado)

    def insertar_registro(
        self,
        ejercicio: str,
        tabla: str,
        registro: List[Dict[str, Any]],
    ) -> Dict[str, Any]:
        """
        Insert a record into a Factusol table.

        Args:
            ejercicio: Fiscal year.
            tabla: Table name.
            registro: List of {columna, dato} objects.

        Returns:
            API response.
        """
        payload = {
            "ejercicio": ejercicio,
            "tabla": tabla,
            "registro": registro,
        }

        return self._make_request("POST", "InsertarRegistro", json_data=payload)

    def actualizar_registro(
        self,
        ejercicio: str,
        tabla: str,
        registro: List[Dict[str, Any]],
    ) -> Dict[str, Any]:
        """
        Update a record in a Factusol table.

        Args:
            ejercicio: Fiscal year.
            tabla: Table name.
            registro: List of {columna, dato} objects (must include PK).

        Returns:
            API response.
        """
        payload = {
            "ejercicio": ejercicio,
            "tabla": tabla,
            "registro": registro,
        }

        return self._make_request("POST", "ActualizarRegistro", json_data=payload)

    # ==========================================================================
    # Helpers
    # ==========================================================================

    def _parse_records(self, resultado: Any) -> List[Dict[str, Any]]:
        """
        Parse Factusol's column/dato format into dicts.

        Factusol returns:
        [
            [{"columna": "CODPRO", "dato": "001"}, {"columna": "NOFPRO", "dato": "Acme"}],
            [{"columna": "CODPRO", "dato": "002"}, {"columna": "NOFPRO", "dato": "Beta"}]
        ]

        Returns:
        [
            {"CODPRO": "001", "NOFPRO": "Acme"},
            {"CODPRO": "002", "NOFPRO": "Beta"}
        ]
        """
        if not resultado:
            return []

        records = []
        for row in resultado:
            if isinstance(row, list):
                record = {}
                for item in row:
                    if isinstance(item, dict) and "columna" in item:
                        record[item["columna"]] = item.get("dato")
                if record:
                    records.append(record)

        return records

    def _build_registro(self, data: Dict[str, Any]) -> List[Dict[str, Any]]:
        """
        Convert a dict to Factusol's column/dato format.

        Args:
            data: Dict with field names as keys.

        Returns:
            List of {columna, dato} objects.
        """
        return [
            {"columna": key, "dato": value}
            for key, value in data.items()
            if value is not None
        ]

    def _sanitize_filter_value(self, value: str) -> str:
        """
        Sanitize a value for use in Factusol SQL filter expressions.

        Escapes single quotes to prevent SQL injection in API filters.

        Args:
            value: The raw string value to sanitize.

        Returns:
            Sanitized string safe for SQL filter use.
        """
        if not value:
            return value
        # Escape single quotes by doubling them (SQL standard)
        return str(value).replace("'", "''")

    # ==========================================================================
    # Empresas
    # ==========================================================================

    def list_empresas(self) -> List[Dict[str, Any]]:
        """
        List all empresas (companies) accessible to the user.

        Returns:
            List of empresa objects with CODEMP, NOMEMP.
        """
        # F_EMP is the empresas table
        columnas = ["CODEMP", "NOMEMP"]
        return self.consultar_registros(
            ejercicio=str(datetime.now().year),
            tabla="F_EMP",
            columnas=columnas,
        )

    # ==========================================================================
    # Proveedores
    # ==========================================================================

    def list_proveedores(
        self,
        ejercicio: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """
        List all proveedores (suppliers) from Factusol.

        Args:
            ejercicio: Fiscal year (defaults to current year).

        Returns:
            List of proveedor objects.
        """
        if not ejercicio:
            ejercicio = str(datetime.now().year)

        columnas = [
            "CODPRO",   # Codigo
            "NOFPRO",   # Nombre fiscal
            "NOCPRO",   # Nombre comercial
            "CIFPRO",   # CIF/NIF
            "DOMPRO",   # Domicilio
            "POBPRO",   # Poblacion
            "PROPRO",   # Provincia
            "CPOPRO",   # Codigo postal
            "PAIPRO",   # Pais
            "EMAPRO",   # Email
            "TELPRO",   # Telefono
        ]

        return self.consultar_registros(
            ejercicio=ejercicio,
            tabla="F_PRO",
            columnas=columnas,
        )

    def get_proveedor(
        self,
        codigo_proveedor: str,
        ejercicio: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        """
        Get a single proveedor by code.

        Args:
            codigo_proveedor: Proveedor code (CODPRO).
            ejercicio: Fiscal year.

        Returns:
            Proveedor object or None.
        """
        if not ejercicio:
            ejercicio = str(datetime.now().year)

        columnas = [
            "CODPRO", "NOFPRO", "NOCPRO", "CIFPRO",
            "DOMPRO", "POBPRO", "PROPRO", "CPOPRO",
            "PAIPRO", "EMAPRO", "TELPRO",
        ]

        safe_codigo = self._sanitize_filter_value(codigo_proveedor)
        results = self.consultar_registros(
            ejercicio=ejercicio,
            tabla="F_PRO",
            columnas=columnas,
            filtro=f"CODPRO = '{safe_codigo}'",
        )

        return results[0] if results else None

    # ==========================================================================
    # Facturas Recibidas
    # ==========================================================================

    def create_factura_recibida(
        self,
        ejercicio: str,
        factura_data: Dict[str, Any],
    ) -> Dict[str, Any]:
        """
        Create a new Factura Recibida (purchase invoice) in Factusol.

        Args:
            ejercicio: Fiscal year.
            factura_data: Dict with factura fields (CODPRO, NUMFAR, FECFAR, etc.).

        Returns:
            API response.
        """
        registro = self._build_registro(factura_data)
        return self.insertar_registro(ejercicio, "F_FAR", registro)

    def create_linea_factura(
        self,
        ejercicio: str,
        linea_data: Dict[str, Any],
    ) -> Dict[str, Any]:
        """
        Create a line item for a Factura Recibida.

        Args:
            ejercicio: Fiscal year.
            linea_data: Dict with line fields (NUMFAR, LINLFR, DESLFR, etc.).

        Returns:
            API response.
        """
        registro = self._build_registro(linea_data)
        return self.insertar_registro(ejercicio, "F_LFR", registro)

    def get_factura_recibida(
        self,
        numero_factura: str,
        ejercicio: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        """
        Get a Factura Recibida by number.

        Args:
            numero_factura: Factura number (NUMFAR).
            ejercicio: Fiscal year.

        Returns:
            Factura object or None.
        """
        if not ejercicio:
            ejercicio = str(datetime.now().year)

        columnas = [
            "NUMFAR",   # Numero factura
            "CODPRO",   # Codigo proveedor
            "FECFAR",   # Fecha factura
            "FVCFAR",   # Fecha vencimiento
            "BASFAR",   # Base imponible
            "IVAFAR",   # IVA
            "TOTFAR",   # Total
        ]

        safe_numero = self._sanitize_filter_value(numero_factura)
        results = self.consultar_registros(
            ejercicio=ejercicio,
            tabla="F_FAR",
            columnas=columnas,
            filtro=f"NUMFAR = '{safe_numero}'",
        )

        return results[0] if results else None
