"""Safe XML reading. Files come from outside, so nothing in them may reach the disk or the network."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from lxml import etree

MAX_BYTES = 5 * 1024 * 1024
SCHEMAS = Path(__file__).resolve().parent / "schemas"


class BadXml(ValueError):
    """The file cannot be read as safe XML."""


def _parser() -> Any:
    return etree.XMLParser(
        resolve_entities=False,
        no_network=True,
        load_dtd=False,
        dtd_validation=False,
        huge_tree=False,
        remove_comments=True,
        remove_pis=True,
    )


def read(data: bytes) -> etree._Element:
    """Return the root element. Refuses big files and any file with a DOCTYPE (the door for entity attacks)."""
    if len(data) > MAX_BYTES:
        raise BadXml(f"The file is larger than {MAX_BYTES // 1024 // 1024} MB.")
    if not data.strip():
        raise BadXml("The file is empty.")
    try:
        root = etree.fromstring(data, _parser())
    except (etree.XMLSyntaxError, ValueError) as e:
        raise BadXml("The file is not readable XML.") from e
    if root.getroottree().docinfo.doctype or root.getroottree().docinfo.internalDTD is not None:
        raise BadXml("The file contains a DOCTYPE, which a bank payment file never needs.")
    return root


def schema_errors(root: etree._Element, message: str) -> list[str] | None:
    """Check against the official ISO 20022 schema. None means we have no schema for this message."""
    path = SCHEMAS / f"{message}.xsd"
    if not path.exists():
        return None
    schema = etree.XMLSchema(etree.parse(str(path), _parser()))
    if schema.validate(root):
        return []
    return [f"line {e.line}: {e.message}" for e in schema.error_log]
