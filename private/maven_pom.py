"""Read license declarations from published Maven POMs and their parents."""

from dataclasses import dataclass
import hashlib
from http.client import HTTPException
import ipaddress
import re
import time
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlsplit
from urllib.request import (
    HTTPRedirectHandler,
    ProxyHandler,
    Request,
    build_opener,
)
from xml.etree.ElementTree import ParseError

from defusedxml.ElementTree import fromstring
from defusedxml.common import DefusedXmlException


MAX_POM_BYTES = 2 * 1024 * 1024
MAX_PARENT_DEPTH = 20
REQUEST_TIMEOUT = 30
TRANSIENT_RETRIES = 2
_EXPRESSION = re.compile(r"\$\{([^{}]+)\}")
_FIELDS = ("groupId", "artifactId", "version")
_LICENSE_FIELDS = ("name", "url", "distribution", "comments")


class PomGap(Exception):
    """Identify missing or unsupported POM evidence."""


@dataclass(frozen=True, order=True)
class Coordinate:
    group: str
    artifact: str
    version: str

    def __post_init__(self):
        for value in (self.group, self.artifact, self.version):
            if (
                not isinstance(value, str)
                or not value
                or value in (".", "..")
                or any(character in value for character in "/\\:@?#${}")
                or any(
                    character.isspace() or ord(character) < 32 for character in value
                )
            ):
                raise ValueError("Invalid Maven coordinate component: " + repr(value))
        if any(part in ("", ".", "..") for part in self.group.split(".")):
            raise ValueError("Invalid Maven group: " + self.group)

    @property
    def gav(self):
        return ":".join((self.group, self.artifact, self.version))

    @property
    def purl(self):
        return (
            "pkg:maven/"
            + quote(self.group, safe="")
            + "/"
            + quote(self.artifact, safe="")
            + "@"
            + quote(self.version, safe="")
        )

    @property
    def path(self):
        return "/".join(
            quote(part, safe="")
            for part in (
                *self.group.split("."),
                self.artifact,
                self.version,
                self.artifact + "-" + self.version + ".pom",
            )
        )


def check_url(url, *, repository=True):
    """Permit HTTPS repositories and HTTP loopback test servers."""
    try:
        parts = urlsplit(url)
        _ = parts.port
    except ValueError as error:
        raise ValueError("Invalid Maven repository URL: " + url) from error
    if (
        not parts.hostname
        or parts.username
        or parts.password
        or (repository and (parts.query or parts.fragment))
    ):
        raise ValueError("Invalid Maven repository URL: " + url)
    if parts.scheme == "https":
        return
    if parts.scheme == "http":
        try:
            if ipaddress.ip_address(parts.hostname).is_loopback:
                return
        except ValueError:
            pass
    raise ValueError(
        "Use HTTPS for Maven repositories. HTTP permits only loopback addresses: " + url
    )


class _Redirects(HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, message, headers, new_url):
        try:
            check_url(new_url, repository=False)
            if (
                urlsplit(request.full_url).scheme == "https"
                and urlsplit(new_url).scheme != "https"
            ):
                raise ValueError("The Maven redirect must keep HTTPS.")
        except ValueError as error:
            raise PomGap(str(error)) from error
        return super().redirect_request(request, fp, code, message, headers, new_url)


class Fetcher:
    """Cache bounded HTTP requests within one SBOM action."""

    def __init__(self, allow_network):
        self.allow_network = allow_network
        self.cache = {}
        self.opener = build_opener(ProxyHandler({}), _Redirects())

    def get(self, url):
        if not self.allow_network:
            raise PomGap("Network access is disabled.")
        check_url(url)
        if url not in self.cache:
            try:
                self.cache[url] = self._request(url)
            except PomGap as error:
                self.cache[url] = error
        result = self.cache[url]
        if isinstance(result, PomGap):
            raise result
        return result

    def _request(self, url):
        for attempt in range(TRANSIENT_RETRIES + 1):
            try:
                request = Request(
                    url,
                    headers={
                        "Accept": "application/xml, text/xml",
                        "User-Agent": "rules_sbom Maven license extraction",
                    },
                )
                with self.opener.open(request, timeout=REQUEST_TIMEOUT) as response:
                    content = response.read(MAX_POM_BYTES + 1)
                    if len(content) > MAX_POM_BYTES:
                        raise PomGap("The POM exceeds the 2 MiB limit: " + url)
                    return content, response.geturl()
            except HTTPError as error:
                transient = error.code in (408, 429) or 500 <= error.code < 600
                message = "HTTP " + str(error.code) + ": " + url
                error.close()
            except (URLError, TimeoutError, OSError, HTTPException) as error:
                transient = True
                message = "The POM request failed: " + url + " (" + str(error) + ")"
            if not transient or attempt == TRANSIENT_RETRIES:
                raise PomGap(message)
            time.sleep(0.25 * (2**attempt))


