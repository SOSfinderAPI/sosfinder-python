"""A small client for the SOSfinder API. Standard library only."""

from __future__ import annotations

import json
import os
import random
import re
import socket
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Dict, Iterable, Mapping, Optional, Union

from .errors import (
    APIError,
    AuthenticationError,
    InvalidRequestError,
    PaymentRequiredError,
    RateLimitError,
)

__version__ = "0.1.0"

DEFAULT_BASE_URL = "https://api.sosfinder.com"


class Response(Dict[str, Any]):
    """The API's JSON answer: a plain dict, plus the credit headers.

    ``credits_charged`` and ``credits_remaining`` are None on calls that need
    no key.
    """

    status: int = 200
    credits_charged: Optional[int] = None
    credits_remaining: Optional[int] = None


class SOSfinder:
    """Client for https://api.sosfinder.com.

    Get a key at https://www.sosfinder.com/signup, then pass it as ``api_key``
    or set the ``SOS_API_KEY`` environment variable. ``ucc_states()`` and
    ``sanctions_lists()`` work without a key.
    """

    def __init__(
        self,
        api_key: Optional[str] = None,
        *,
        base_url: str = DEFAULT_BASE_URL,
        timeout: float = 120.0,
        max_retries: int = 2,
    ):
        self._api_key = api_key or os.environ.get("SOS_API_KEY")
        self._base_url = base_url.rstrip("/")
        self._timeout = timeout
        self._max_retries = max(0, max_retries)
        self._ssl = _ssl_context()

    def __repr__(self) -> str:  # never print the key
        return f"SOSfinder(base_url={self._base_url!r})"

    # -- Lookups -----------------------------------------------------------

    def search(self, state: str, business_name: str, *, by: str = "name") -> Response:
        """Search a state's business registry. 1 credit.

        ``bestMatch`` is the top record (or None) and ``results`` lists it
        first, then similar names. To look up one record by its registry ID,
        set ``by`` to the state's ID field, such as "documentNumber" in
        Florida or "entityId" in Colorado.
        """
        params = {"state": state, "business_name": business_name}
        if by != "name":
            params["by"] = by
        return self._request("GET", "/search", params=params)

    def search_ucc(
        self,
        state: str,
        value: str,
        *,
        by: str = "debtor",
        debtor_type: str = "organization",
        include_lapsed: bool = False,
        limit: int = 25,
    ) -> Response:
        """Search UCC liens by debtor, securedParty or fileNumber. 1 credit.

        A UCC-1 against a company is filed where the company was formed, so
        search that state. ``ucc_states()`` lists what each state can search.
        """
        return self._request(
            "GET",
            "/ucc/search",
            params={
                "state": state,
                "value": value,
                "by": by,
                "debtor_type": debtor_type,
                "include_lapsed": "true" if include_lapsed else "false",
                "limit": str(limit),
            },
        )

    def screen_sanctions(
        self,
        name: str,
        *,
        type: Optional[str] = None,
        lists: Union[str, Iterable[str], None] = None,
        min_score: Optional[float] = None,
        date_of_birth: Optional[str] = None,
        limit: Optional[int] = None,
    ) -> Response:
        """Screen a business or person against US, UN and UK lists. 1 credit.

        Hits are potential matches for a person to review. If ``complete`` is
        False a list couldn't be loaded: that isn't a clean result, and it
        isn't charged. Run it again.
        """
        if lists is not None and not isinstance(lists, str):
            lists = list(lists)
        return self._request(
            "POST",
            "/sanctions/screen",
            body={
                "name": name,
                "type": type,
                "lists": lists,
                "minScore": min_score,
                "dateOfBirth": date_of_birth,
                "limit": limit,
            },
        )

    def verify_business(
        self,
        name: str,
        state: str,
        *,
        address: Union[str, Mapping[str, str], None] = None,
        people: Optional[Iterable[str]] = None,
    ) -> Response:
        """Run a KYB report. 5 or 8 credits, depending on the state.

        Checks registration, standing, the name, address and people you give,
        UCC liens and sanctions, then sums them up as clear, review or fail in
        ``summary``. Usually takes 5 to 60 seconds.
        """
        return self._request(
            "POST",
            "/kyb/verify",
            body={
                "name": name,
                "state": state,
                "address": address,
                "people": list(people) if people is not None else None,
            },
        )

    # -- Free calls --------------------------------------------------------

    def usage(self) -> Response:
        """Your plan, credits left and overage. Free."""
        return self._request("GET", "/usage")

    def ucc_states(self) -> Response:
        """The states UCC search covers. Free, no key needed."""
        return self._request("GET", "/ucc/states", auth=False)

    def sanctions_lists(self) -> Response:
        """The sanctions lists screened, with entry counts. Free, no key needed."""
        return self._request("GET", "/sanctions/lists", auth=False)

    # -- Transport ---------------------------------------------------------

    def _request(
        self,
        method: str,
        path: str,
        *,
        params: Optional[Mapping[str, str]] = None,
        body: Optional[Mapping[str, Any]] = None,
        auth: bool = True,
    ) -> Response:
        headers = {"accept": "application/json", "user-agent": f"sosfinder-python/{__version__}"}
        if auth:
            if not self._api_key:
                raise AuthenticationError(
                    "No API key. Set SOS_API_KEY or pass api_key=. "
                    "Get one at https://www.sosfinder.com/signup"
                )
            headers["x-api-key"] = self._api_key
        data = None
        if body is not None:
            headers["content-type"] = "application/json"
            data = json.dumps({k: v for k, v in body.items() if v is not None}).encode()
        url = self._base_url + path
        if params:
            url += "?" + urllib.parse.urlencode(params)

        attempt = 0
        while True:
            request = urllib.request.Request(url, data=data, headers=headers, method=method)
            try:
                with urllib.request.urlopen(
                    request, timeout=self._timeout, context=self._ssl
                ) as reply:
                    return _read(reply.status, reply.headers, reply.read())
            except urllib.error.HTTPError as err:
                error = _http_error(err.code, err.read())
                retry = err.code >= 500 or isinstance(error, RateLimitError)
            except (urllib.error.URLError, OSError) as err:
                reason = getattr(err, "reason", err)
                error = APIError(f"Couldn't reach SOSfinder: {reason}")
                # A timeout may mean the lookup ran and was charged, so only
                # retry when the request can't have arrived.
                retry = isinstance(reason, (ConnectionRefusedError, socket.gaierror))
            if not retry or attempt >= self._max_retries:
                raise error
            time.sleep(_backoff(attempt))
            attempt += 1


