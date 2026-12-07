# -*- coding: utf-8 -*-
from src.core.gdb import (
    default_gdb,
    ensure_feature_class,
    truncate_existing_fc,
    refresh_feature_class_indexes,
    refresh_map_layer,
    add_layer_to_map,
    add_fields_bulk,
    union_geometries,
)
from src.core.gml import pts_from_poslist, pts_from_coordinates, parse_gml_geometry_wkt, clean_field_name
from src.core.wfs import check_wfs_exception, is_wfs_truncated, feature_signature, should_stop_wfs_pagination
from src.core.teryt_ui import extract_teryt_code, build_teryt_lookups, resolve_uldk_boundary, BaseAreaTERYTMixin

__all__ = [
    "default_gdb",
    "ensure_feature_class",
    "truncate_existing_fc",
    "refresh_feature_class_indexes",
    "refresh_map_layer",
    "add_layer_to_map",
    "add_fields_bulk",
    "union_geometries",
    "pts_from_poslist",
    "pts_from_coordinates",
    "parse_gml_geometry_wkt",
    "clean_field_name",
    "check_wfs_exception",
    "is_wfs_truncated",
    "feature_signature",
    "should_stop_wfs_pagination",
    "extract_teryt_code",
    "build_teryt_lookups",
    "resolve_uldk_boundary",
    "BaseAreaTERYTMixin",
]
