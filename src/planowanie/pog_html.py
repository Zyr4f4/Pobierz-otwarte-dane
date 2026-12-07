# -*- coding: utf-8 -*-
"""Generator interaktywnego podglądu wektorowego HTML (Leaflet) dla POG."""

import html
import json

from src.planowanie.pog_geo import KOLORY_STREF_POG


class POGHtmlMixin(object):
    """Generowanie raportów HTML/Leaflet z bezpiecznym escapowaniem XSS."""

    @classmethod
    def _item_to_geojson_geometry(cls, item, epsg):
        def _close_ring_wgs(ring):
            pts = [list(cls._coord_to_wgs84(pt[0], pt[1], epsg)) for pt in ring]
            if pts and pts[0] != pts[-1]:
                pts.append(list(pts[0]))
            return pts

        polys = item.get("polys")
        if polys:
            geo_polys = []
            for poly in polys:
                rings_wgs = [_close_ring_wgs(poly["exterior"])]
                for hole in poly.get("interiors", []):
                    rings_wgs.append(_close_ring_wgs(hole))
                geo_polys.append(rings_wgs)
            if len(geo_polys) == 1:
                return {"type": "Polygon", "coordinates": geo_polys[0]}
            return {"type": "MultiPolygon", "coordinates": geo_polys}

        rings_wgs = [_close_ring_wgs(r) for r in item.get("rings", [])]
        return {"type": "Polygon", "coordinates": rings_wgs}

    @staticmethod
    def _safe_json(obj):
        return (
            json.dumps(obj, ensure_ascii=False)
            .replace("<", "\\u003c")
            .replace(">", "\\u003e")
            .replace("&", "\\u0026")
        )

    @classmethod
    def generate_leaflet_html(cls, parsed_data, out_html_path, nazwa_gminy):
        """Generuje plik HTML z interaktywną mapą Leaflet i kafelkami Carto/GUGiK."""
        epsg = parsed_data.get("epsg", 2177)
        safe_title = html.escape(str(nazwa_gminy or ""))

        strefy_features = []
        present_symbols = {}
        for item in parsed_data.get("Strefy_Planistyczne", []):
            geom_json = cls._item_to_geojson_geometry(item, epsg)
            p = item["props"]
            sym = (p.get("symbol") or "INNA").strip().upper()
            col_info = KOLORY_STREF_POG.get(sym, KOLORY_STREF_POG["INNA"])
            present_symbols[sym] = col_info
            strefy_features.append({
                "type": "Feature",
                "properties": {
                    "layer": "Strefa Planistyczna",
                    "symbol": sym,
                    "nazwa": p.get("nazwa") or col_info["nazwa"],
                    "profil": p.get("profilPodstawowy") or "",
                    "profilDodatkowy": p.get("profilDodatkowy") or "",
                    "wysokosc": "-" if p.get("maksWysokosc") is None else p.get("maksWysokosc"),
                    "intensywnosc": "-" if p.get("maksIntensywnosc") is None else p.get("maksIntensywnosc"),
                    "biologiczny": "-" if p.get("minUdzialBiologiczny") is None else p.get("minUdzialBiologiczny"),
                    "color": col_info["kolor"]
                },
                "geometry": geom_json
            })

        ouz_features = []
        for item in parsed_data.get("Obszary_Uzupelnienia_Zabudowy_OUZ", []):
            p = item["props"]
            ouz_features.append({
                "type": "Feature",
                "properties": {
                    "layer": "Obszar Uzupełnienia Zabudowy (OUZ)",
                    "oznaczenie": p.get("oznaczenie") or "OUZ",
                    "nazwa": p.get("nazwa") or "Obszar Uzupełnienia Zabudowy"
                },
                "geometry": cls._item_to_geojson_geometry(item, epsg)
            })

        ozs_features = []
        for item in parsed_data.get("Obszary_Zabudowy_Srodmiejskiej_OZS", []):
            p = item["props"]
            ozs_features.append({
                "type": "Feature",
                "properties": {
                    "layer": "Obszar Zabudowy Śródmiejskiej (OZS)",
                    "oznaczenie": p.get("oznaczenie") or "OZS",
                    "nazwa": p.get("nazwa") or "Obszar Zabudowy Śródmiejskiej"
                },
                "geometry": cls._item_to_geojson_geometry(item, epsg)
            })

        osd_features = []
        for item in parsed_data.get("Obszary_Standardow_Dostepnosci_OSD", []):
            p = item["props"]
            osd_features.append({
                "type": "Feature",
                "properties": {
                    "layer": "Obszar Standardów Dostępności (OSD)",
                    "oznaczenie": p.get("oznaczenie") or "OSD",
                    "nazwa": p.get("nazwa") or "Obszar Standardów Dostępności"
                },
                "geometry": cls._item_to_geojson_geometry(item, epsg)
            })

        granica_features = []
        for item in parsed_data.get("Granica_Aktu_Planowania", []):
            p = item["props"]
            granica_features.append({
                "type": "Feature",
                "properties": {
                    "layer": "Granica Aktu Planowania",
                    "tytul": p.get("tytul") or "Plan Ogólny",
                    "status": p.get("status") or "",
                    "organ": p.get("organWydajacy") or "",
                    "data": p.get("dataUchwalenia") or ""
                },
                "geometry": cls._item_to_geojson_geometry(item, epsg)
            })

        strefy_json = cls._safe_json({"type": "FeatureCollection", "features": strefy_features})
        ouz_json = cls._safe_json({"type": "FeatureCollection", "features": ouz_features})
        ozs_json = cls._safe_json({"type": "FeatureCollection", "features": ozs_features})
        osd_json = cls._safe_json({"type": "FeatureCollection", "features": osd_features})
        granica_json = cls._safe_json({"type": "FeatureCollection", "features": granica_features})

        legend_items = []
        for code, info in sorted(present_symbols.items()):
            legend_items.append({"code": code, "name": info["nazwa"], "color": info["kolor"]})
        if not legend_items:
            for code, info in sorted(KOLORY_STREF_POG.items()):
                legend_items.append({"code": code, "name": info["nazwa"], "color": info["kolor"]})

        legend_items_json = cls._safe_json(legend_items)

        html_content = f"""<!DOCTYPE html>
<html lang="pl">
<head>
    <meta charset="utf-8" />
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Plan Ogólny: {safe_title} - Podgląd wektorowy</title>
    <link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css" />
    <script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js"></script>
    <style>
        html, body {{ margin: 0; padding: 0; width: 100%; height: 100%; font-family: 'Segoe UI', Tahoma, Geneva, Verdana, sans-serif; }}
        #map {{ width: 100%; height: 100%; }}
        .header-title {{
            position: absolute;
            top: 15px;
            left: 60px;
            z-index: 1000;
            background: rgba(255,255,255,0.95);
            padding: 8px 16px;
            border-radius: 6px;
            box-shadow: 0 2px 8px rgba(0,0,0,0.25);
            font-size: 15px;
            font-weight: 600;
            color: #111;
        }}
        .legend {{
            background: rgba(255,255,255,0.96);
            padding: 12px 16px;
            border-radius: 8px;
            box-shadow: 0 2px 10px rgba(0,0,0,0.25);
            max-height: 480px;
            overflow-y: auto;
            font-size: 12px;
            line-height: 18px;
        }}
        .legend h4 {{ margin: 0 0 8px 0; font-size: 13px; font-weight: 700; color: #222; border-bottom: 1px solid #ddd; padding-bottom: 4px; }}
        .legend-item {{ display: flex; align-items: center; margin-bottom: 5px; }}
        .color-box {{
            width: 16px;
            height: 16px;
            margin-right: 8px;
            border: 1px solid rgba(0,0,0,0.3);
            border-radius: 3px;
            flex-shrink: 0;
        }}
        .leaflet-popup-content {{ font-size: 12px; line-height: 1.5; }}
        .leaflet-popup-content b {{ color: #222; }}
    </style>
</head>
<body>
    <svg width="0" height="0" style="position:absolute;pointer-events:none" aria-hidden="true">
        <defs>
            <pattern id="pog-hatch-ouz" width="6" height="6" patternUnits="userSpaceOnUse">
                <line x1="3" y1="0" x2="3" y2="6" stroke="#535353" stroke-width="1" stroke-opacity="0.85" />
            </pattern>
            <pattern id="pog-hatch-ozs" width="6" height="6" patternUnits="userSpaceOnUse">
                <line x1="0" y1="3" x2="6" y2="3" stroke="#3c3c3c" stroke-width="1.1" stroke-opacity="0.9" />
            </pattern>
            <pattern id="pog-hatch-osd" width="8" height="8" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
                <line x1="0" y1="0" x2="0" y2="8" stroke="#005ca8" stroke-width="1" stroke-opacity="0.8" />
            </pattern>
        </defs>
    </svg>
    <div class="header-title">Plan Ogólny: {safe_title} (EPSG:{epsg})</div>
    <div id="map"></div>

    <script>
        function escHtml(s) {{
            return String(s == null ? "" : s)
                .replace(/&/g, "&amp;")
                .replace(/</g, "&lt;")
                .replace(/>/g, "&gt;")
                .replace(/"/g, "&quot;")
                .replace(/'/g, "&#39;");
        }}

        var esriImagery = L.tileLayer('https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{{z}}/{{y}}/{{x}}', {{
            maxZoom: 19,
            attribution: 'Tiles &copy; Esri &mdash; Esri, USGS'
        }});

        var esriTopo = L.tileLayer('https://server.arcgisonline.com/ArcGIS/rest/services/World_Topo_Map/MapServer/tile/{{z}}/{{y}}/{{x}}', {{
            maxZoom: 19,
            attribution: 'Tiles &copy; Esri &mdash; Esri, DeLorme, USGS'
        }});

        var esriStreet = L.tileLayer('https://server.arcgisonline.com/ArcGIS/rest/services/World_Street_Map/MapServer/tile/{{z}}/{{y}}/{{x}}', {{
            maxZoom: 19,
            attribution: 'Tiles &copy; Esri &mdash; Esri, DeLorme, NAVTEQ'
        }});

        var esriGray = L.tileLayer('https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Light_Gray_Base/MapServer/tile/{{z}}/{{y}}/{{x}}', {{
            maxZoom: 16,
            attribution: 'Tiles &copy; Esri'
        }});

        var ortoGugik = L.tileLayer.wms('https://mapy.geoportal.gov.pl/wss/service/PZGIK/ORTO/WMS/StandardResolution', {{
            layers: 'Raster',
            format: 'image/jpeg',
            transparent: false,
            maxZoom: 20,
            attribution: '&copy; GUGiK Geoportal'
        }});

        var map = L.map('map', {{
            layers: [esriImagery]
        }}).setView([52.0, 19.0], 7);

        var strefyRaw = {strefy_json};
        var ouzRaw = {ouz_json};
        var ozsRaw = {ozs_json};
        var osdRaw = {osd_json};
        var granicaRaw = {granica_json};

        var overlayMaps = {{}};
        var allBounds = L.latLngBounds([]);

        var strefyLayer = L.geoJSON(strefyRaw, {{
            style: function(f) {{
                return {{
                    fillColor: f.properties.color || '#BEBEBE',
                    weight: 0.8,
                    opacity: 0.9,
                    color: '#535353',
                    fillOpacity: 0.55
                }};
            }},
            onEachFeature: function(f, l) {{
                var p = f.properties;
                var html = "<b>" + escHtml(p.layer) + "</b><br>" +
                    "<b>Symbol:</b> " + escHtml(p.symbol) + "<br>" +
                    "<b>Nazwa:</b> " + escHtml(p.nazwa) + "<br>";
                if (p.profil) html += "<b>Profil podst.:</b> " + escHtml(p.profil) + "<br>";
                if (p.profilDodatkowy) html += "<b>Profil dodatk.:</b> " + escHtml(p.profilDodatkowy) + "<br>";
                if (p.wysokosc !== null && p.wysokosc !== undefined && p.wysokosc !== "" && p.wysokosc !== "-") html += "<b>Maks. wysokość:</b> " + escHtml(p.wysokosc) + " m<br>";
                if (p.intensywnosc !== null && p.intensywnosc !== undefined && p.intensywnosc !== "" && p.intensywnosc !== "-") html += "<b>Maks. intensywność:</b> " + escHtml(p.intensywnosc) + "<br>";
                if (p.biologiczny !== null && p.biologiczny !== undefined && p.biologiczny !== "" && p.biologiczny !== "-") html += "<b>Min. pow. biol.:</b> " + escHtml(p.biologiczny) + " %<br>";
                l.bindPopup(html);
            }}
        }}).addTo(map);
        if (strefyRaw.features.length > 0) {{
            overlayMaps["Strefy Planistyczne (" + strefyRaw.features.length + ")"] = strefyLayer;
            allBounds.extend(strefyLayer.getBounds());
        }}

        var ouzLayer = L.geoJSON(ouzRaw, {{
            style: {{
                fillColor: 'url(#pog-hatch-ouz)',
                weight: 1.2,
                opacity: 0.95,
                color: '#535353',
                dashArray: '6, 3',
                fillOpacity: 1
            }},
            onEachFeature: function(f, l) {{
                l.bindPopup("<b>" + escHtml(f.properties.layer) + "</b><br><b>Oznaczenie:</b> " + escHtml(f.properties.oznaczenie));
            }}
        }}).addTo(map);
        if (ouzRaw.features.length > 0) {{
            overlayMaps["Obszary Uzupełnienia Zabudowy (OUZ) (" + ouzRaw.features.length + ")"] = ouzLayer;
            allBounds.extend(ouzLayer.getBounds());
        }}

        var ozsLayer = L.geoJSON(ozsRaw, {{
            style: {{
                fillColor: 'url(#pog-hatch-ozs)',
                weight: 1.2,
                opacity: 0.95,
                color: '#3c3c3c',
                dashArray: '6, 3',
                fillOpacity: 1
            }},
            onEachFeature: function(f, l) {{
                l.bindPopup("<b>" + escHtml(f.properties.layer) + "</b><br><b>Oznaczenie:</b> " + escHtml(f.properties.oznaczenie));
            }}
        }}).addTo(map);
        if (ozsRaw.features.length > 0) {{
            overlayMaps["Obszary Zabudowy Śródmiejskiej (OZS) (" + ozsRaw.features.length + ")"] = ozsLayer;
            allBounds.extend(ozsLayer.getBounds());
        }}

        var osdLayer = L.geoJSON(osdRaw, {{
            style: {{
                fillColor: 'url(#pog-hatch-osd)',
                weight: 1.2,
                opacity: 0.95,
                color: '#004DA8',
                dashArray: '6, 3',
                fillOpacity: 1
            }},
            onEachFeature: function(f, l) {{
                l.bindPopup("<b>" + escHtml(f.properties.layer) + "</b><br><b>Oznaczenie:</b> " + escHtml(f.properties.oznaczenie));
            }}
        }}).addTo(map);
        if (osdRaw.features.length > 0) {{
            overlayMaps["Obszary Standardów Dostępności (OSD) (" + osdRaw.features.length + ")"] = osdLayer;
            allBounds.extend(osdLayer.getBounds());
        }}

        var granicaLayer = L.geoJSON(granicaRaw, {{
            style: {{
                fill: false,
                weight: 2.5,
                opacity: 1,
                color: '#111111'
            }},
            onEachFeature: function(f, l) {{
                var p = f.properties;
                var h = "<b>" + escHtml(p.layer) + "</b><br><b>Tytuł:</b> " + escHtml(p.tytul);
                if (p.organ) h += "<br><b>Organ:</b> " + escHtml(p.organ);
                if (p.data) h += "<br><b>Data uchwalenia:</b> " + escHtml(p.data);
                l.bindPopup(h);
            }}
        }}).addTo(map);
        if (granicaRaw.features.length > 0) {{
            overlayMaps["Granica Aktu Planowania"] = granicaLayer;
            allBounds.extend(granicaLayer.getBounds());
        }}

        var baseMaps = {{
            "Esri Satelita (Imagery)": esriImagery,
            "Esri Topografia (Topo)": esriTopo,
            "Esri Ulice (Streets)": esriStreet,
            "Esri Szary jasny": esriGray,
            "GUGiK Ortofotomapa (WMS)": ortoGugik
        }};
        L.control.layers(baseMaps, overlayMaps, {{ collapsed: false }}).addTo(map);

        if (allBounds.isValid()) {{
            map.fitBounds(allBounds, {{ padding: [20, 20] }});
        }}

        var legend = L.control({{ position: 'bottomright' }});
        legend.onAdd = function (map) {{
            var div = L.DomUtil.create('div', 'legend');
            div.innerHTML = '<h4>Strefy Planistyczne (MRiT)</h4>';
            var symbols = {legend_items_json};
            for (var i = 0; i < symbols.length; i++) {{
                var s = symbols[i];
                div.innerHTML += '<div class="legend-item"><div class="color-box" style="background:' + escHtml(s.color) + '"></div><b>' + escHtml(s.code) + '</b>: ' + escHtml(s.name) + '</div>';
            }}
            div.innerHTML += '<h4 style="margin-top:10px;">Obszary uzupełniające</h4>';
            div.innerHTML += '<div class="legend-item"><div class="color-box" style="background:repeating-linear-gradient(90deg, transparent, transparent 3px, #535353 3px, #535353 4px); border:1.5px dashed #535353;"></div><b>OUZ</b>: Uzupełnienie zabudowy</div>';
            div.innerHTML += '<div class="legend-item"><div class="color-box" style="background:repeating-linear-gradient(0deg, transparent, transparent 3px, #3c3c3c 3px, #3c3c3c 4px); border:1.5px dashed #3c3c3c;"></div><b>OZS</b>: Zabudowa śródmiejska</div>';
            div.innerHTML += '<div class="legend-item"><div class="color-box" style="background:repeating-linear-gradient(135deg, transparent, transparent 4px, #005ca8 4px, #005ca8 5px); border:1.5px dashed #004DA8;"></div><b>OSD</b>: Standardy dostępności</div>';
            div.innerHTML += '<div class="legend-item"><div class="color-box" style="background:transparent; border:2px solid #111;"></div><b>Granica</b> aktu planowania</div>';
            return div;
        }};
        legend.addTo(map);
    </script>
</body>
</html>
"""
        with open(out_html_path, "w", encoding="utf-8") as f:
            f.write(html_content)
