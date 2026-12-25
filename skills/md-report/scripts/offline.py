"""Bundle a trusted md-report page without fetching anything or modifying its source."""

import base64
import hashlib
import io
import re
import tarfile
from functools import lru_cache
from pathlib import Path
from urllib.parse import unquote, urlsplit
from xml.etree import ElementTree

from bs4 import BeautifulSoup
from PIL import Image

CACHE = Path.home() / ".cache" / "md-report"
PACKAGES = {
    "https://cdn.jsdelivr.net/npm/mathjax@3.2.2/es5/tex-svg.js": (
        "mathjax-3.2.2.tgz",
        "1b9c0a1c44df864e915690558e72adb9cc5203360daefd385084ced3b6c64c09",
        "es5/tex-svg-full.js",
    ),
    "https://cdnjs.cloudflare.com/ajax/libs/plotly.js/2.27.0/plotly-basic.min.js": (
        "plotly.js-basic-dist-min-2.27.0.tgz",
        "fa7b4ec4b6bffe996ad440fcdd2be569aff64440599c6befe81bfeec019191d9",
        "plotly-basic.min.js",
    ),
}
CSP = "default-src 'none'; base-uri 'none'; form-action 'none'; script-src 'unsafe-inline' data:; style-src 'unsafe-inline'; img-src data:; font-src data:"
LIMIT = 10_000_000


def _data(mime: str, value: bytes) -> str:
    """Return a data URL for already validated bytes."""
    return f"data:{mime};base64," + base64.b64encode(value).decode("ascii")


@lru_cache(maxsize=2)
def _script(url: str) -> tuple[str, str]:
    """Verify the exact npm archive and read its script and license in memory."""
    if url not in PACKAGES:
        raise ValueError("unsupported external script")
    archive, expected, member = PACKAGES[url]
    try:
        data = (CACHE / archive).read_bytes()
    except FileNotFoundError as exc:
        raise ValueError(
            f"missing {archive} in {CACHE}, see remote.md for local setup"
        ) from exc
    if hashlib.sha256(data).hexdigest() != expected:
        raise ValueError(f"bad checksum for {archive}")
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as disk:
        script = disk.extractfile("package/" + member).read()
        license_text = disk.extractfile("package/LICENSE").read().decode()
    return _data("text/javascript", script), archive + "\n" + license_text


def _check_style(css: str) -> None:
    """Allow local paint servers such as url(#arrow), reject other CSS loads."""
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.DOTALL)
    if re.search(r"@import\b", css, re.IGNORECASE):
        raise ValueError("external CSS import")
    for match in re.finditer(r"url\s*\(([^)]*)\)", css, re.IGNORECASE):
        target = match[1].strip().strip("'\"")
        if not target.startswith("#"):
            name = (
                Path(urlsplit(target).path).name[:80]
                if not target.startswith("data:")
                else "embedded resource"
            )
            raise ValueError(f"external or unbundled CSS resource {name!r}")


def _check_svg(data: bytes) -> None:
    """Require a self-contained SVG, including its style and font references."""
    text = data.decode("utf-8-sig")
    if re.search(r"<!ENTITY|<\?xml-stylesheet", text, re.IGNORECASE):
        raise ValueError("external SVG reference")
    try:
        root = ElementTree.fromstring(text)
    except ElementTree.ParseError as exc:
        raise ValueError("invalid SVG") from exc
    if root.tag.split("}")[-1] != "svg":
        raise ValueError("expected an SVG image")
    for node in root.iter():
        tag = node.tag.split("}")[-1].lower()
        if tag in {"script", "foreignobject"}:
            raise ValueError("active content in SVG")
        if tag == "style":
            _check_style("".join(node.itertext()))
        for attr, value in node.attrib.items():
            if (
                attr.split("}")[-1].lower()
                in {
                    "href",
                    "src",
                }
                and not value.strip().startswith("#")
                and not re.fullmatch(
                    r"data:image/(?:png|jpeg|webp);base64,[a-zA-Z0-9+/=\s]+", value
                )
            ):
                raise ValueError("external or unbundled SVG asset")
            _check_style(value)


