"""The one place an HTTP client for price sources is configured."""

import httpx

# NSE's archive and Yahoo both refuse requests that lack a browser User-Agent.
USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0 Safari/537.36"
)


def make_client(
    transport: httpx.BaseTransport | None = None, timeout_seconds: float = 30.0
) -> httpx.Client:
    """A client for every price source.

    `follow_redirects` is required: AMFI's NAV file answers with a 302.
    `transport` is for tests. Pass an httpx.MockTransport and no request
    leaves the process.
    """
    return httpx.Client(
        headers={"User-Agent": USER_AGENT},
        timeout=timeout_seconds,
        follow_redirects=True,
        transport=transport,
    )
