"""Transport and source diagnostics for the local SpiderFoot adaptation."""
import errno
import re
import socket
from urllib.parse import urlsplit

import requests

from requests.exceptions import ProxyError, RequestException, SSLError, Timeout

ONION_PROXY = "socks5h://10.77.0.1:9050"


def transport_state(error):
    pending = [error]
    seen = set()
    proxy_error = False
    tcp_error = False
    while pending:
        part = pending.pop()
        if not isinstance(part, BaseException) or id(part) in seen:
            continue
        seen.add(id(part))
        if isinstance(part, socket.gaierror):
            return "DNS_ERROR"
        if isinstance(part, OSError) and part.errno in (errno.EPERM, errno.EACCES):
            return "NETWORK_BLOCKED"
        proxy_error |= isinstance(part, ProxyError) or any(
            cls.__module__ == "socks" for cls in type(part).__mro__
        )
        tcp_error |= isinstance(part, ConnectionError)
        pending.extend((*part.args, part.__cause__, part.__context__, getattr(part, "reason", None)))
    if proxy_error:
        return "SOCKS_ERROR"
    if isinstance(error, SSLError):
        return "TLS_ERROR"
    if isinstance(error, Timeout):
        return "TIMEOUT"
    if tcp_error:
        return "TCP_ERROR"
    if isinstance(error, RequestException):
        return "NETWORK_ERROR_INDETERMINATE"
    return "MODULE_ERROR"


def response_state(response, *, require_body=True):
    if not response:
        return "NETWORK_ERROR_INDETERMINATE"
    if response.get("diagnostic"):
        return response["diagnostic"]
    code = str(response.get("code"))
    if code == "429":
        return "RATE_LIMITED"
    if code in {"404", "410", "502", "503", "504"}:
        return "SOURCE_UNAVAILABLE"
    if not (len(code) == 3 and code.isascii() and code.isdecimal()):
        return "NETWORK_ERROR_INDETERMINATE"
    if not 200 <= int(code) <= 299:
        return "HTTP_ERROR"
    if require_body and not response.get("content"):
        return "PARSING_ERROR"
    return None


def report_failure(module, source, response):
    state = response_state(response)
    if state is None:
        return False
    code = str((response or {}).get("code"))
    detail = f" HTTP {code}" if len(code) == 3 and code.isascii() and code.isdecimal() else ""
    module.error(f"{state} {source}{detail}")
    return True


def fetch_onion(url, *, timeout, useragent):
    """Send the name to Tor over SOCKS5h. Refuse redirects and environment proxies."""
    try:
        parts = urlsplit(url)
    except ValueError:
        return {"diagnostic": "UNSUPPORTED_TARGET", "content": None}
    if (parts.scheme not in {"http", "https"}
            or not re.fullmatch(r"[a-z2-7]{56}\.onion", parts.hostname or "")
            or parts.username or parts.password):
        return {"diagnostic": "UNSUPPORTED_TARGET", "content": None}
    try:
        with requests.Session() as session:
            session.trust_env = False
            proxies = {scheme: ONION_PROXY for scheme in ("http", "https")}
            with session.get(url, proxies=proxies, timeout=(min(10, timeout), timeout),
                             headers={"User-Agent": useragent}, allow_redirects=False,
                             stream=True) as response:
                if not 200 <= response.status_code <= 299:
                    return {"code": str(response.status_code), "content": None}
                body = bytearray()
                for chunk in response.iter_content(64 * 1024):
                    body.extend(chunk)
                    if len(body) > 2 * 1024 * 1024:
                        return {"diagnostic": "PARSING_ERROR", "content": None}
                return {"code": str(response.status_code), "content": body.decode("utf-8", errors="replace")}
    except RequestException as error:
        return {"diagnostic": transport_state(error), "content": None}
