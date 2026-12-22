# -*- coding: utf-8 -*-
import importlib
import os
import sys

base_dir = os.path.dirname(os.path.abspath(__file__))
if base_dir not in sys.path:
    sys.path.insert(0, base_dir)


class _LazyTool(object):
    """Wspólna klasa bazowa narzędzi .pyt delegująca leniwie do implementacji w src/."""

    _module_path = ""
    _class_name = ""
    label = ""
    description = ""
    category = ""
    canRunInBackground = False

    def __init__(self):
        cls = type(self)
        self.label = cls.label
        self.description = cls.description
        self.category = cls.category
        self.canRunInBackground = cls.canRunInBackground
        self._impl = None

    def _get_impl(self):
        if self._impl is None:
            mod = importlib.import_module(self._module_path)
            self._impl = getattr(mod, self._class_name)()
        return self._impl

    def getParameterInfo(self):
        return self._get_impl().getParameterInfo()

    def updateParameters(self, parameters):
        return self._get_impl().updateParameters(parameters)

    def updateMessages(self, parameters):
        return self._get_impl().updateMessages(parameters)

    def execute(self, parameters, messages):
        return self._get_impl().execute(parameters, messages)


# ==============================================================================
# FOLDER 1: Adresy i ulice - Państwowy Rejestr Granic
# ==============================================================================
class PobierzPunktyAdresoweKINA(_LazyTool):
    _module_path = "src.adresy.punkty"
    _class_name = "PobierzPunktyAdresoweKINAImpl"
    label = "Punkty adresowe (KINA)"
    description = "Pobiera punkty numeracji adresowej z usługi WFS Krajowej Integracji Numeracji Adresowej z automatycznym kafelkowaniem."
    category = "1. Adresy i ulice - Państwowy Rejestr Granic"


class PobierzUliceKINA(_LazyTool):
    _module_path = "src.adresy.ulice"
    _class_name = "PobierzUliceKINAImpl"
    label = "Osie ulic (KINA)"
    description = "Pobiera geometrie osi ulic i placów z usługi WFS Krajowej Integracji Numeracji Adresowej z automatycznym kafelkowaniem."
    category = "1. Adresy i ulice - Państwowy Rejestr Granic"


class GeokodowanieAdresuUUG(_LazyTool):
    _module_path = "src.adresy.geokodowanie"
    _class_name = "GeokodowanieAdresuUUGImpl"
    label = "Geokodowanie adresów (UUG)"
    description = "Wyszukuje i lokalizuje adresy z tabeli (osobne kolumny: miejscowość, ulica, numer oraz opcjonalnie gmina/powiat/TERYT lub filtr obszaru TERYT) za pomocą Uniwersalnej Usługi Geokodowania GUGiK."
    category = "1. Adresy i ulice - Państwowy Rejestr Granic"


# ==============================================================================
# FOLDER 2: Jednostki terytorialne - Państwowy Rejestr Granic
# ==============================================================================
class JednostkiPolicjiIStrazyGranicznej(_LazyTool):
    _module_path = "src.granice.policja_straz"
    _class_name = "JednostkiPolicjiIStrazyGranicznejImpl"
    label = "Jednostki Policji i Straży Granicznej"
    description = "Pobiera granice właściwości terytorialnej jednostek Policji (K01-K05) oraz Straży Granicznej (K08-K10) z usługi WFS Państwowego Rejestru Granic (PRG)."
    category = "2. Jednostki terytorialne - Państwowy Rejestr Granic"


class JednostkiStrazyIObronyCywilnej(_LazyTool):
    _module_path = "src.granice.straz_obrona"
    _class_name = "JednostkiStrazyIObronyCywilnejImpl"
    label = "Jednostki Straży Pożarnej i Obrony Cywilnej"
    description = "Pobiera granice właściwości terytorialnej jednostek Państwowej Straży Pożarnej (K06-K07) oraz Obrony Cywilnej (K11-K13) z usługi WFS Państwowego Rejestru Granic (PRG)."
    category = "2. Jednostki terytorialne - Państwowy Rejestr Granic"


