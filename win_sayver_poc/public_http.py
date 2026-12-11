"""Small public-web probe with DNS pinning and explicit redirect validation."""

import ipaddress
import socket
import queue
import threading
import time
from urllib.parse import urljoin, urlsplit

import urllib3


def _is_public_address(address):
    ip = ipaddress.ip_address(address)
    return ip.is_global and not (ip.is_multicast or ip.is_reserved or ip.is_unspecified)


def _resolve(host, port, timeout=None):
    if timeout is None:
        return socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    results = queue.Queue(maxsize=1)
    def run():
        try:
            results.put((socket.getaddrinfo(host, port, type=socket.SOCK_STREAM), None))
        except Exception as exc:
            results.put((None, exc))
    threading.Thread(target=run, daemon=True).start()
    try:
        answer, error = results.get(timeout=max(0.001, timeout))
    except queue.Empty:
        raise TimeoutError("Link DNS resolution timed out") from None
    if error is not None:
        raise error
    return answer


def public_target(url, timeout=None):
    """Resolve a strictly HTTP(S), credential-free URL to public addresses only."""
    if not isinstance(url, str) or any(ord(c) < 33 for c in url) or "\\" in url:
        raise ValueError("Invalid URL characters")
    parsed = urlsplit(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ValueError("Only public HTTP and HTTPS links can be checked")
    if parsed.username is not None or parsed.password is not None:
        raise ValueError("URLs with credentials cannot be checked")
    host = parsed.hostname.rstrip(".").encode("idna").decode("ascii")
    try:
        literal = ipaddress.ip_address(host)
    except ValueError:
        literal = None
    if (literal is not None and not _is_public_address(host)) or host.isdigit():
        raise ValueError("Non-public or ambiguous numeric destination")
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    addresses = list(dict.fromkeys(info[4][0] for info in _resolve(host, port, timeout)))
    if not addresses or any(not _is_public_address(address) for address in addresses):
        raise ValueError("Non-public network destinations cannot be checked")
    return parsed, host, port, addresses


def hostname_matches(url, trusted_domains):
    """Match a hostname boundary; never match a domain embedded in a path or prefix."""
    try:
        parsed = urlsplit(url)
        if parsed.scheme not in ("http", "https") or parsed.username is not None or parsed.password is not None:
            return False
        host = (parsed.hostname or "").rstrip(".").lower()
        return any(host == domain or host.endswith("." + domain) for domain in trusted_domains)
    except (ValueError, TypeError):
        return False


def probe_url(url, timeout=10, max_redirects=4):
    """HEAD, then a streaming GET if HEAD is refused; pin TLS SNI to the hostname.

    Connection pools use the validated numeric address, avoiding a second DNS
    lookup (and DNS rebinding). No environment proxy or automatic redirects.
    The GET response body is never downloaded.
    """
    deadline = time.monotonic() + max(0.1, timeout)
    current = url
    for _ in range(max_redirects + 1):
        parsed, host, port, addresses = public_target(current, timeout=deadline - time.monotonic())
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError("Link verification timed out")
        pool_class = urllib3.HTTPSConnectionPool if parsed.scheme == "https" else urllib3.HTTPConnectionPool
        options = {"assert_hostname": host, "server_hostname": host} if parsed.scheme == "https" else {}
        # Never interpolate a hostname into a shell or follow unverified redirects.
        pool = pool_class(addresses[0], port=port, maxsize=1, **options)
        authority = ("[" + host + "]") if ":" in host else host
        if port != (443 if parsed.scheme == "https" else 80):
            authority += ":" + str(port)
        path = parsed.path or "/"
        if parsed.query:
            path += "?" + parsed.query
        response = None
        try:
            for method in ("HEAD", "GET"):
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError("Link verification timed out")
                response = pool.urlopen(method, path, headers={"Host": authority, "User-Agent": "WinSayver-LinkCheck/1.0"},
                                        timeout=urllib3.Timeout(total=remaining), retries=False,
                                        redirect=False, preload_content=False)
                if method == "HEAD" and response.status in (403, 405, 501):
                    response.close()
                    response = None
                    continue
                break
            status, headers = response.status, {key.lower(): value for key, value in response.headers.items()}
            if status in (301, 302, 303, 307, 308) and headers.get("location"):
                current = urljoin(current, headers["location"])
                continue
            return status, headers
        finally:
            if response is not None:
                response.close()
            pool.close()
    raise ValueError("Too many redirects")
