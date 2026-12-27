"""Backend routing and immutable producer identity for visualtest runs."""

BACKEND_FIELDS = ("requestedBackend", "resolvedBackend")


def resolve_backend(requested="auto", *, screenshots=False, live=False):
    """Route from requested operations, without probing a host's display."""
    if requested not in ("auto", "server", "client"):
        raise ValueError("Backend must be auto, server or client")
    if requested == "server" and (screenshots or live):
        raise ValueError(
            "The server backend cannot take screenshots or run live review"
        )
    return (
        ("client" if screenshots or live else "server")
        if requested == "auto"
        else requested
    )


def backend_identity(document) -> dict[str, str]:
    """Old plans and evidence retain their original client behavior."""
    present = [name in document for name in BACKEND_FIELDS]
    if not any(present):
        return {"requestedBackend": "client", "resolvedBackend": "client"}
    if not all(present):
        raise ValueError(
            "Backend identity requires both requested and resolved backend"
        )
    requested, resolved = (document[name] for name in BACKEND_FIELDS)
    if requested not in ("auto", "server", "client") or resolved not in (
        "server",
        "client",
    ):
        raise ValueError("Invalid requested or resolved backend identity")
    if requested != "auto" and requested != resolved:
        raise ValueError("Requested and resolved backend identity differ")
    return dict(zip(BACKEND_FIELDS, (requested, resolved)))


def verify_backend_identity(expected, *producers) -> dict[str, str]:
    """Require explicit identity for new runs; keep old client evidence readable."""
    identity = backend_identity(expected)
    explicit = any(name in expected for name in BACKEND_FIELDS)
    for producer in producers:
        if explicit and any(name not in producer for name in BACKEND_FIELDS):
            raise ValueError(
                "Producer is missing its requested/resolved backend identity"
            )
        if backend_identity(producer) != identity:
            raise ValueError("Producer backend differs from the pinned survey attempt")
    return identity