class JednostkiProkuraturISadow(_LazyTool):
    _module_path = "src.granice.prokuratury_sady"
    _class_name = "JednostkiProkuraturISadowImpl"
    label = "Jednostki prokuratur i sądów"
    description = "Pobiera granice właściwości terytorialnej jednostek prokuratur (P01-P03) oraz sądów powszechnych i administracyjnych (S01-S04) z usługi WFS Państwowego Rejestru Granic (PRG)."
    category = "2. Jednostki terytorialne - Państwowy Rejestr Granic"


class JednostkiKAS(_LazyTool):
    _module_path = "src.granice.kas"
    _class_name = "JednostkiKASImpl"
    label = "Jednostki Krajowej Administracji Skarbowej"
    description = "Pobiera granice właściwości terytorialnej izb administracji skarbowej, urzędów celno-skarbowych oraz urzędów skarbowych z usługi WFS Państwowego Rejestru Granic (PRG)."
    category = "2. Jednostki terytorialne - Państwowy Rejestr Granic"


class JednostkiLasow(_LazyTool):
    _module_path = "src.granice.lasy"
    _class_name = "JednostkiLasowImpl"
    label = "Jednostki Lasów Państwowych"
    description = "Pobiera granice właściwości terytorialnej regionalnych dyrekcji Lasów Państwowych oraz nadleśnictw z usługi WFS Państwowego Rejestru Granic (PRG)."
    category = "2. Jednostki terytorialne - Państwowy Rejestr Granic"


class JednostkiWodIZeglugi(_LazyTool):
    _module_path = "src.granice.wody_zegluga"
    _class_name = "JednostkiWodIZeglugiImpl"
    label = "Jednostki gospodarki wodnej i żeglugi"
    description = "Pobiera granice właściwości terytorialnej regionalnych zarządów gospodarki wodnej i zarządów zlewni PGW Wody Polskie, urzędów morskich oraz urzędów żeglugi śródlądowej z usługi WFS Państwowego Rejestru Granic (PRG)."
    category = "2. Jednostki terytorialne - Państwowy Rejestr Granic"


class JednostkiArchiwow(_LazyTool):
    _module_path = "src.granice.archiwa"
    _class_name = "JednostkiArchiwowImpl"
    label = "Jednostki archiwów państwowych"
    description = "Pobiera granice właściwości terytorialnej archiwów państwowych z usługi WFS Państwowego Rejestru Granic (PRG)."
    category = "2. Jednostki terytorialne - Państwowy Rejestr Granic"


class ObszaryMorskieIPasWybrzeza(_LazyTool):
    _module_path = "src.granice.obszary_morskie"
    _class_name = "ObszaryMorskieIPasWybrzezaImpl"
    label = "Obszary morskie i pas wybrzeża"
    description = "Pobiera granice obszarów morskich RP (morze terytorialne, wody wewnętrzne, strefa ekonomiczna), pas techniczny, ochronny i nadbrzeżny oraz porty, przystanie i redy z usługi WFS Państwowego Rejestru Granic (PRG)."
    category = "2. Jednostki terytorialne - Państwowy Rejestr Granic"


class RejonyStatystyczneIObwodyGUS(_LazyTool):
    _module_path = "src.granice.gus"
    _class_name = "RejonyStatystyczneIObwodyGUSImpl"
    label = "Rejony statystyczne i obwody spisowe GUS"
    description = "Pobiera granice rejonów statystycznych oraz obwodów spisowych Głównego Urzędu Statystycznego (GUS) z usługi WFS Państwowego Rejestru Granic (PRG)."
    category = "2. Jednostki terytorialne - Państwowy Rejestr Granic"


# ==============================================================================
# FOLDER 3: Ewidencja Gruntów i Budynków
# ==============================================================================
class PobierzDzialkeULDK(_LazyTool):
    _module_path = "src.egib.uldk"
    _class_name = "PobierzDzialkeULDKImpl"
    label = "Obrys działek/obrębów/gmin/powiatów/województw (ULDK)"
    description = "Pobiera poligony działek, obrębów, gmin, powiatów lub województw za pomocą Usługi Lokalizacji Działek Katastralnych."
    category = "3. Ewidencja Gruntów i Budynków"


class PobierzSkorowidzEGIB(_LazyTool):
    _module_path = "src.egib.wfs_egib"
    _class_name = "PobierzSkorowidzEGIBImpl"
    label = "Obrys działek/budynków (WFS)"
    description = "Pobiera geometrie działek lub budynków ze zbiorczej usługi WFS EGiB dla podanego obszaru z podziałem na mniejsze kafelki."
    category = "3. Ewidencja Gruntów i Budynków"