def _image(data: bytes, svg: bool) -> str:
    """Check the image itself before including it in a single-file report."""
    if len(data) > LIMIT:
        raise ValueError("image exceeds the delivery size limit")
    if svg:
        _check_svg(data)
        return _data("image/svg+xml", data)
    with Image.open(io.BytesIO(data)) as img:
        if img.format not in {"PNG", "JPEG", "WEBP", "GIF"}:
            raise ValueError("unsupported report image")
        mime = Image.MIME[img.format]
        img.verify()
    return _data(mime, data)


def _asset(ref: str, base: Path) -> str:
    """Allow only image files contained in the resolved report directory."""
    if ref.startswith("data:"):
        prefix, _, payload = ref.partition(",")
        if prefix not in {
            f"data:image/{s};base64" for s in ("png", "jpeg", "webp", "gif", "svg+xml")
        }:
            raise ValueError("expected a base64 image")
        return _image(base64.b64decode(payload, validate=True), "svg+xml" in prefix)
    url = urlsplit(ref)
    name = unquote(url.path)
    if (
        url.scheme
        or url.netloc
        or url.query
        or url.fragment
        or not name
        or "\\" in name
        or Path(name).is_absolute()
        or ".." in Path(name).parts
    ):
        raise ValueError("image must be relative to the report directory")
    path = (base / name).resolve(strict=True)
    if not path.is_relative_to(base.resolve()) or not path.is_file():
        raise ValueError("image outside report folder")
    return _image(path.read_bytes(), path.suffix.lower() == ".svg")


def _bundle(page: Path) -> str:
    """Inline approved dependencies and local images in one md-report document."""
    doc = BeautifulSoup(page.read_text(encoding="utf-8"), "html.parser")
    if (
        not doc.select_one("meta[name=generator][content=md-report]")
        or not doc.head
        or not doc.main
    ):
        raise ValueError("use a page from md-report build.py")
    if doc.select(
        "base,iframe,object,embed,source,video,audio,[srcset],[poster],meta[http-equiv]"
    ):
        raise ValueError("unbundled media, frames or page redirects")
    for tag in doc.select("link"):
        if not tag.get("href", "").startswith(
            ("https://fonts.googleapis.com/", "https://fonts.gstatic.com/")
        ) and tag.get("href") not in (
            "https://fonts.googleapis.com",
            "https://fonts.gstatic.com",
        ):
            raise ValueError("unbundled stylesheet or link resource")
        tag.decompose()
    for node in doc.select("style,[style]"):
        _check_style(node.get("style", "") if node.name != "style" else node.get_text())
    for svg in doc.select("svg"):
        for node in svg.find_all(True):
            for value in node.attrs.values():
                if isinstance(value, str):
                    _check_style(value)
    for node in doc.select("img,image"):
        attr = (
            "src"
            if node.name == "img"
            else ("href" if node.has_attr("href") else "xlink:href")
        )
        ref = node.get(attr, "")
        try:
            node[attr] = _asset(ref, page.parent)
        except (OSError, ValueError) as exc:
            name = (
                "inline image"
                if ref.startswith("data:")
                else Path(unquote(urlsplit(ref).path)).name[:100]
            )
            raise ValueError(f"could not bundle {name!r}. {exc}") from exc
        node.attrs.pop("loading", None)
    for node in doc.select("[href],[xlink\\:href],[src]"):
        if node.name in {"img", "image", "script"}:
            continue
        link = node.get("href", node.get("xlink:href", ""))
        if link.startswith("#") or (
            node.name == "a" and urlsplit(link).scheme in {"https", "http", "mailto"}
        ):
            continue
        raise ValueError("unbundled local link or resource")
    for node in doc.select("script[src]"):
        node["src"], notice = _script(node["src"])
        license_tag = doc.new_tag("script", type="text/plain")
        license_tag.string = notice
        doc.head.append(license_tag)
    # Keep deferred scripts deferred. Running them inline would change startup order.
    policy = doc.new_tag(
        "meta", attrs={"http-equiv": "Content-Security-Policy", "content": CSP}
    )
    doc.head.insert(0, policy)
    css = doc.new_tag("style")
    css.string = Path(__file__).with_name("offline.css").read_text(encoding="utf-8")
    doc.head.append(css)
    result = str(doc)
    if len(result.encode()) >= LIMIT:
        raise ValueError("offline HTML is 10 MB or larger, reduce the image sizes")
    return result
