"""Send authorized dataset attribution to the shared-memory gateway."""

from contextvars import ContextVar
import json


_datasets = ContextVar("traffic_datasets", default=None)
_limit = 16


def record_datasets(datasets):
    observed = _datasets.get()
    if observed is None:
        return
    for dataset in datasets:
        if len(observed) == _limit:
            break
        observed[str(dataset.id)] = dataset.name[:60]


class DatasetTrafficHeaders:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or (b"x-shared-memory-traffic", b"1") not in scope["headers"]:
            await self.app(scope, receive, send)
            return

        observed = {}
        token = _datasets.set(observed)

        async def send_with_datasets(message):
            if message["type"] == "http.response.start" and observed:
                # Keep below the upstream header buffer, including names with
                # many Unicode characters. Metrics can use the UUID as a name.
                entries = [
                    [dataset_id, name if len(json.dumps(name)) <= 80 else dataset_id]
                    for dataset_id, name in observed.items()
                ]
                encoded = json.dumps(entries, separators=(",", ":")).encode("ascii")
                message["headers"] = [
                    *message.get("headers", []),
                    (b"x-shared-memory-datasets", encoded),
                ]
            await send(message)

        try:
            await self.app(scope, receive, send_with_datasets)
        finally:
            _datasets.reset(token)