# ==============================================================================
# FOLDER 4: Dane fotogrametryczne
# ==============================================================================
class PobierzOrtofotomape(_LazyTool):
    _module_path = "src.fotogrametria.orto"
    _class_name = "PobierzOrtofotomapeImpl"
    label = "Ortofotomapa"
    description = "Narysuj obszar lub wybierz warstwę, aby pobrać rastry z WFS dla wskazanych lat."
    category = "4. Dane fotogrametryczne"


class PobierzChmuryPunktow(_LazyTool):
    _module_path = "src.fotogrametria.lidar"
    _class_name = "PobierzChmuryPunktowImpl"
    label = "Chmury punktów LIDAR"
    description = "Narysuj obszar lub wybierz warstwę, aby pobrać chmury punktów z WFS dla wybranych układów wysokościowych."
    category = "4. Dane fotogrametryczne"


class PobierzNMTNMPT(_LazyTool):
    _module_path = "src.fotogrametria.nmt"
    _class_name = "PobierzNMTNMPTImpl"
    label = "NMT / NMPT"
    description = "Pobiera pliki NMT/NMPT z WFS GUGiK dla wybranego obszaru, nadaje układ 2180 i opcjonalnie tworzy mozaikę."
    category = "4. Dane fotogrametryczne"


class PobierzSkorowidzOrtofotomapy(_LazyTool):
    _module_path = "src.fotogrametria.skorowidze"
    _class_name = "PobierzSkorowidzOrtofotomapyImpl"
    label = "Skorowidz ortofotomapy"
    description = "Pobiera poligony arkuszy ortofotomapy z usługi WFS GUGiK do geobazy (najbardziej aktualne pokrycie, wybrane lata lub wszystkie dostępne roczniki)."
    category = "4. Dane fotogrametryczne"


class PobierzSkorowidzChmurPunktow(_LazyTool):
    _module_path = "src.fotogrametria.skorowidze"
    _class_name = "PobierzSkorowidzChmurPunktowImpl"
    label = "Skorowidz chmur punktów LIDAR"
    description = "Pobiera poligony arkuszy chmur punktów LIDAR (PL-EVRF2007-NH / PL-KRON86-NH) z usługi WFS GUGiK do geobazy."
    category = "4. Dane fotogrametryczne"


class PobierzSkorowidzNMTNMPT(_LazyTool):
    _module_path = "src.fotogrametria.skorowidze"
    _class_name = "PobierzSkorowidzNMTNMPTImpl"
    label = "Skorowidz NMT / NMPT"
    description = "Pobiera poligony arkuszy NMT/NMPT z usługi WFS GUGiK do geobazy z obsługą roczników, formatów i rozdzielczości."
    category = "4. Dane fotogrametryczne"


# ==============================================================================
# FOLDER 5: Planowanie przestrzenne
# ==============================================================================
class PobierzPOGUchwalone(_LazyTool):
    _module_path = "src.planowanie.pog_uchwalone"
    _class_name = "PobierzPOGUchwaloneImpl"
    label = "Plany ogólne gmin - uchwalone (obowiązujące)"
    description = "Pobiera i wizualizuje uchwalone (obowiązujące) plany ogólne gmin z oficjalnych rejestrów (Dzienniki Urzędowe, Rejestr Urbanistyczny, BIP). Brak wyboru gminy pobiera plany z całego powiatu, a brak wyboru powiatu – z całego województwa."
    category = "5. Planowanie przestrzenne"


class PobierzPOGProjektowane(_LazyTool):
    _module_path = "src.planowanie.pog_projektowane"
    _class_name = "PobierzPOGProjektowaneImpl"
    label = "Plany ogólne gmin - projektowane (w opracowaniu)"
    description = "Pobiera i wizualizuje projektowane plany ogólne gmin (w trakcie konsultacji / procedowania). Brak wyboru gminy pobiera projekty z całego powiatu, a brak wyboru powiatu – z całego województwa."
    category = "5. Planowanie przestrzenne"