def _backoff(attempt: int) -> float:
    return 1.5 * 2**attempt + random.random() / 2


def _ssl_context() -> ssl.SSLContext:
    """Use certifi's certificates when installed: some Python builds ship none."""
    try:
        import certifi  # type: ignore[import-not-found]
    except ImportError:
        return ssl.create_default_context()
    return ssl.create_default_context(cafile=certifi.where())


def _read(status: int, headers: Any, raw: bytes) -> Response:
    data = _json(raw)
    if not isinstance(data, dict):
        raise APIError("SOSfinder sent an answer that isn't JSON", status, raw[:500])
    # Input mistakes such as an unsupported state answer 200 with ErrorMessage.
    if data.get("ErrorMessage"):
        raise InvalidRequestError(str(data["ErrorMessage"]), status, data)
    result = Response(data)
    result.status = status
    result.credits_charged = _int(headers.get("x-credits-charged"))
    result.credits_remaining = _int(headers.get("x-credits-remaining"))
    return result


def _http_error(status: int, raw: bytes) -> Exception:
    body = _json(raw)
    message = _message(body) or f"SOSfinder answered HTTP {status}"
    if status == 401:
        return AuthenticationError(message, status, body)
    if status == 429 or (status == 402 and re.search("rate limit", message, re.I)):
        return RateLimitError(message, status, body)
    if status == 402:
        return PaymentRequiredError(message, status, body)
    if status < 500:
        return InvalidRequestError(message, status, body)
    return APIError(message, status, body)


def _message(body: Any) -> Optional[str]:
    if not isinstance(body, dict):
        return None
    for key in ("error", "ErrorMessage", "message"):
        if isinstance(body.get(key), str):
            return body[key]
    detail = body.get("detail")
    if isinstance(detail, list):
        parts = [
            f"{'.'.join(str(x) for x in d.get('loc', [])[1:])}: {d.get('msg')}"
            for d in detail
            if isinstance(d, dict)
        ]
        return "; ".join(parts) or None
    return detail if isinstance(detail, str) else None


def _json(raw: bytes) -> Any:
    try:
        return json.loads(raw)
    except ValueError:
        return None


def _int(value: Optional[str]) -> Optional[int]:
    try:
        return int(float(value)) if value is not None else None
    except ValueError:
        return None
