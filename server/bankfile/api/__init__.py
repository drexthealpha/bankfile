"""What the pages ask, one module for each part of the work.

`needs`: only a signed-in person with one of these roles."""

import base64
import binascii

from flask import Response

from ..core import Problem


def signature_in(body, name="signature"):
    """A signature that a browser sent, as bytes."""
    try:
        return base64.b64decode(str(body.get(name, "")), validate=True)
    except (binascii.Error, ValueError):
        raise Problem("The signature is not readable.") from None


def download(data, name, kind="application/xml"):
    answer = Response(data, mimetype=kind)
    answer.headers.set("Content-Disposition", "attachment", filename=name)
    return answer


def rows(found):
    return [dict(row) for row in found]