def interpolate(value, properties, profile_properties=frozenset(), stack=()):
    if len(stack) > 64:
        raise PomGap("The POM property chain exceeds 64 levels.")

    def replace(match):
        name = match.group(1)
        if name in profile_properties:
            raise PomGap("The POM expression depends on a profile property: " + name)
        if name in stack:
            raise PomGap("The POM property has a cycle: " + " -> ".join((*stack, name)))
        if name not in properties:
            raise PomGap("The POM property is unresolved: " + name)
        return interpolate(
            properties[name], properties, profile_properties, (*stack, name)
        )

    pieces, length, position = [], 0, 0
    for match in _EXPRESSION.finditer(value):
        prefix, replacement = value[position : match.start()], replace(match)
        length += len(prefix) + len(replacement)
        if length > MAX_POM_BYTES:
            raise PomGap("The POM expression exceeds the size limit.")
        pieces.extend((prefix, replacement))
        position = match.end()
    pieces.append(value[position:])
    result = "".join(pieces)
    if "${" in result:
        raise PomGap("The POM expression is unsupported: " + value)
    if len(result) > MAX_POM_BYTES:
        raise PomGap("The POM expression exceeds the size limit.")
    return result


@dataclass
class Pom:
    coordinate: Coordinate
    url: str
    fields: dict
    parent_fields: dict
    properties: dict
    profile_properties: set
    declarations: list
    relocation: bool


def parse_pom(content, coordinate, url):
    try:
        root = fromstring(
            content, forbid_dtd=True, forbid_entities=True, forbid_external=True
        )
    except (ParseError, DefusedXmlException, ValueError, LookupError) as error:
        raise PomGap(
            "The POM XML is invalid or unsafe: " + url + " (" + str(error) + ")"
        ) from error
    if root.tag == "{http://maven.apache.org/POM/4.0.0}project":
        namespace = "{http://maven.apache.org/POM/4.0.0}"
    elif root.tag == "project":
        namespace = ""
    else:
        raise PomGap("The POM namespace or root element is unsupported: " + url)

    def elements(element, path):
        return element.findall("/".join(namespace + part for part in path.split("/")))

    def text(element, path):
        matches = elements(element, path)
        if len(matches) > 1:
            raise PomGap("The POM has duplicate elements: " + path + " in " + url)
        if not matches:
            return ""
        if len(matches[0]):
            raise PomGap("The POM text field contains elements: " + path + " in " + url)
        return matches[0].text or ""

    if text(root, "modelVersion").strip() != "4.0.0":
        raise PomGap("The POM modelVersion is unsupported: " + url)
    properties = {}
    for parent in elements(root, "properties"):
        for element in parent:
            name = element.tag.removeprefix(namespace)
            if name in properties or len(element):
                raise PomGap(
                    "The POM property is duplicate or nested: " + name + " in " + url
                )
            properties[name] = (element.text or "").strip()
    profile_properties = {
        element.tag.removeprefix(namespace)
        for parent in elements(root, "profiles/profile/properties")
        for element in parent
    }
    return Pom(
        coordinate=coordinate,
        url=url,
        fields={name: text(root, name).strip() for name in _FIELDS},
        parent_fields={name: text(root, "parent/" + name).strip() for name in _FIELDS},
        properties=properties,
        profile_properties=profile_properties,
        declarations=[
            {name: text(element, name) for name in _LICENSE_FIELDS}
            for element in elements(root, "licenses/license")
        ],
        relocation=bool(elements(root, "distributionManagement/relocation")),
    )


def _context(pom, properties):
    result = dict(properties)
    for field in _FIELDS:
        value = pom.fields[field]
        if not value and field != "artifactId":
            value = pom.parent_fields[field]
        for prefix in ("project.", "pom."):
            result[prefix + field] = value
        for prefix in ("project.parent.", "pom.parent.", "parent."):
            result[prefix + field] = pom.parent_fields[field]
    return result


