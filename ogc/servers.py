"""
This holds classes integrating ogc.OGC with popular web frameworks.

Note: this should probably be seperated into sub-modules for each web
      framework so that one web framework isn't a dependency for using
      another one.
"""

import re
import xml.sax.saxutils
from flask import Flask, request, Response, make_response, send_file
import six
import logging
from typing import Callable
from werkzeug.datastructures import ImmutableMultiDict

from ogc.ogc_common import WCSException, EDRException
from pygeoapi.api import APIRequest
from pygeoapi.util import get_api_rules
from . import settings

logger = logging.getLogger(__name__)
INVALID_ARGUMENTS = "Invalid arguments"


def _check_query_string(raw_qs: bytes) -> None:
    """Checks the query string for malicious and invalid content.

    Parameters
    ----------
    raw_qs : bytes
        The raw query string bytes.

    Raises
    ------
    ValueError
        Raised if the query string exceeds a maximum allowed size.
    ValueError
        Raised if the query string contains null bytes.
    ValueError
        Raised if the query string contains invalid UTF-8 character.
    """
    if len(raw_qs) > settings.MAX_QUERY_STRING_BYTES:
        raise ValueError("Request query string exceeds maximum allowed length.")
    if b"%00" in raw_qs:
        raise ValueError("Request contains null bytes.")
    try:
        raw_qs.decode("utf-8")
    except UnicodeDecodeError:
        raise ValueError("Request contains invalid UTF-8 encoding.")


def _disable_caching(response: Response) -> Response:
    """Set headers so browsers/proxies never cache a response, and a later user of the same
    machine or a shared cache can never be served a stale copy of it. Applied to every
    response uniformly (not by URL/path pattern) to close off Web Cache Deception vectors."""
    response.headers["Cache-Control"] = "no-cache, no-store, max-age=0, must-revalidate"
    response.headers["Pragma"] = "no-cache"
    response.headers["Expires"] = "-1"
    return response


def respond_xml(doc, status=200):
    # First, validate that XML can be parsed.
    from lxml import etree

    etree.fromstring(doc.encode("ascii"))
    # Then, return w/ proper content type
    return Response(doc, mimetype="text/xml", status=status)


