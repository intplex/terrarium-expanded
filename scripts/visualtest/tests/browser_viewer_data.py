"""Data-only local numeric assets used by optional browser acceptance."""

import base64
import gzip
import io
import json
from urllib.parse import unquote, urlparse

MAX_BYTES = 8 * 1024 * 1024


def local_file(root, relative):
    if urlparse(relative).scheme or relative.startswith("//"):
        raise ValueError("Browser acceptance expects packaged local data")
    result = (root / unquote(relative)).resolve(strict=True)
    if not result.is_relative_to(root):
        raise ValueError("Browser data escaped the report directory")
    return result


def numeric_pack(root, record):
    maximum_script = ((MAX_BYTES + 2) // 3) * 4 + 4096
    with local_file(root, record["path"]).open("rb") as stream:
        raw = stream.read(maximum_script + 1)
    if len(raw) > maximum_script:
        raise ValueError("Numeric script exceeds its byte limit")
    content = raw.decode("utf-8")
    callback, arguments = content.split("(", 1)
    callback, arguments = callback.strip(), arguments.lstrip()
    if callback not in ("TerrainViewerData", "TerrainViewerPackedData"):
        raise ValueError("Expected a data-only local numeric callback")
    decoder = json.JSONDecoder()
    identifier, position = decoder.raw_decode(arguments)
    arguments = arguments[position:].lstrip()
    if not arguments.startswith(","):
        raise ValueError("Expected data-only numeric script callback")
    payload, position = decoder.raw_decode(arguments[1:].lstrip())
    if arguments[1:].lstrip()[position:].strip() != ");":
        raise ValueError("Numeric script contains more than one data callback")
    if callback == "TerrainViewerPackedData":
        if not isinstance(payload, str) or len(payload) > ((MAX_BYTES + 2) // 3) * 4:
            raise ValueError("Compressed numeric data exceeds its byte limit")
        compressed = base64.b64decode(payload, validate=True)
        if len(compressed) > MAX_BYTES:
            raise ValueError("Compressed numeric data exceeds its byte limit")
        with gzip.GzipFile(fileobj=io.BytesIO(compressed)) as stream:
            raw = stream.read(MAX_BYTES + 1)
        if len(raw) > MAX_BYTES:
            raise ValueError("Inflated numeric data exceeds its byte limit")
        payload = json.loads(raw)
    if identifier != record["id"] or payload["window"] != record["window"]:
        raise ValueError("Numeric pack differs from the viewer manifest")
    return payload


def packed_script(identifier, payload):
    raw = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    encoded = base64.b64encode(gzip.compress(raw, mtime=0)).decode("ascii")
    return f"TerrainViewerPackedData({json.dumps(identifier)},{json.dumps(encoded)});\n"
