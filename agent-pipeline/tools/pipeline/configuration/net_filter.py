"""Settings of the network filter of a sandboxed agent session (pipeline/net_filter.py). The hosts a session may reach are a fact of its provider
(PROVIDER_API_HOSTS), not a setting of the project."""

NET_PORT = 443  # the one port a session reaches on an allowed host
NET_PROXY_ENV = (
    ("HTTPS_PROXY", "{proxy}"),
    ("https_proxy", "{proxy}"),
    ("NO_PROXY", "localhost,127.0.0.1,::1"),
    ("no_proxy", "localhost,127.0.0.1,::1"),
)  # variables that point a client at the proxy ({proxy}: its address). A server a test starts inside is reached without it
NET_HEAD_MAX_BYTES = 16 * 1024  # most bytes of the request to the proxy
NET_RECORD_MAX_BYTES = 16 * 1024  # most bytes of one TLS record, as the protocol says
NET_CHUNK_BYTES = 64 * 1024  # bytes copied at once
NET_OPEN_TIMEOUT_S = 30  # seconds a connection may take until its TLS hello has passed
NET_MAX_CONNECTIONS = 64  # connections of one session at once: each takes two file descriptors of the pipeline
