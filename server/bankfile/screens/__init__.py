"""The screens, one module for each part of the work. Each has a function that adds its pages to the web server.

`needs` is the check that a page asks for: a signed-in person, with one of the named roles."""

import base64
import binascii

from flask import Response

from ..core import Problem


def signature_in(body):
    """The signature that a browser sent, as bytes."""
    try:
        return base64.b64decode(str(body.get("signature", "")), validate=True)
    except (binascii.Error, ValueError):
        raise Problem("The signature is not readable.") from None


def xml_file(data, name):
    return Response(data, mimetype="application/xml", headers={"Content-Disposition": f'attachment; filename="{name}"'})
