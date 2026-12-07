# 6. Topografia

[← Powrót do strony głównej](../README.md)

### <b>22. Paczka BDOT10k</b>

Pobiera aktualną paczkę danych BDOT10k dla wybranego powiatu w formacie .shp lub .gml bezpośrednio z zasobów otwartych GUGiK. Przy pobieraniu .shp istnieje możliwość automatycznego wypakowania, zaimportowania klas obiektów do bazy danych i dodania warstw do okna mapy. 

<img width="762" height="397" alt="image" src="https://github.com/user-attachments/assets/cf6b4517-cb82-4483-b025-d1fe3e787cfe" />

### <b>23. Paczka BDOT10k (archiwalna)</b>

Pobiera archiwalną paczkę danych BDOT10k dla wybranego powiatu według stanu na koniec wskazanego roku (od 2014 r.) w formacie .shp lub .gml. Przy pobieraniu .shp istnieje możliwość automatycznego dodania warstw do geobazy i okna mapy. 

<img width="713" height="337" alt="image" src="https://github.com/user-attachments/assets/3d033313-097c-4931-b252-6c18ee5a84b1" />

### <b>24. Baza danych obiektów ogólnogeograficznych</b>

Pobiera oficjalne paczki **Bazy Danych Obiektów Ogólnogeograficznych (BDOO)** (szczegółowość 1:250 000) bezpośrednio z zasobów otwartych GUGiK (`opendata.geoportal.gov.pl/bdoo/`) w formacie GML/ZIP:
- **Zakres przestrzenny:** Wybrane **Województwo** (lista TERYT) lub **Cała Polska** (`Polska_BDOO.zip`, z automatycznym rozpakowaniem 16 archiwów wojewódzkich).
- **Wersje rocznikowe:** Automatyczne wykrywanie najnowszej edycji za pośrednictwem usługi GUGiK oraz obsługa archiwalnych wydań (2015 oraz 2021–2026+).
- **Konwersja GML → GDB bez dodatkowych rozszerzeń:** Wbudowany strumieniowy parser GML obsługuje zarówno bieżący schemat BDOO 2.0 (w tym geometrie `gml:Curve`), jak i historyczny schemat 1.0 (2015), zapisując wszystkie klasy obiektów w układzie **EPSG:2180** do geobazy (`.gdb`).
- **Wizualizacja:** Automatyczne uporządkowanie warstw zgodnie ze specyfikacją kartograficzną BDOO/BDOT10k i dodanie ich do aktywnej mapy w dedykowanej grupie warstw.

### <b>25. Państwowy Rejestr Nazw Geograficznych (PRNG)</b>

Pobiera dane z oficjalnej usługi WFS Państwowego Rejestru Nazw Geograficznych (PRNG) GUGiK (`https://mapy.geoportal.gov.pl/wss/service/PZGiK/PRNG/WFS/GeographicalNames`) bezpośrednio do bazy danych Geodatabase.
- **Dostępne warstwy punktowe (5 warstw):**
  - Miejscowości – nazwy urzędowe (`PRNG_Miejscowosci_urzedowe`)
  - Miejscowości – nazwy pozostałe (`PRNG_Miejscowosci_pozostale`)
  - Obiekty fizjograficzne – nazwy urzędowe (`PRNG_Fizjografia_urzedowe`)
  - Obiekty fizjograficzne – nazwy pozostałe (`PRNG_Fizjografia_pozostale`)
  - Obiekty PRNG poza granicami RP (`PRNG_Poza_granicami_RP`)
- **Filtrowanie przestrzenne:** Możliwość pobrania danych dla obszaru całej Polski lub ograniczenia zasięgu za pomocą warstwy poligonowej / odręcznego obrysu.
- **Wzbogacona parametryzacja:** Opcjonalny filtr rodzaju obiektu fizjograficznego oraz opcja pobierania pełnej historii zmian nazewnictwa.

### <b>26. Wizualizacja kartograficzna BDOT10k</b>

Pobiera gotowe arkusze wizualizacji kartograficznej BDOT10k z otwartych danych GUGiK (`opendata.geoportal.gov.pl/Mapy/Topograficzne/`) w 4 skalach: **1:10 000**, **1:25 000**, **1:50 000** i **1:100 000**.
- **Formaty:** bezszwowe rastry **GeoTIFF (.tif)** z georeferencją, arkusze **PDF (.pdf)** lub oba formaty jednocześnie.
- **Określenie obszaru:** wskazany poligon / warstwa na mapie, kaskadowy wybór TERYT (Województwo -> Powiat -> Gmina) lub podanie godła / listy godeł PL-1992 (np. `N-34-139-A-c-1` albo `N-34-139`, które automatycznie rozwija się na arkusze w wybranej skali).
- **Wbudowany silnik godeł PL-1992 (`src/core/godla.py`):** wyznacza przecinające arkusze w milisekundach offline bez zapytań WFS/WMS, zapisuje metadane CSV i dodaje rastry GeoTIFF do grupy warstw na aktywnej mapie.

### <b>27. Wizualizacja kartograficzna BDOT10k (skorowidze)</b>

Tworzy w geobazie warstwę poligonową skorowidza arkuszy wizualizacji kartograficznej BDOT10k w układzie **EPSG:2180** (dla wybranej jednej lub wielu skal od **1:100 000** do **1:10 000**) i grupuje podwarstwy według skali na aktywnej mapie.
- **Zasięg:** cały kraj, kaskadowy wybór TERYT lub wskazany obszar/warstwa.
- **Pola:** `GODLO`, `SKALA`, `MIANOWNIK`, `GODLO_100K`, `NAZWA_100K`, `DATA_BDOT10K`, `URL_PDF`, `URL_GEOTIFF`.
- **Opcjonalna data aktualności:** zaznaczenie opcji pobierania dat z usługi WMS (`GetFeatureInfo`) uzupełnia równolegle pole `DATA_BDOT10K` (*Stan bazy BDOT10k na dzień*).