def home(endpoint):
    """Example API home page. Developers should make their own page similar to this one."""
    test_layer = "testLayerName"
    test_layer_time = "12:59:59"  # HH:MM:SS

    wcs_list_item = (
        f"""
        <li> WCS: Open Geospatial Consortium (OGC) Web Coverage Service (WCS) <i>(v1.0.0)</i>
        <ul>
            <li><a href="?SERVICE=WCS&REQUEST=GetCapabilities&VERSION=1.0.0">WCS GetCapabilities (XML)</a> <i>(v1.0.0)</i></li>
            <li><a href="?SERVICE=WCS&REQUEST=DescribeCoverage&VERSION=1.0.0&COVERAGE={test_layer}">WCS DescribeCoverage Example (XML)</a> <i>(v1.0.0)</i></li>
            <li><a href="?SERVICE=WCS&VERSION=1.0.0&REQUEST=GetCoverage&FORMAT=GeoTIFF&COVERAGE={test_layer}&BBOX=-132.90225856307210961,23.62932030249929483,-53.60509752693091912,53.75883389158821046&CRS=EPSG:4326&RESPONSE_CRS=EPSG:4326&WIDTH=346&HEIGHT=131">WCS GetCoverage Example (GeoTIFF)</a> <i>(v1.0.0)</i></li>
            <li><a href="?SERVICE=WCS&VERSION=1.0.0&REQUEST=GetCoverage&FORMAT=GeoTIFF&COVERAGE={test_layer_time}&BBOX=34.3952751159668,38.26394082159894,34.398660063743584,38.26779045113519&CRS=EPSG:4326&RESPONSE_CRS=EPSG:4326&WIDTH=631&HEIGHT=914&TIME=2021-03-01T12:00:00.000Z">WCS GetCoverage Example (GeoTIFF)</a> dynamic layer <i>(v1.0.0)</i></li>
        </ul>
        </li>
    """
        if settings.WCS_ENABLED
        else ""
    )

    wms_list_item = (
        f"""
        <li> WMS: Open Geospatial Consortium (OGC) Web Map Service (WMS) <i>(v1.3.0)</i>
        <ul>
            <li><a href="?SERVICE=WMS&REQUEST=GetCapabilities&VERSION=1.3.0">WMS GetCapabilities (XML)</a> <i>(v1.3.0)</i></li>
            <li><a href="?SERVICE=WMS&REQUEST=GetMap&VERSION=1.3.0&LAYERS={test_layer}&STYLES=&FORMAT=image%2Fpng&TRANSPARENT=true&HEIGHT=256&WIDTH=256&CRS=EPSG%3A3857&BBOX=-10018754.171394622,2504688.5428486555,-7514065.628545966,5009377.08569731">WMS GetMap Example (PNG)</a> <i>(v1.3.0)</i></li>
            <li><a href="?SERVICE=WMS&REQUEST=GetMap&VERSION=1.3.0&LAYERS={test_layer_time}&STYLES=&FORMAT=image%2Fpng&TRANSPARENT=true&HEIGHT=256&WIDTH=256&CRS=EPSG%3A3857&BBOX=-10018754.171394622,2504688.5428486555,-7514065.628545966,5009377.08569731&TIME=2021-03-01T12:00:00.000Z">WMS GetMap Example (PNG)</a> dynamic layer <i>(v1.3.0)</i></li>
            <li><a href="?SERVICE=WMS&VERSION=1.3.0&REQUEST=GetLegendGraphic&LAYER={test_layer}&STYLE=default&FORMAT=image/png">WMS GetLegend Example (PNG)</a> <i>(v1.3.0)</i></li>
        </ul>
        </li>
    """
        if settings.WMS_ENABLED
        else ""
    )

    wmts_list_item = (
        f"""
        <li> WMTS: Open Geospatial Consortium (OGC) Web Map Tile Service (WMTS) <i>(v1.0.0)</i>
        <ul>
            <li><a href="?SERVICE=WMTS&REQUEST=GetCapabilities&VERSION=1.0.0">WMTS GetCapabilities (XML)</a> <i>(v1.0.0)</i></li>
            <li><a href="?SERVICE=WMTS&REQUEST=GetTile&VERSION=1.0.0&LAYER={test_layer}&STYLES=&FORMAT=image%2Fpng&TILEMATRIXSET=WebMercatorQuad&TILEMATRIX=0&TILEROW=0&TILECOL=0">WMTS GetTile Example (PNG)</a> <i>(v1.0.0)</i></li>
        </ul>
        </li>
    """
        if settings.WMTS_ENABLED
        else ""
    )

    edr_list_item = (
        f"""
        <li> EDR: Open Geospatial Consortium (OGC) Environmental Data Retrieval (EDR) <i>(v1.0.1)</i>
        <ul>
            <li><a href="{endpoint}/edr?f=html">EDR Landing Page (HTML)</a> <i>(v1.0.1)</i></li>
            <li><a href="{endpoint}/edr/conformance?f=json">EDR Conformance (JSON)</a> <i>(v1.0.1)</i></li>
            <li><a href="{endpoint}/edr/collections?f=json">EDR Collections (JSON)</a> <i>(v1.0.1)</i></li>
        </ul>
        </li>
    """
        if settings.EDR_ENABLED
        else ""
    )

    return f"""<h2> OGC Server API </h2>
    <p>This is the API endpoint served at {endpoint}. Add example usage here for your users.</p>

    <ul>
        {wcs_list_item}
        {wms_list_item}
        {wmts_list_item}
        {edr_list_item}
    </ul>
    """