class WczytajPOGPlik(_LazyTool):
    _module_path = "src.planowanie.pog_plik"
    _class_name = "WczytajPOGPlikImpl"
    label = "Wczytaj plan ogólny z pliku (GML / ZIP)"
    description = "Wczytuje, konwertuje do geobazy i stylizuje plany ogólne ze wskazanego pliku GML / XML lub archiwum ZIP pobranego z BIP gminy lub rejestru."
    category = "5. Planowanie przestrzenne"


class DodajPOGWMS(_LazyTool):
    _module_path = "src.planowanie.pog_wms"
    _class_name = "DodajPOGWMSImpl"
    label = "Usługi WMS planowania przestrzennego"
    description = "Dodaje oficjalne usługi przeglądania WMS (plany ogólne uchwalone i projektowane, MPZP, SUiKZP) bezpośrednio do aktywnej mapy."
    category = "5. Planowanie przestrzenne"


# ==============================================================================
# FOLDER 6: Topografia
# ==============================================================================
class PobierzBDOT10k(_LazyTool):
    _module_path = "src.paczki.bdot"
    _class_name = "PobierzBDOT10kImpl"
    label = "Paczka BDOT10k"
    description = "Pobiera paczki (SHP/GML) BDOT10k dla powiatów bezpośrednio z zasobów GUGiK."
    category = "6. Topografia"


class PobierzArchiwalnyBDOT10k(_LazyTool):
    _module_path = "src.paczki.bdot_archiwum"
    _class_name = "PobierzArchiwalnyBDOT10kImpl"
    label = "Paczka BDOT10k (archiwalna)"
    description = "Pobiera archiwalne paczki danych BDOT10k (SHP/GML) dla powiatów według stanu na koniec wskazanego roku z zasobów GUGiK."
    category = "6. Topografia"


class PobierzBDOO(_LazyTool):
    _module_path = "src.paczki.bdoo"
    _class_name = "PobierzBDOOImpl"
    label = "Baza danych obiektów ogólnogeograficznych"
    description = "Pobiera paczki Bazy Danych Obiektów Ogólnogeograficznych (BDOO, skala 1:250 000) dla wybranego województwa lub całej Polski z zasobów GUGiK (GML/ZIP) z opcjonalną konwersją warstw do geobazy i aktywnej mapy."
    category = "6. Topografia"


class PobierzPRNG(_LazyTool):
    _module_path = "src.paczki.prng"
    _class_name = "PobierzPRNGImpl"
    label = "Państwowy Rejestr Nazw Geograficznych (PRNG)"
    description = "Pobiera nazwy miejscowości oraz obiektów fizjograficznych z usługi WFS Państwowego Rejestru Nazw Geograficznych (PRNG) GUGiK do geobazy."
    category = "6. Topografia"


class PobierzModele3D(_LazyTool):
    _module_path = "src.paczki.modele3d"
    _class_name = "PobierzModele3DImpl"
    label = "Modele 3D budynków (LoD1 / LoD2)"
    description = "Pobiera paczki modeli 3D budynków LoD1 (cały kraj) i LoD2 (część kraju) w formacie CityGML dla wybranego powiatu lub całej Polski z otwartych danych GUGiK."
    category = "6. Topografia"


class PobierzSkorowidzModeli3D(_LazyTool):
    _module_path = "src.paczki.modele3d"
    _class_name = "PobierzSkorowidzModeli3DImpl"
    label = "Skorowidz modeli 3D budynków (LoD1 / LoD2)"
    description = "Tworzy skorowidz powiatów z adresami paczek modeli 3D budynków LoD1 (2019-2024) i LoD2 (2017) do pobrania."
    category = "6. Topografia"


class PobierzWizualizacjeBDOT10k(_LazyTool):
    _module_path = "src.paczki.wizualizacja_bdot"
    _class_name = "PobierzWizualizacjeBDOT10kImpl"
    label = "Wizualizacja kartograficzna BDOT10k"
    description = "Pobiera gotowe arkusze wizualizacji kartograficznej BDOT10k w formatach GeoTIFF oraz PDF dla skal 1:10 000, 1:25 000, 1:50 000 i 1:100 000 z otwartych zasobów GUGiK."
    category = "6. Topografia"


