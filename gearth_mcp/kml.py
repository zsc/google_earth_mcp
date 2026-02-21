from __future__ import annotations

import re
from typing import Any, Iterable


_ID_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_.-]*$")


def validate_kml_id(value: str) -> None:
    if not _ID_RE.match(value):
        raise ValueError(
            "Invalid id. Use pattern: ^[A-Za-z_][A-Za-z0-9_.-]*$ (example: pm_001)"
        )


def xml_escape(text: str) -> str:
    return (
        text.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
        .replace("'", "&apos;")
    )


def cdata(text: str) -> str:
    safe = text.replace("]]>", "]]]]><![CDATA[>")
    return f"<![CDATA[{safe}]]>"


def _fmt_coord(coord: Iterable[float]) -> str:
    lon, lat, *rest = list(coord)
    alt = rest[0] if rest else 0.0
    return f"{lon},{lat},{alt}"


def _render_style(style: dict[str, Any] | None) -> str:
    if not style:
        return ""

    parts: list[str] = []

    icon_href = style.get("icon_href")
    label_scale = style.get("label_scale")
    if icon_href is not None or label_scale is not None:
        icon_parts: list[str] = []
        if label_scale is not None:
            try:
                icon_parts.append(f"<scale>{float(label_scale)}</scale>")
            except Exception:
                pass
        if icon_href is not None:
            icon_parts.append(f"<Icon><href>{xml_escape(str(icon_href))}</href></Icon>")
        parts.append("<IconStyle>" + "".join(icon_parts) + "</IconStyle>")

    if label_scale is not None:
        try:
            parts.append(f"<LabelStyle><scale>{float(label_scale)}</scale></LabelStyle>")
        except Exception:
            pass

    line_width = style.get("line_width")
    line_color = style.get("line_color")
    if line_width is not None or line_color is not None:
        ls_parts: list[str] = []
        if line_color is not None:
            ls_parts.append(f"<color>{xml_escape(str(line_color))}</color>")
        if line_width is not None:
            try:
                ls_parts.append(f"<width>{float(line_width)}</width>")
            except Exception:
                pass
        parts.append("<LineStyle>" + "".join(ls_parts) + "</LineStyle>")

    poly_color = style.get("poly_color") or style.get("polyColor")
    if poly_color is not None:
        parts.append(f"<PolyStyle><color>{xml_escape(str(poly_color))}</color></PolyStyle>")

    if not parts:
        return ""
    return "<Style>" + "".join(parts) + "</Style>"


def render_feature(feature: dict[str, Any]) -> str:
    feature_id = str(feature.get("id") or "")
    validate_kml_id(feature_id)

    name = feature.get("name")
    description = feature.get("description")
    style = feature.get("style")

    geom = feature.get("geometry") or {}
    geom_type = str(geom.get("type") or "")

    placemark_parts: list[str] = [f'<Placemark id="{xml_escape(feature_id)}">']
    if name is not None:
        placemark_parts.append(f"<name>{xml_escape(str(name))}</name>")
    if description is not None:
        placemark_parts.append(f"<description>{cdata(str(description))}</description>")
    placemark_parts.append(_render_style(style if isinstance(style, dict) else None))

    if geom_type == "Point":
        coords = geom.get("coordinates") or []
        placemark_parts.append(
            "<Point><coordinates>" + xml_escape(_fmt_coord(coords)) + "</coordinates></Point>"
        )
    elif geom_type == "LineString":
        coords = geom.get("coordinates") or []
        coord_text = "\n".join(_fmt_coord(c) for c in coords)
        placemark_parts.append(
            "<LineString><tessellate>1</tessellate><coordinates>"
            + xml_escape(coord_text)
            + "</coordinates></LineString>"
        )
    elif geom_type == "Polygon":
        rings = geom.get("coordinates") or []
        outer = rings[0] if rings else []
        coord_text = "\n".join(_fmt_coord(c) for c in outer)
        placemark_parts.append(
            "<Polygon><tessellate>1</tessellate><outerBoundaryIs><LinearRing><coordinates>"
            + xml_escape(coord_text)
            + "</coordinates></LinearRing></outerBoundaryIs></Polygon>"
        )
    else:
        raise ValueError(f"Unsupported geometry type: {geom_type}")

    placemark_parts.append("</Placemark>")
    return "".join(placemark_parts)


def count_placemarks(kml_document_xml: str) -> int:
    return len(re.findall(r"<\s*Placemark\b", kml_document_xml, flags=re.IGNORECASE))


def render_bootstrap_kml(
    *,
    live_url: str,
    refresh_mode: str,
    refresh_interval_s: float,
    view_refresh_mode: str,
    view_refresh_time_s: float,
    view_format: str | None,
) -> str:
    link_parts: list[str] = [f"<href>{xml_escape(live_url)}</href>"]
    link_parts.append(f"<refreshMode>{xml_escape(refresh_mode)}</refreshMode>")
    if refresh_mode == "onInterval":
        link_parts.append(f"<refreshInterval>{float(refresh_interval_s)}</refreshInterval>")

    link_parts.append(f"<viewRefreshMode>{xml_escape(view_refresh_mode)}</viewRefreshMode>")
    if view_refresh_mode in ("onStop", "onRegion", "onRequest"):
        link_parts.append(f"<viewRefreshTime>{float(view_refresh_time_s)}</viewRefreshTime>")
        if view_format:
            link_parts.append(f"<viewFormat>{xml_escape(view_format)}</viewFormat>")

    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<kml xmlns="http://www.opengis.net/kml/2.2">'
        "<Document>"
        "<name>GEARTH MCP (bootstrap)</name>"
        "<NetworkLink>"
        "<name>GEARTH MCP Live</name>"
        "<refreshVisibility>0</refreshVisibility>"
        "<flyToView>0</flyToView>"
        "<Link>"
        + "".join(link_parts)
        + "</Link>"
        "</NetworkLink>"
        "</Document>"
        "</kml>"
    )


def render_live_kml(
    *,
    min_refresh_period_s: float,
    kml_document_xml: str | None,
    features: dict[str, dict[str, Any]],
) -> str:
    if kml_document_xml is None:
        placemarks = "".join(render_feature(f) for f in features.values())
        kml_document_xml = "<Document><name>GEARTH MCP (live)</name>" + placemarks + "</Document>"

    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<kml xmlns="http://www.opengis.net/kml/2.2">'
        "<NetworkLinkControl>"
        f"<minRefreshPeriod>{float(min_refresh_period_s)}</minRefreshPeriod>"
        "</NetworkLinkControl>"
        + kml_document_xml
        + "</kml>"
    )