class FlaskServer(Flask):
    """
    This class will use ogc.OGC objects to define flask based ogc servers
    text (xml) and binary (BytesIO) i/o from ogc.OGC will be converted
    to flask responses.
    """

    home_func = None

    def __init__(self, *args, ogcs=None, home_func=None):
        """
        Parameters
        -----------
        *args: args
            List of arguments passed to the Flask class
        ogcs: list
            List of OGC endpoints
        home_func: function(ogc.OGC)
            Function that returns the site at the root of the api
            This function should take 1 input, an instance of the ogc.OGC class.
        """
        super().__init__(*args)

        self.after_request(_disable_caching)

        self.home_func = home_func
        if self.home_func is None:
            self.home_func = home

        # Can't put an empty list as a default argument, since that would
        # share the same list among all instances.
        if ogcs is None:
            ogcs = []

        self.ogcs = ogcs

        def make_method(idx):
            def method():
                return self.ogc_render(idx)

            return method

        for idx, ogc in enumerate(ogcs):
            endpoint = ogc.endpoint  # should be a string, e.g. "/ogc"
            method_name = "render" + endpoint.replace("/", "_")  # e.g. "render_ogc"

            method = make_method(idx)
            setattr(self, method_name, method)
            method = getattr(self, method_name)
            method.__name__ = method_name
            self.add_url_rule(endpoint, view_func=method, methods=["GET", "POST"])  # add render method as flask route
            setattr(self, method_name, method)  # bind route function call to instance method

            # Set up the EDR endpoints for the server if routes are available
            if settings.EDR_ENABLED:
                strict_slashes = get_api_rules(ogc.edr_routes.api.config).strict_slashes
                self.add_url_rule(
                    f"/{endpoint}/edr",
                    endpoint=f"{endpoint}_landing_page",
                    view_func=self.edr_render(ogc.edr_routes.landing_page),
                    methods=["GET"],
                    strict_slashes=strict_slashes,
                )
                self.add_url_rule(
                    f"/{endpoint}/edr/static/<path:file_path>",
                    endpoint=f"{endpoint}_static_files",
                    view_func=self.edr_render(ogc.edr_routes.static_files),
                    methods=["GET"],
                    strict_slashes=strict_slashes,
                )
                self.add_url_rule(
                    f"/{endpoint}/edr/api",
                    endpoint=f"{endpoint}_api",
                    view_func=self.edr_render(ogc.edr_routes.openapi),
                    methods=["GET"],
                    strict_slashes=strict_slashes,
                )
                self.add_url_rule(
                    f"/{endpoint}/edr/openapi",
                    endpoint=f"{endpoint}_openapi",
                    view_func=self.edr_render(ogc.edr_routes.openapi),
                    methods=["GET"],
                    strict_slashes=strict_slashes,
                )
                self.add_url_rule(
                    f"/{endpoint}/edr/conformance",
                    endpoint=f"{endpoint}_conformance",
                    view_func=self.edr_render(ogc.edr_routes.conformance),
                    methods=["GET"],
                    strict_slashes=strict_slashes,
                )
                self.add_url_rule(
                    f"/{endpoint}/edr/collections",
                    endpoint=f"{endpoint}_collections",
                    view_func=self.edr_render(ogc.edr_routes.describe_collections),
                    defaults={"collection_id": None},
                    methods=["GET"],
                    strict_slashes=strict_slashes,
                )
                self.add_url_rule(
                    f"/{endpoint}/edr/collections/<path:collection_id>",
                    endpoint=f"{endpoint}_collection",
                    view_func=self.edr_render(ogc.edr_routes.describe_collections),
                    methods=["GET"],
                    strict_slashes=strict_slashes,
                )
                self.add_url_rule(
                    f"/{endpoint}/edr/collections/<path:collection_id>/instances",
                    endpoint=f"{endpoint}_instances",
                    view_func=self.edr_render(ogc.edr_routes.describe_instances),
                    defaults={"instance_id": None},
                    methods=["GET"],
                    strict_slashes=strict_slashes,
                )
                self.add_url_rule(
                    f"/{endpoint}/edr/collections/<path:collection_id>/instances/<path:instance_id>",
                    endpoint=f"{endpoint}_instance",
                    view_func=self.edr_render(ogc.edr_routes.describe_instances),
                    methods=["GET"],
                    strict_slashes=strict_slashes,
                )
                self.add_url_rule(
                    f"/{endpoint}/edr/collections/<path:collection_id>/<path:query_type>",
                    endpoint=f"{endpoint}_collection_query",
                    view_func=self.edr_render(ogc.edr_routes.collection_query),
                    defaults={"instance_id": None},
                    methods=["GET"],
                    strict_slashes=strict_slashes,
                )
                self.add_url_rule(
                    f"/{endpoint}/edr/collections/<path:collection_id>/instances/<path:instance_id>/<path:query_type>",
                    endpoint=f"{endpoint}_instance_query",
                    view_func=self.edr_render(ogc.edr_routes.collection_query),
                    methods=["GET"],
                    strict_slashes=strict_slashes,
                )

    def ogc_render(self, ogc_idx):
        logger.info("OGC server.ogc_render %i", ogc_idx)
        if request.method != "GET":
            return respond_xml("<p>Only GET supported</p>", status=405)

        ogc = self.ogcs[ogc_idx]

        try:
            _check_query_string(request.query_string)
        except ValueError as e:
            ee = WCSException(exception_code="InvalidParameterValue", exception_text=str(e))
            return respond_xml(ee.to_xml(), status=400)

        if not request.args:
            return self.home_func(ogc.endpoint)
        try:
            # We'll filter out any characters from URl parameter values that
            # are not in the allowlist.
            # Note the parameter with key "params" has a serialized JSON value,
            # so we allow braces, brackets, and quotes.
            # Allowed chars are:
            #   -, A through Z, a through z, 0 through 9, spaces, ^, and %
            #   and the characters + . , _ / : ; = * { } ( ) [ ] " % ^
            allowed_chars = r'-A-Za-z0-9 +.,_/:;=*\{\}\(\)\[\]"%^'
            match_one_unallowed_char = "[^%s]" % allowed_chars
            args = {
                # WCS standard says argument keys can come in with any
                #    capitalization; convert keys to lower-case.
                # Find every unallowed char in the value and replace it
                #    with nothing (remove it).
                k.lower(): re.sub(match_one_unallowed_char, "", str(v))
                for (k, v) in request.args.items()
            }

            if request.base_url:
                args["base_url"] = xml.sax.saxutils.escape(request.base_url, {'"': "&quot;"}) + "?"
            else:
                args["base_url"] = None
            ogc_response = None
            if args["service"].lower() == "wcs" and settings.WCS_ENABLED:
                ogc_response = ogc.handle_wcs_kv(args)
            elif args["service"].lower() == "wms" and settings.WMS_ENABLED:
                ogc_response = ogc.handle_wms_kv(args)
            elif args["service"].lower() == "wmts" and settings.WMTS_ENABLED:
                ogc_response = ogc.handle_wmts_kv(args)
            if ogc_response is not None:
                if isinstance(ogc_response, six.string_types):
                    return respond_xml(ogc_response, status=200)
                else:
                    fp = ogc_response["fp"]
                    fn = ogc_response["fn"]
                    as_attach = True if fn.endswith("tif") else False
                    return send_file(fp, as_attachment=as_attach, download_name=fn)

            logger.warning("Could not handle this combination of arguments: %r", dict(request.args))
            raise WCSException("No response for this combination of arguments.")

        except WCSException as e:
            logger.exception("OGC: server.ogc_render WCSException: %s", str(e))
            # WCSException is raised when the client sends an invalid set of parameters.
            # Therefore it should result in a client error, in the 400 range.
            # Security scans have flagged a security concern when returning a 500 error,
            # since it might imply successful command injection.
            return respond_xml(e.to_xml(), status=400)
        except Exception as e:  # noqa: B902
            logger.exception("OGC: server.ogc_render Exception: %s", str(e))
            ee = WCSException()
            return respond_xml(ee.to_xml(), status=500)

    def edr_render(self, request_handler: Callable) -> Callable:
        """Function which returns a wrapper for the provided callable.
        Filters arguments and handles any necessary exceptions.

        Parameters
        ----------
        request_handler : Callable
            The callable request handler to be wrapped.
        Returns
        -------
        Callable
            Wrapped callable with exception handling and argument filtering.
        """

        def wrapper(*args, **kwargs) -> Response:
            """Wrapper for the request handler.

            Returns
            -------
            Response
                The response to the request from the callable or a 500 response on error.
            """
            logger.info("OGC server.edr_render")
            if request.method != "GET":
                return respond_xml("<p>Only GET supported</p>", status=405)

            try:
                _check_query_string(request.query_string)
            except ValueError as e:
                ee = EDRException(status_code=400, exception_code="InvalidQuery", exception_text=str(e))
                return Response(ee.to_json(), status=ee.status_code)

            try:
                # We'll filter out any characters from URl parameter values that
                # are not in the allowlist.
                # Note the parameter with key "params" has a serialized JSON value,
                # so we allow braces, brackets, and quotes.
                # Allowed chars are:
                #   -, A through Z, a through z, 0 through 9, spaces, ^, and %
                #   and the characters + . , _ / : * { } ( ) [ ] "
                allowed_chars = r'-A-Za-z0-9 +.,_/:*\{\}\(\)\[\]"%^'
                match_one_unallowed_char = "[^%s]" % allowed_chars
                filtered_args = {
                    # Convert keys to lower-case.
                    # Find every unallowed char in the value and replace it
                    #    with nothing (remove it).
                    k.lower(): re.sub(match_one_unallowed_char, "", str(v))
                    for (k, v) in request.args.items()
                }
                # Replace format with its lowercase version to match pygeoapi expectations
                query_type = kwargs.get("query_type")
                default_format = settings.JSON
                query_formats = [settings.HTML, settings.JSON]

                if query_type is not None:
                    default_format = settings.EDR_QUERY_DEFAULTS.get(query_type, default_format)
                    query_formats = settings.EDR_QUERY_FORMATS.get(query_type, [])

                format_argument = filtered_args.get("f", default_format).lower()
                filtered_args["f"] = format_argument

                if format_argument not in [item.lower() for item in query_formats]:
                    raise EDRException(
                        status_code=400,
                        exception_code="InvalidQuery",
                        exception_text=INVALID_ARGUMENTS,
                    )

                filtered_args["base_url"] = (
                    xml.sax.saxutils.escape(request.base_url, {'"': "&quot;"}) if request.base_url else None
                )

                # Replace the arguments with the filtered option
                request.args = ImmutableMultiDict(filtered_args)
                pygeoapi_request = APIRequest.from_flask(request, ["en"])
                # Build the flask response
                headers, status, content = request_handler(pygeoapi_request, *args, **kwargs)
                response = make_response(content, status)
                if headers:
                    response.headers = headers
                return response
            except EDRException as e:
                logger.exception("OGC: server.edr_render EDRException: %s", str(e))
                return Response(e.to_json(), status=e.status_code)
            except Exception as e:  # noqa: B902
                logger.exception("OGC: server.edr_render Exception: %s", str(e))
                ee = EDRException()
                return Response(ee.to_json(), status=ee.status_code)

        return wrapper


class FastAPI(object):
    """
    FastAPI is a flask-like Python web server using python3 concurrecy.
    It uses ASGI (Asycnhronous Standard Gateway Interface).
    It seems to be replacing Flask.
    However, it is built on Pydantic which depends on python3 type hinting
    in a way that may get broken in the near future python releases.

    Also, because it is compatible with ASGI
    we can use FastAPI with Magnum for easy integration with
    AWS lambda and api-gateway
    https://towardsdatascience.com/fastapi-aws-robust-api-part-1-f67ae47390f9
    https://mangum.io/asgi-frameworks/
    """

    def __init__(self, *args, ogcs):
        super().__init__(*args)
        raise NotImplementedError
