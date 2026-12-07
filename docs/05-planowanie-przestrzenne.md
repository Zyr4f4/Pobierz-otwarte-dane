# 5. Planowanie przestrzenne

[← Powrót do strony głównej](../README.md)

### <b>18. Plany ogólne gmin - uchwalone (obowiązujące)</b>

Pobiera, przetwarza do geobazy (.gdb) i wizualizuje obowiązujące **Plany Ogólne Gmin (POG)** dla wskazanej gminy, całego powiatu lub województwa z oficjalnych rejestrów (Rejestr Urbanistyczny, WDU, BIP):
- **Konwersja wektorowa do geobazy:** Strumieniowy parser GML (schemat APP 2.0) wydobywa poligony do odrębnych klas obiektów w geobazie (*Strefy Planistyczne*, *Obszary Uzupełnienia Zabudowy (OUZ)*, *Obszary Zabudowy Śródmiejskiej (OZS)*, *Obszary Standardów Dostępności (OSD)*, *Granica Aktu Planowania*).
- **Wizualizacja i eksport:** Automatyczne dodawanie warstw do aktywnego widoku mapy w ArcGIS Pro z symbolizacją oraz generowanie interaktywnej mapy podglądowej HTML (Leaflet).

### <b>19. Plany ogólne gmin - projektowane (w opracowaniu)</b>

Pobiera, przetwarza do geobazy (.gdb) i wizualizuje projektowane **Plany Ogólne Gmin (POG)** będące w trakcie procedowania lub konsultacji społecznych (dla pojedynczej gminy, całego powiatu lub województwa).

### <b>20. Wczytaj plan ogólny z pliku (GML / ZIP)</b>

Wczytuje, konwertuje do klas obiektów geobazy (.gdb) i stylizuje lokalny plik planu ogólnego w formacie `.gml`, `.xml` lub `.zip` (np. pobrany bezpośrednio z BIP gminy), z opcją wygenerowania podglądu HTML Leaflet.

### <b>21. Usługi WMS planowania przestrzennego</b>

Dodaje oficjalne ogólnokrajowe usługi przeglądania WMS (uchwalone i projektowane POG, MPZP, SUiKZP) bezpośrednio do aktywnego okna mapy w ArcGIS Pro.
