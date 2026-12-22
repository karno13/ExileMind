"""Safe local validation, XML sanitization, and PoB2 share-code codec (zlib + URL-safe Base64)."""
from __future__ import annotations

import base64
import binascii
import hashlib
import xml.etree.ElementTree as ET
import zlib
from pathlib import Path

MAX_XML_BYTES = 8 * 1024 * 1024
MAX_CODE_CHARS = 2 * 1024 * 1024


def sha256_xml(xml_text: str) -> str:
    return hashlib.sha256(xml_text.encode("utf-8")).hexdigest()


def _reject_unsafe_xml_bytes(raw: bytes) -> None:
    if not raw or not raw.strip():
        raise ValueError("Empty build import payload.")
    if len(raw) > MAX_XML_BYTES:
        raise ValueError(f"XML payload exceeds maximum allowed size ({MAX_XML_BYTES} bytes).")
    probe = raw.replace(b"\x00", b"").upper()
    if b"<!DOCTYPE" in probe or b"<!ENTITY" in probe:
        raise ValueError("Unsafe XML declaration (DOCTYPE / ENTITY is forbidden).")


def parse_and_validate_pob2_xml(xml_input: str | bytes) -> tuple[str, ET.Element, str]:
    """Validate PoB2 XML bytes/text, returning (decoded_xml_text, root_element, sha256_hex)."""
    raw = xml_input.encode("utf-8") if isinstance(xml_input, str) else bytes(xml_input)
    _reject_unsafe_xml_bytes(raw)
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError(f"Invalid UTF-8 encoding in XML: {exc}") from exc

    try:
        root = ET.fromstring(text)
    except ET.ParseError as exc:
        raise ValueError(f"Malformed XML syntax: {exc}") from exc

    if root.tag != "PathOfBuilding2":
        if root.tag == "PathOfBuilding":
            raise ValueError("Detected Path of Exile 1 (<PathOfBuilding>) export; expected <PathOfBuilding2>.")
        raise ValueError(f"Unexpected XML root element '<{root.tag}>'; expected '<PathOfBuilding2>'.")

    if root.find("Build") is None:
        raise ValueError("Invalid PoB2 XML: missing required <Build> section.")

    return text, root, sha256_xml(text)


def decode_pob2_code(code_text: str) -> str:
    """Safely decode a PoB2 share code (URL-safe Base64 + zlib deflate) with bomb protection."""
    if not isinstance(code_text, str):
        raise ValueError("PoB2 export code must be a string.")
    cleaned = "".join(code_text.strip().split())
    if not cleaned:
        raise ValueError("Empty PoB2 export code.")
    if len(cleaned) > MAX_CODE_CHARS:
        raise ValueError("PoB2 export code exceeds maximum length.")
    if cleaned.startswith("<"):
        text, _, _ = parse_and_validate_pob2_xml(cleaned)
        return text

    std_b64 = cleaned.replace("-", "+").replace("_", "/")
    pad = (-len(std_b64)) % 4
    if pad:
        std_b64 += "=" * pad
    try:
        compressed = base64.b64decode(std_b64, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ValueError(f"Invalid Base64 in PoB2 export code: {exc}") from exc

    decompressor = zlib.decompressobj()
    try:
        raw_xml = decompressor.decompress(compressed, MAX_XML_BYTES + 1)
        if decompressor.unconsumed_tail or len(raw_xml) > MAX_XML_BYTES:
            raise ValueError("Decompressed PoB2 export exceeds 8 MiB safety limit.")
        if not decompressor.eof or decompressor.unused_data:
            raise ValueError("Incomplete or trailing zlib stream.")
    except zlib.error as exc:
        raise ValueError(f"Invalid zlib stream in PoB2 export code: {exc}") from exc

    if len(raw_xml) > MAX_XML_BYTES:
        raise ValueError("Decompressed PoB2 export exceeds 8 MiB safety limit.")

    text, _, _ = parse_and_validate_pob2_xml(raw_xml)
    return text


def encode_pob2_code(xml_text: str) -> str:
    """Encode validated PoB2 XML into a standard PoB2 share code (zlib deflate + URL-safe Base64)."""
    validated_text, _, _ = parse_and_validate_pob2_xml(xml_text)
    compressed = zlib.compress(validated_text.encode("utf-8"), level=9)
    b64 = base64.b64encode(compressed).decode("ascii")
    return b64.replace("+", "-").replace("/", "_")


def load_import_payload(source: str | Path) -> tuple[str, str]:
    """Load XML from a file path, raw XML string, or PoB2 export code. Returns (xml_text, input_kind)."""
    if isinstance(source, Path):
        if not source.is_file():
            raise ValueError(f"XML file does not exist: {source}")
        with source.open("rb") as stream:
            raw = stream.read(MAX_XML_BYTES + 1)
        text, _, _ = parse_and_validate_pob2_xml(raw)
        return text, "xml_file"

    s = str(source).lstrip("\ufeff \r\n\t")
    if not s:
        raise ValueError("Empty character import source.")
    if s.startswith("<"):
        text, _, _ = parse_and_validate_pob2_xml(source)
        return text, "raw_xml"

    decoded = decode_pob2_code(s)
    return decoded, "pob2_code"
