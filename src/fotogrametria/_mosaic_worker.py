# -*- coding: utf-8 -*-
"""
Proces roboczy budujący pojedynczy Mosaic Dataset.

Uruchamiany przez narzędzie "Ortofotomapa" jako osobny proces (python.exe ze środowiska
ArcGIS Pro), dzięki czemu narzędzie nadrzędne może przerwać go po przekroczeniu limitu
czasu lub na żądanie użytkownika. Narzędzie geoprocessingu uruchomione w tym samym
procesie (arcpy) nie daje się przerwać z poziomu Pythona - stąd osobny proces.

Użycie: python.exe _mosaic_worker.py <job.json>

Kody wyjścia:
    0 - sukces
    2 - błąd podczas tworzenia mozaiki
    3 - nie udało się zaimportować arcpy / uzyskać licencji (narzędzie nadrzędne
        przełączy się wtedy na tryb w tym samym procesie)
"""
import sys
import json
import time


def _log(msg):
    sys.stdout.write(msg + "\n")
    sys.stdout.flush()


def main():
    if len(sys.argv) < 2:
        _log("ERROR: Brak pliku zadania.")
        return 2

    with open(sys.argv[1], "r", encoding="utf-8") as f:
        job = json.load(f)

    t0 = time.time()
    try:
        import arcpy  # noqa: import kosztowny (~10-30 s) - liczony do limitu czasu
    except Exception as e:  # ImportError, RuntimeError (brak licencji)
        _log(f"IMPORT_ERROR: {e}")
        return 3

    out_gdb = job["out_gdb"]
    md_name = job["md_name"]
    md_path = job["md_path"]
    rasters = job["rasters"]
    wkid = int(job.get("wkid", 2180))
    num_bands = job.get("num_bands")
    pixel_type = job.get("pixel_type")

    arcpy.env.overwriteOutput = True
    try:
        kwargs = {}
        if num_bands:
            kwargs["num_bands"] = int(num_bands)
        if pixel_type:
            kwargs["pixel_type"] = pixel_type
        try:
            arcpy.management.CreateMosaicDataset(out_gdb, md_name, arcpy.SpatialReference(wkid), **kwargs)
        except Exception:
            if not kwargs:
                raise
            # Niektóre kombinacje typu piksela/liczby kanałów mogą być odrzucone - próba bez nich
            arcpy.management.CreateMosaicDataset(out_gdb, md_name, arcpy.SpatialReference(wkid))

        # Jawne, "lekkie" ustawienia: bez piramid, statystyk, miniatur i podglądów
        # (te operacje czytają całe rastry i są główną przyczyną bardzo długiej pracy).
        arcpy.management.AddRastersToMosaicDataset(
            in_mosaic_dataset=md_path,
            raster_type="Raster Dataset",
            input_path=rasters,
            update_cellsize_ranges="UPDATE_CELL_SIZES",
            update_boundary="UPDATE_BOUNDARY",
            update_overviews="NO_OVERVIEWS",
            sub_folder="NO_SUBFOLDERS",
            duplicate_items_action="EXCLUDE_DUPLICATES",
            build_pyramids="NO_PYRAMIDS",
            calculate_statistics="NO_STATISTICS",
            build_thumbnails="NO_THUMBNAILS",
            estimate_statistics="NO_STATISTICS",
        )
    except Exception as e:
        try:
            msgs = arcpy.GetMessages(2)
        except Exception:
            msgs = ""
        _log(f"ERROR: {e} {msgs}".strip())
        return 2

    _log(f"DONE: {md_path} ({time.time() - t0:.0f} s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())