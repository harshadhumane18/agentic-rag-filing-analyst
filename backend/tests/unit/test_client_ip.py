from types import SimpleNamespace

from filing_analyst.audit import client_ip


def request(peer: str, xff: str | None) -> SimpleNamespace:
    headers = {"x-forwarded-for": xff} if xff is not None else {}
    settings = SimpleNamespace(trusted_proxies=("172.16.0.0/12",))
    return SimpleNamespace(
        client=SimpleNamespace(host=peer),
        headers=headers,
        app=SimpleNamespace(state=SimpleNamespace(settings=settings)),
    )


def test_untrusted_peer_is_the_client_and_cannot_spoof() -> None:
    assert client_ip(request("203.0.113.5", "1.2.3.4")) == "203.0.113.5"  # type: ignore[arg-type]


def test_right_most_untrusted_hop_behind_the_proxy() -> None:
    assert client_ip(request("172.20.0.6", "9.9.9.9, 198.51.100.7")) == "198.51.100.7"  # type: ignore[arg-type]


def test_all_private_hops_falls_back_to_the_original_client_not_the_proxy() -> None:
    """Seen locally: the browser reaches Next through the docker gateway (private), so every hop
    is 'trusted'; the client is the left-most hop, not the web container."""
    assert client_ip(request("172.20.0.6", "172.20.0.1")) == "172.20.0.1"  # type: ignore[arg-type]