class PobierzSkorowidzWizualizacjiBDOT10k(_LazyTool):
    _module_path = "src.paczki.wizualizacja_bdot"
    _class_name = "PobierzSkorowidzWizualizacjiBDOT10kImpl"
    label = "Wizualizacja kartograficzna BDOT10k (skorowidze)"
    description = "Tworzy w geobazie skorowidz arkuszy wizualizacji kartograficznej BDOT10k (1:10 000 – 1:100 000) z adresami PDF i GeoTIFF oraz opcjonalną datą aktualności bazy BDOT10k z usługi WMS."
    category = "6. Topografia"


# ==============================================================================
# FOLDER 7: Paczki danych
# ==============================================================================
class PobierzRCN(_LazyTool):
    _module_path = "src.paczki.rcn"
    _class_name = "PobierzRCNImpl"
    label = "Dane z Rejestru Cen Nieruchomości (RCN)"
    description = "Pobiera dane o transakcjach na rynku nieruchomości (działki, lokale, budynki) z usługi WFS Rejestru Cen Nieruchomości GUGiK."
    category = "7. Paczki danych"


class PobierzStrefyTurbin(_LazyTool):
    _module_path = "src.paczki.turbiny"
    _class_name = "PobierzStrefyTurbinImpl"
    label = "Strefy wyłączone wokół turbin wiatrowych"
    description = "Pobiera turbiny wiatrowe oraz strefy wyłączone wokół turbin wiatrowych z usługi WFS BDOT10k GUGiK dla obszaru wskazanego warstwą poligonową lub narysowanego na mapie."
    category = "7. Paczki danych"


class PobierzPrzejazdyKolejowe(_LazyTool):
    _module_path = "src.paczki.przejazdy"
    _class_name = "PobierzPrzejazdyKolejoweImpl"
    label = "Przejazdy kolejowe"
    description = "Pobiera dane o przejazdach kolejowo-drogowych z usługi WFS GUGiK dla obszaru wskazanego warstwą poligonową lub narysowanego na mapie."
    category = "7. Paczki danych"


class PobierzCzasowyZakazPrzebywania(_LazyTool):
    _module_path = "src.paczki.zakaz_przebywania"
    _class_name = "PobierzCzasowyZakazPrzebywaniaImpl"
    label = "Czasowy zakaz przebywania (strefa buforowa)"
    description = "Pobiera obszary objęte czasowym zakazem przebywania w strefie nadgranicznej (strefa buforowa przy granicy polsko-białoruskiej) z usługi WFS Komendy Głównej Straży Granicznej (KGSG) do geobazy."
    category = "7. Paczki danych"


# ==============================================================================
# FOLDER 8: Dane innych instytucji
# ==============================================================================
class PobierzJakoscPowietrza(_LazyTool):
    _module_path = "src.instytucje.jakosc_powietrza"
    _class_name = "PobierzJakoscPowietrzaImpl"
    label = "Stacje jakości powietrza (GIOŚ)"
    description = "Pobiera dane o stacjach pomiarowych jakości powietrza z oficjalnego API GIOŚ (moduł IoT) wraz z bieżącym Polskim Indeksem Jakości Powietrza i stężeniami zanieczyszczeń (PM10, PM2.5, NO2, SO2, O3, CO) dla całej Polski, słownika TERYT lub wskazanego obszaru."
    category = "8. Dane innych instytucji"


class PobierzStacjeLadowaniaITankowania(_LazyTool):
    _module_path = "src.instytucje.stacje_paliw"
    _class_name = "PobierzStacjeLadowaniaITankowaniaImpl"
    label = "Stacje ładowania EV i paliw alternatywnych"
    description = "Pobiera dane o ogólnodostępnych stacjach ładowania pojazdów elektrycznych (EV) oraz stacjach tankowania wodoru (H2), CNG i LNG z rejestru EIPA UDT (moduł IoT) dla całej Polski, wg słownika TERYT (województwo/powiat) lub wskazanego obszaru."
    category = "8. Dane innych instytucji"


class PobierzDaneHydrologiczne(_LazyTool):
    _module_path = "src.instytucje.hydrologia"
    _class_name = "PobierzDaneHydrologiczneImpl"
    label = "Stacje hydrologiczne IMGW"
    description = "Pobiera dane o bieżących stanach wód, temperaturze, przepływie oraz stanach ostrzegawczych i alarmowych ze stacji hydrologicznych IMGW-PIB (moduł IoT) dla całej Polski, słownika TERYT lub wskazanego obszaru."
    category = "8. Dane innych instytucji"


