# 7. Paczki danych

[← Powrót do strony głównej](../README.md)

### <b>28. Dane z Rejestru Cen Nieruchomości (RCN)</b>

Pobiera dane o transakcjach na rynku nieruchomości ze zbiorczej usługi WFS Rejestru Cen Nieruchomości GUGiK.
- **Dostępne warstwy:** Działki (poligony), Lokale (punkty), Budynki (poligony).
- **Określenie obszaru:** Kaskadowy wybór z bazy TERYT (Województwo -> Powiat -> opcjonalnie Gmina) LUB wskazanie obszaru na mapie (narzędzie odręczne / warstwa).
- **Filtrowanie dat:** Opcjonalny filtr zakresu dat transakcji (od - do) za pomocą kalendarza.
- **Zapis:** Bezpośredni zapis do geobazy z podziałem na atrybuty transakcyjne (cena, data, powierzchnia, udziały).

### <b>29. Strefy wyłączone wokół turbin wiatrowych</b>

Pobiera dane z usługi WFS BDOT10k GUGiK (MasztyStrefyWylaczone) dla obszaru wskazanego istniejącą warstwą poligonową lub narysowanego na mapie (ołówek).
- **Dostępne warstwy:** Strefy wyłączone wokół turbin wiatrowych (poligony zachodzące na obszar w całości) oraz Turbiny wiatrowe (punkty generowane ściśle dla pobranych stref na podstawie zgodności Lokalnego ID w relacji 1:1).
- **Atrybuty:** Lokalny ID oraz Wysokość masztu turbiny (liczba).
- **Zapis:** Warstwy `Turbiny_wiatrowe` i `Strefy_wylaczone_turbin` w geobazie – z opcją nadpisania lub dopisywania nowych obiektów (z pominięciem już zapisanych identyfikatorów).

### <b>30. Przejazdy kolejowe</b>

Pobiera dane o przejazdach kolejowo-drogowych z oficjalnej usługi WFS GUGiK (`https://mapy.geoportal.gov.pl/wss/service/wfs/sdi/Przejazdy`) dla obszaru wskazanego istniejącą warstwą poligonową lub narysowanego na mapie (ołówek).
- **Zakres operatorów:** Usługa udostępnia warstwy 13 zarządców infrastruktury kolejowej (m.in. PKP PLK, PKP LHS, DSDiK Wrocław, Warszawska Kolej Dojazdowa, PKP SKM w Trójmieście, CARGOTOR, Jastrzębska Spółka Kolejowa, PMT Linie Kolejowe, Infra SILESIA, KPK-LK, MB Infrastruktura, EUROTERMINAL SŁAWKÓW, PGNiG TERMIKA).
- **Wybór:** Domyślnie pobierane są dane dla wszystkich operatorów. Opcjonalny checkbox pozwala na włączenie filtru i wybór konkretnego operatora (lub kilku) z predefiniowanej listy.
- **Kompletne atrybuty:** Zapisywane są wszystkie kolumny udostępniane przez usługę (OGR_FID, GML_ID, NAZWA, KATEGORIA, STAC_SZLAK, IDDE, SEARCH) oraz dodatkowo OPERATOR.
- **Zapis do geobazy:** Domyślnie zapis do jednej wspólnej warstwy punktowej `Przejazdy_kolejowe` z opcją rozbicia na osobne warstwy dla każdego operatora oraz obsługą nadpisywania (bez utraty połączenia warstwy w oknie mapy) bądź dopisywania nowych obiektów bez duplikatów.

### <b>31. Czasowy zakaz przebywania (strefa buforowa KGSG)</b>

Pobiera dane o obszarach objętych czasowym zakazem przebywania w strefie nadgranicznej (strefa buforowa przy granicy polsko-białoruskiej) z oficjalnej usługi WFS Komendy Głównej Straży Granicznej (KGSG) (`https://mapy.geoportal.gov.pl/wss/ext/KGSG/CzasowyZakazPrzebywania?Request=GetCapabilities&service=WFS`) bezpośrednio do bazy danych Geodatabase.

- **Zakres przestrzenny:**
  - *Wszystkie obiekty (cała strefa buforowa)* – domyślne pobranie pełnego aktualnego zasięgu strefy buforowej wzdłuż granicy państwowej.
  - *Wskaż obszar na mapie (ołówek) lub wybierz warstwę* – ograniczenie do narysowanego poligonu lub warstwy z opcją pobrania całych przecinających poligonów bądź precyzyjnego ich docięcia (Clip).
  - *Kaskadowy wybór z listy TERYT (Województwo -> Powiat)* – filtrowanie według jednostek podziału terytorialnego (np. województwo podlaskie, powiat hajnowski, białostocki, sokólski) z automatycznym pobieraniem granic z ULDK.
- **Komplet atrybutów:** Numer/oznaczenie strefy (`STREFA`), powierzchnia i obwód ze źródła (`AREA_GEO`, `PERIM_GEO`, `SHAPE_LENG`, `SHAPE_LE_1`, `SHAPE_AREA`), wyliczona powierzchnia w hektarach (`POW_HA`), wyliczony obwód w kilometrach (`OBWOD_KM`), data pobrania danych (`DATA_POBRANIA`) oraz źródło danych (`ZRODLO`).
- **Zapis i wizualizacja:** Bezpieczny zapis do geobazy projektu (`Czasowy_zakaz_przebywania`) z obsługą `TruncateTable` przy nadpisywaniu (zachowanie stylizacji w projekcie) oraz automatycznym dodaniem warstwy do aktywnego widoku mapy w ArcGIS Pro.