class Resolver:
    """Resolve POM parents without reading build settings or POM repositories."""

    def __init__(self, fetcher, repositories):
        self.fetcher = fetcher
        self.repositories = sorted(set(repositories))
        self.poms = {}
        self.documents = {}

    def _load(self, coordinate, repositories):
        key = (coordinate, tuple(repositories))
        if key in self.poms:
            result = self.poms[key]
            if isinstance(result, PomGap):
                raise result
            return result
        failures = []
        for repository in repositories:
            url = repository.rstrip("/") + "/" + coordinate.path
            try:
                content, final_url = self.fetcher.get(url)
                self.documents[url] = {
                    "coordinate": coordinate.gav,
                    "requested_url": url,
                    "final_url": final_url,
                    "sha256": hashlib.sha256(content).hexdigest(),
                }
                result = parse_pom(content, coordinate, final_url)
                self.poms[key] = result
                return result
            except PomGap as error:
                failures.append(str(error))
        result = PomGap(
            "No usable POM for "
            + coordinate.gav
            + ": "
            + " | ".join(
                failures or ["No repository candidates appear in the lockfile."]
            )
        )
        self.poms[key] = result
        raise result

    def _chain(self, coordinate, repositories, ancestors=()):
        if coordinate in ancestors:
            raise PomGap("The Maven parent chain has a cycle: " + coordinate.gav)
        if len(ancestors) > MAX_PARENT_DEPTH:
            raise PomGap("The Maven parent chain exceeds 20 levels: " + coordinate.gav)
        pom = self._load(coordinate, repositories)
        chain, diagnostics = [pom], []
        if pom.relocation:
            diagnostics.append("Maven relocation is unsupported: " + coordinate.gav)
        if any(pom.parent_fields.values()):
            try:
                context = _context(pom, pom.properties)
                values = [
                    interpolate(
                        pom.parent_fields[name], context, pom.profile_properties
                    )
                    for name in _FIELDS
                ]
                try:
                    parent = Coordinate(*values)
                except ValueError as error:
                    raise PomGap(
                        "The Maven parent coordinate is unresolved: " + str(error)
                    ) from error
                parents, parent_diagnostics = self._chain(
                    parent, self.repositories, (*ancestors, coordinate)
                )
                chain.extend(parents)
                diagnostics.extend(parent_diagnostics)
            except PomGap as error:
                diagnostics.append(str(error))
        return chain, diagnostics

    def declarations(self, coordinate, repositories):
        chain, diagnostics = self._chain(coordinate, sorted(repositories))
        properties, profiles = {}, set()
        trusted = not any(pom.relocation for pom in chain)
        for pom in reversed(chain):
            properties.update(pom.properties)
            profiles.difference_update(pom.properties)
            profiles.update(pom.profile_properties)
            context = _context(pom, properties)
            try:
                values = [
                    interpolate(context["project." + name], context, profiles)
                    for name in _FIELDS
                ]
                actual = Coordinate(*values)
                if actual != pom.coordinate:
                    raise PomGap(
                        "The POM coordinate does not match "
                        + pom.coordinate.gav
                        + ": "
                        + actual.gav
                    )
            except (PomGap, ValueError) as error:
                diagnostics.append(str(error))
                trusted = False
        context = _context(chain[0], properties)
        owner = next((pom for pom in chain if pom.declarations), None)
        declarations = []
        if owner:
            for index, raw in enumerate(owner.declarations):
                resolved = {}
                for name, value in raw.items():
                    try:
                        resolved[name] = interpolate(value, context, profiles).strip()
                    except (PomGap, RecursionError) as error:
                        diagnostics.append(str(error))
                        resolved[name] = ""
                declarations.append(
                    {
                        "raw": raw,
                        "resolved": resolved,
                        "declaring_pom": owner.url,
                        "evidence_url": owner.url
                        + "#licenses/license["
                        + str(index + 1)
                        + "]",
                        "usable": trusted,
                    }
                )
        if not declarations:
            diagnostics.append(
                "No license declaration appears in the available POM chain."
            )
        return (
            declarations,
            [item.coordinate.gav for item in chain],
            list(dict.fromkeys(diagnostics)),
        )