# ==============================================================================
# FOLDER 9: Geologia
# ==============================================================================
class PobierzZlozaKopalin(_LazyTool):
    _module_path = "src.geologia.zloza"
    _class_name = "PobierzZlozaKopalinImpl"
    label = "Złoża kopalin"
    description = "Pobiera granice udokumentowanych złóż kopalin oraz wyselekcjonowanych złóż wybilansowanych (archiwalnych) z systemu MIDAS Państwowego Instytutu Geologicznego – PIB (PIG-PIB) do geobazy."
    category = "9. Geologia"


class PobierzObszaryITerenyGornicze(_LazyTool):
    _module_path = "src.geologia.obszary_tereny_gornicze"
    _class_name = "PobierzObszaryITerenyGorniczeImpl"
    label = "Obszary i tereny górnicze"
    description = "Pobiera granice obszarów górniczych i terenów górniczych (aktualnych oraz wyselekcjonowanych archiwalnych) z systemu MIDAS / Rejestru Obszarów Górniczych Państwowego Instytutu Geologicznego – PIB (PIG-PIB) do geobazy."
    category = "9. Geologia"


class PobierzOsuwiskaSOPO(_LazyTool):
    _module_path = "src.geologia.sopo"
    _class_name = "PobierzOsuwiskaSOPOImpl"
    label = "Osuwiska i tereny zagrożone ruchami masowymi"
    description = "Pobiera granice osuwisk, terenów zagrożonych ruchami masowymi oraz opcjonalnie szczegółowe elementy morfologii i strefy aktywności z systemu SOPO Państwowego Instytutu Geologicznego – PIB (PIG-PIB) do geobazy."
    category = "9. Geologia"


class Toolbox(object):
    def __init__(self):
        self.label = "Pobierz otwarte dane"
        self.alias = "GUGiK_tools"
        self.tools = [
            # 1. Adresy i ulice - Państwowy Rejestr Granic
            PobierzPunktyAdresoweKINA,
            PobierzUliceKINA,
            GeokodowanieAdresuUUG,
            # 2. Jednostki terytorialne - Państwowy Rejestr Granic
            JednostkiPolicjiIStrazyGranicznej,
            JednostkiStrazyIObronyCywilnej,
            JednostkiProkuraturISadow,
            JednostkiKAS,
            JednostkiLasow,
            JednostkiWodIZeglugi,
            JednostkiArchiwow,
            ObszaryMorskieIPasWybrzeza,
            RejonyStatystyczneIObwodyGUS,
            # 3. Ewidencja Gruntów i Budynków
            PobierzDzialkeULDK,
            PobierzSkorowidzEGIB,
            # 4. Dane fotogrametryczne
            PobierzOrtofotomape,
            PobierzChmuryPunktow,
            PobierzNMTNMPT,
            PobierzSkorowidzOrtofotomapy,
            PobierzSkorowidzChmurPunktow,
            PobierzSkorowidzNMTNMPT,
            # 5. Planowanie przestrzenne
            PobierzPOGUchwalone,
            PobierzPOGProjektowane,
            WczytajPOGPlik,
            DodajPOGWMS,
            # 6. Topografia
            PobierzBDOT10k,
            PobierzArchiwalnyBDOT10k,
            PobierzBDOO,
            PobierzPRNG,
            # Tymczasowo wyłączone (kod i metadane zachowane w repozytorium):
            # PobierzModele3D,
            # PobierzSkorowidzModeli3D,
            PobierzWizualizacjeBDOT10k,
            PobierzSkorowidzWizualizacjiBDOT10k,
            # 7. Paczki danych
            PobierzRCN,
            PobierzStrefyTurbin,
            PobierzPrzejazdyKolejowe,
            PobierzCzasowyZakazPrzebywania,
            # 8. Dane innych instytucji
            PobierzJakoscPowietrza,
            PobierzStacjeLadowaniaITankowania,
            PobierzDaneHydrologiczne,
            # 9. Geologia
            PobierzZlozaKopalin,
            PobierzObszaryITerenyGornicze,
            PobierzOsuwiskaSOPO,
        ]
