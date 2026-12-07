# -*- coding: utf-8 -*-
"""Komunikacja z Rejestrem Urbanistycznym, WDU oraz pobieranie plików GML/ZIP dla POG."""

import datetime as _dt
import json
import os
import re
import shutil
import time as _time
import urllib.parse

try:
    import arcpy
except (ImportError, RuntimeError, Exception):
    arcpy = None

from src.utils import FileDownloader, HttpClient, ToolCancelled, load_teryt_db
from src.planowanie.pog_geo import to_ascii_name


class POGApiMixin(object):
    """Obsługa słownika gmin, zapytań API Rejestru Urbanistycznego i WDU oraz pobierania GML."""

    ALL_POW_TAG = "<Wszystkie powiaty w województwie>"
    ALL_GMI_TAG = "<Wszystkie gminy w powiecie>"

    WDU_CONFIG = {
        "02": ("https://edzienniki.duw.pl", "WDU_D"),
        "04": ("https://edziennik.bydgoszcz.uw.gov.pl", "WDU_C"),
        "06": ("https://edziennik.lublin.uw.gov.pl", "WDU_L"),
        "08": ("https://edziennik.gorzow.uw.gov.pl", "WDU_F"),
        "10": ("https://edziennik.lodzkie.eu", "WDU_E"),
        "12": ("https://edziennik.malopolska.uw.gov.pl", "WDU_K"),
        "14": ("https://edziennik.mazowieckie.pl", "WDU_W"),
        "16": ("https://edziennik.opole.uw.gov.pl", "WDU_O"),
        "18": ("https://edziennik.rzeszow.uw.gov.pl", "WDU_R"),
        "20": ("https://edziennik.bialystok.uw.gov.pl", "WDU_B"),
        "22": ("https://edziennik.gdansk.uw.gov.pl", "WDU_G"),
        "24": ("https://dzienniki.slask.eu", "WDU_S"),
        "26": ("https://edziennik.kielce.uw.gov.pl", "WDU_T"),
        "28": ("https://edziennik.olsztyn.uw.gov.pl", "WDU_N"),
        "30": ("https://edziennik.poznan.uw.gov.pl", "WDU_P"),
        "32": ("https://edziennik.szczecin.uw.gov.pl", "WDU_Z"),
    }

    RU_QUERY_URL = "https://rejestr-urbanistyczny.gov.pl/api/public/published/query"
    RU_DOWNLOAD_URL = "https://rejestr-urbanistyczny.gov.pl/api/public/published/{act_id}/download"
    # UWAGA: Backend Rejestru Urbanistycznego waliduje page.size względem wartości frontendu
    # (PAGE_SIZE_VALUES = [10, 25, 50]). Przekroczenie 50 (np. 100) zwraca HTTP 500 Internal Server Error.
    RU_PAGE_SIZE = 50
    RU_CACHE_TTL_S = 1800
    RU_FAIL_COOLDOWN_S = 60

    RU_STATUS_OBOWIAZUJACY = "prawnie wiążący lub realizowany"
    RU_STATUSY_PROJEKT = ("w opracowaniu", "w trakcie przyjmowania")

    _ru_index_cache = None
    _ru_index_time = 0.0
    _ru_fail_time = 0.0
    _ru_terc_cache = {}
    _last_target_terc6 = []
    _wdu_query_cache = {}

    @staticmethod
    def teryt6(teryt):
        """Zwraca 6-cyfrowy kod TERC gminy (WWPPGG) używany przez Rejestr Urbanistyczny."""
        digits = re.sub(r"\D", "", str(teryt))
        return digits[:6]

    @classmethod
    def get_target_communes(cls, woj_txt, pow_txt, gmi_txt):
        """
        Zwraca listę krotek (teryt, nazwa_gminy).
        Obsługuje pojedynczą gminę, cały powiat oraz całe województwo.
        """
        db = load_teryt_db()
        if not db:
            return []

        if gmi_txt and gmi_txt != cls.ALL_GMI_TAG:
            m = re.search(r"\(([^()]+)\)\s*$", gmi_txt)
            if m:
                raw_teryt = m.group(1).strip()
                nazwa_gmi = re.sub(r"\s*\([^()]+\)\s*$", "", gmi_txt).strip()
                res = [(raw_teryt, nazwa_gmi)]
                cls._last_target_terc6 = [cls.teryt6(t) for t, _ in res if cls.teryt6(t)]
                return res

        if pow_txt and pow_txt != cls.ALL_POW_TAG:
            m_pow = re.search(r"\(([^()]+)\)\s*$", pow_txt)
            if m_pow:
                pow_id = m_pow.group(1).strip()
                gminy_dict = db.get("gminy", {}).get(pow_id, {})
                result = []
                for t, n in sorted(gminy_dict.items(), key=lambda x: x[1]):
                    result.append((t, str(n).strip()))
                cls._last_target_terc6 = [cls.teryt6(t) for t, _ in result if cls.teryt6(t)]
                return result

        if woj_txt:
            m_woj = re.search(r"\(([^()]+)\)\s*$", woj_txt)
            if m_woj:
                woj_id = m_woj.group(1).strip()
                powiaty_dict = db.get("powiaty", {}).get(woj_id, {})
                result = []
                for p_id in sorted(powiaty_dict.keys()):
                    gminy_dict = db.get("gminy", {}).get(p_id, {})
                    for t, n in sorted(gminy_dict.items(), key=lambda x: x[1]):
                        result.append((t, str(n).strip()))
                cls._last_target_terc6 = [cls.teryt6(t) for t, _ in result if cls.teryt6(t)]
                return result

        cls._last_target_terc6 = []
        return []

    @classmethod
    def resolve_outputs(cls, out_dir, out_ws, messages):
        """Rozwiązuje ścieżki folderu wyjściowego i tworzy geobazę jeśli nie istnieje."""
        if not out_dir or not out_dir.strip():
            return None, None

        out_dir = os.path.abspath(out_dir.strip())
        os.makedirs(out_dir, exist_ok=True)

        if not out_ws or not out_ws.strip():
            out_ws = os.path.join(out_dir, "Plany_Ogolne.gdb")
        else:
            out_ws = os.path.normpath(out_ws.strip())
            if not os.path.isabs(out_ws):
                out_ws = os.path.normpath(os.path.join(out_dir, out_ws))

        low_ws = out_ws.lower()
        if not low_ws.endswith(".gdb") and not low_ws.endswith(".sde"):
            out_ws = os.path.join(out_ws, "Plany_Ogolne.gdb")

        if arcpy and out_ws.lower().endswith(".gdb") and not arcpy.Exists(out_ws):
            gdb_dir, gdb_name = os.path.split(out_ws)
            if not gdb_dir:
                gdb_dir = out_dir
            os.makedirs(gdb_dir, exist_ok=True)
            try:
                arcpy.management.CreateFileGDB(gdb_dir, gdb_name)
                messages.addMessage(f"Utworzono nową geobazę docelową: {out_ws}")
            except Exception as eg:
                messages.addWarningMessage(f"Nie udało się utworzyć geobazy {out_ws}: {eg}")

        return out_dir, out_ws

    @classmethod
    def find_wdu_gml_candidates(cls, teryt, nazwa_gminy):
        """Wyszukuje pliki GML w oficjalnym Wojewódzkim Dzienniku Urzędowym (Currenda API)."""
        teryt_clean = re.sub(r"\D", "", str(teryt))
        woj_code = teryt_clean[:2]
        if woj_code not in cls.WDU_CONFIG:
            return []

        server, prefix = cls.WDU_CONFIG[woj_code]
        ep = f"{server}/api/SearchLegalAct"

        nazwa_core = re.sub(r"\(.*?\)", "", nazwa_gminy).strip().lower()
        queries = [nazwa_core or nazwa_gminy, "planu ogólnego"]
        found_urls = []
        this_year = _dt.date.today().year
        start_year = max(2023, this_year - 4)
        search_years = list(range(this_year, start_year - 1, -1))
        name_pat = re.compile(
            r"(?:gmin[aeyę]|miasta|miejskiej|m\.)\s+" + re.escape(nazwa_core) + r"(?!\w)"
            + r"|(?<!\w)" + re.escape(nazwa_core) + r"(?!\w)"
        ) if nazwa_core else None

        for q, year in [(q, y) for y in search_years for q in queries]:
            if HttpClient.is_cancelled():
                raise ToolCancelled()
            try:
                cache_key = (woj_code, year, str(q).lower())
                now_ts = _time.time()
                cached = cls._wdu_query_cache.get(cache_key)
                if cached is not None and (now_ts - cached[1]) < cls.RU_CACHE_TTL_S:
                    acts = cached[0]
                else:
                    payload = json.dumps({"Title": q, "Year": year}).encode("utf-8")
                    headers = {"Content-Type": "application/json", "Accept": "application/json"}
                    data_bytes = HttpClient.fetch_bytes(ep, headers=headers, timeout=5, retries=1, data=payload)
                    if not data_bytes:
                        cls._wdu_query_cache[cache_key] = ([], now_ts)
                        continue
                    data = json.loads(data_bytes.decode("utf-8", errors="ignore"))
                    acts = data.get("LegalActs", [])
                    cls._wdu_query_cache[cache_key] = (acts, now_ts)
                for a in acts:
                    subj = (a.get("Subject") or "").lower()
                    pdf_url = a.get("PdfUrl") or ""
                    m_pos = re.search(r"position=(\d+)", pdf_url)
                    m_yr = re.search(r"year=(\d+)", pdf_url)
                    if not m_pos:
                        continue
                    pos = m_pos.group(1)
                    yr = m_yr.group(1) if m_yr else str(year)

                    has_plan = ("planu ogólnego" in subj or "plan ogólny" in subj or "planie ogólnym" in subj)
                    has_name = bool(name_pat and name_pat.search(subj))
                    if has_name and nazwa_core in ("góra", "biała", "dobra", "nowa", "stara"):
                        strict_pat = re.compile(r"(?:gmin[aeyę]|miasta|miejskiej|m\.)\s+" + re.escape(nazwa_core) + r"(?!\w)")
                        has_name = bool(strict_pat.search(subj))

                    if has_name and has_plan:
                        cands = [
                            f"{server}/{prefix}/{yr}/{pos}/Zalacznik1.gml",
                            f"{server}/{prefix}/{yr}/{pos}/zalacznik1.gml",
                            f"{server}/{prefix}/{yr}/{pos}/zalacznik.gml",
                            f"{server}/{prefix}/{yr}/{pos}/dane-przestrzenne.gml",
                        ]
                        try:
                            api_act = f"{server}/api/legalact?year={yr}&position={pos}"
                            act_bytes = HttpClient.fetch_bytes(api_act, timeout=3, retries=0)
                            if act_bytes:
                                act_json = json.loads(act_bytes.decode("utf-8", errors="ignore"))
                                for att in act_json.get("Attachments", []):
                                    fn = att.get("FileName", "")
                                    if fn.lower().endswith((".gml", ".zip")):
                                        cands.insert(0, f"{server}/{prefix}/{yr}/{pos}/{urllib.parse.quote(fn)}")
                        except ToolCancelled:
                            raise
                        except Exception:
                            pass

                        for c in cands:
                            if c not in found_urls:
                                found_urls.append(c)
                if found_urls:
                    break
            except ToolCancelled:
                raise
            except Exception:
                pass

        return found_urls

    @classmethod
    def _query_rejestr_pages(cls, terc_list=None):
        """Wysyła stronicowane zapytania POST do Rejestru Urbanistycznego (/api/public/published/query)."""
        headers = {"Content-Type": "application/json", "Accept": "application/json"}
        acts = []
        page_no, total_pages = 1, 1
        while page_no <= total_pages:
            if HttpClient.is_cancelled():
                raise ToolCancelled()
            payload = {
                "page": {
                    "number": page_no,
                    "size": cls.RU_PAGE_SIZE,
                    "sort": {"sortBy": "publishDate", "direction": "desc"}
                },
                "criteria": {
                    "query": None,
                    "parcelIdentifier": None,
                    "statusList": None,
                    "tercCodeList": list(terc_list) if terc_list else [],
                    "publishDateFrom": None,
                    "publishDateTo": None,
                    "planValidFrom": None,
                    "planValidTo": None,
                    "publishedActVersions": "CURRENT",
                    "planTypeList": ["MUNICIPAL_GENERAL_PLAN"],
                    "plansGroup": "MUNICIPAL_GENERAL_PLAN"
                }
            }
            raw = HttpClient.fetch_bytes(
                cls.RU_QUERY_URL, headers=headers, timeout=30, retries=3, delay=2.0,
                data=json.dumps(payload).encode("utf-8")
            )
            data = json.loads(raw.decode("utf-8"))
            acts.extend(data.get("publishedActs") or [])
            total_pages = int((data.get("pageInfo") or {}).get("totalPages") or 1)
            page_no += 1
            if page_no <= total_pages:
                HttpClient._interruptible_sleep(0.25)
        return acts

    @classmethod
    def get_rejestr_index(cls, messages=None, force=False):
        """Pobiera i buforuje pełny indeks aktualnych planów ogólnych z Rejestru Urbanistycznego."""
        now = _time.time()
        if (not force and cls._ru_index_cache is not None
                and (now - cls._ru_index_time) < cls.RU_CACHE_TTL_S):
            return cls._ru_index_cache

        if (not force and cls._ru_index_cache is None
                and (now - cls._ru_fail_time) < cls.RU_FAIL_COOLDOWN_S):
            return None

        try:
            acts = cls._query_rejestr_pages(terc_list=None)
        except ToolCancelled:
            raise
        except Exception as e:
            cls._ru_fail_time = _time.time()
            if messages:
                messages.addMessage(f"Rejestr Urbanistyczny chwilowo niedostępny ({e}) – używam źródeł zapasowych.")
            return None

        index = {}
        for a in acts:
            t6 = cls.teryt6(a.get("tercCode", ""))
            if t6:
                index.setdefault(t6, []).append(a)
        cls._ru_index_cache = index
        cls._ru_index_time = _time.time()
        cls._ru_fail_time = 0.0
        if messages:
            n_ob = sum(1 for a in acts if (a.get("spatialPlanningActStatus") or "") == cls.RU_STATUS_OBOWIAZUJACY)
            messages.addMessage(
                f"Rejestr Urbanistyczny: {len(acts)} planów ogólnych w {len(index)} gminach "
                f"(obowiązujących: {n_ob})."
            )
        return index

    @classmethod
    def find_rejestr_acts(cls, teryt, is_uchwalony, messages=None):
        """Zwraca listę aktów z Rejestru dla gminy pasujących do trybu (uchwalone / projekty)."""
        t6 = cls.teryt6(teryt)
        if not t6:
            return []

        now = _time.time()
        acts = None

        if cls._ru_index_cache is not None and (now - cls._ru_index_time) < cls.RU_CACHE_TTL_S:
            acts = cls._ru_index_cache.get(t6, [])

        if acts is None and t6 in cls._ru_terc_cache:
            cached_acts, cached_ts = cls._ru_terc_cache[t6]
            if (now - cached_ts) < cls.RU_CACHE_TTL_S:
                acts = cached_acts

        if acts is None:
            batch_tercs = cls._last_target_terc6 if (cls._last_target_terc6 and t6 in cls._last_target_terc6) else [t6]
            if len(batch_tercs) <= 50:
                if (now - cls._ru_fail_time) < cls.RU_FAIL_COOLDOWN_S:
                    return None
                try:
                    fetched = cls._query_rejestr_pages(terc_list=batch_tercs)
                    grouped = {code: [] for code in batch_tercs}
                    for a in fetched:
                        acode = cls.teryt6(a.get("tercCode", ""))
                        if acode:
                            grouped.setdefault(acode, []).append(a)
                    ts = _time.time()
                    for code, code_acts in grouped.items():
                        cls._ru_terc_cache[code] = (code_acts, ts)
                    cls._ru_fail_time = 0.0
                    acts = grouped.get(t6, [])
                    if messages and len(batch_tercs) > 1:
                        n_ob = sum(
                            1 for a in fetched
                            if (a.get("spatialPlanningActStatus") or "") == cls.RU_STATUS_OBOWIAZUJACY
                        )
                        messages.addMessage(
                            f"Rejestr Urbanistyczny (obszar): znaleziono {len(fetched)} planów ogólnych "
                            f"(obowiązujących: {n_ob})."
                        )
                except ToolCancelled:
                    raise
                except Exception as e:
                    cls._ru_fail_time = _time.time()
                    if messages:
                        messages.addMessage(f"Rejestr Urbanistyczny chwilowo niedostępny ({e}) – używam źródeł zapasowych.")
                    return None
            else:
                index = cls.get_rejestr_index(messages)
                if index is None:
                    return None
                acts = index.get(t6, [])

        if is_uchwalony:
            sel = [a for a in acts if (a.get("spatialPlanningActStatus") or "") == cls.RU_STATUS_OBOWIAZUJACY]
        else:
            sel = [a for a in acts if (a.get("spatialPlanningActStatus") or "") in cls.RU_STATUSY_PROJEKT]
        sel.sort(key=lambda a: (a.get("validFrom") or "", a.get("publishDate") or ""), reverse=True)
        return sel

    @classmethod
    def rejestr_status_summary(cls, teryt):
        """Krótki opis statusów POG gminy w Rejestrze (do komunikatów) lub None."""
        t6 = cls.teryt6(teryt)
        acts = None
        if cls._ru_index_cache is not None:
            acts = cls._ru_index_cache.get(t6, [])
        elif t6 in cls._ru_terc_cache:
            acts = cls._ru_terc_cache[t6][0]
        if acts is None:
            return None
        if not acts:
            return "brak wpisu planu ogólnego w Rejestrze Urbanistycznym"
        return ", ".join(sorted({a.get("spatialPlanningActStatus") or "?" for a in acts}))

    @classmethod
    def fetch_pog_gml(cls, teryt, nazwa_gminy, is_uchwalony, out_dir, overwrite, messages):
        """
        Pobiera plik GML planu ogólnego gminy:
        1) Rejestr Urbanistyczny, 2) Wojewódzki Dziennik Urzędowy (dla uchwalonych).
        """
        t6 = cls.teryt6(teryt)
        clean_nazwa = to_ascii_name(nazwa_gminy)
        base_tag = f"{clean_nazwa}_{t6}" if t6 else clean_nazwa
        suffix = "Plan_Ogolny" if is_uchwalony else "Projekt_Planu_Ogolnego"
        target_path = os.path.join(out_dir, f"{base_tag}_{suffix}.gml")

        if os.path.exists(target_path) and not overwrite:
            messages.addMessage(f"Używam istniejącego pobranego pliku: {os.path.basename(target_path)}")
            return target_path

        ru_acts = cls.find_rejestr_acts(teryt, is_uchwalony, messages)
        for act in (ru_acts or []):
            act_id = act.get("publishedActId")
            if act_id is None:
                continue
            url = cls.RU_DOWNLOAD_URL.format(act_id=act_id)
            res_path = cls._try_download_gml(url, base_tag, suffix, out_dir, target_path, messages, timeout=120)
            if res_path:
                messages.addMessage(
                    f" - {act.get('title', '')} | status: {act.get('spatialPlanningActStatus', '')}"
                    f" | obowiązuje od: {act.get('validFrom') or '-'}"
                )
                return res_path

        if is_uchwalony:
            for u in cls.find_wdu_gml_candidates(teryt, nazwa_gminy):
                res_path = cls._try_download_gml(u, base_tag, suffix, out_dir, target_path, messages)
                if res_path:
                    return res_path

        return None

    @classmethod
    def _try_download_gml(cls, url, base_tag, suffix, out_dir, target_path, messages, timeout=30):
        """Pobiera strumieniowo i weryfikuje pojedynczy URL GML lub archiwum ZIP."""
        if HttpClient.is_cancelled():
            raise ToolCancelled()
        dl_tmp = os.path.join(out_dir, f"{base_tag}_{suffix}_dl_tmp.bin")
        try:
            HttpClient.download_stream(url, dl_tmp, timeout=timeout, check_type="gml_or_zip")
            if not os.path.exists(dl_tmp) or os.path.getsize(dl_tmp) < 50:
                return None

            with open(dl_tmp, "rb") as fh:
                head = fh.read(4096)

            if head[:4] == b"PK\x03\x04":
                extract_dir = os.path.join(out_dir, f"{base_tag}_{suffix}_pliki")
                os.makedirs(extract_dir, exist_ok=True)
                FileDownloader().safe_extract_all(dl_tmp, extract_dir)
                found = cls._find_gml_in_dir(extract_dir)
                if found:
                    try:
                        shutil.copyfile(found, target_path)
                    except Exception:
                        pass
                    messages.addMessage(f"Pobrano i rozpakowano paczkę ZIP z adresem: {url}")
                    return found
                return None

            clean_head = cls._strip_bom(head.lstrip())
            if cls._is_valid_xml_content(clean_head):
                os.replace(dl_tmp, target_path)
                dl_tmp = None
                size_mb = os.path.getsize(target_path) / 1024 / 1024
                messages.addMessage(f"Pobrano plik GML z oficjalnego repozytorium: {url} ({size_mb:.2f} MB)")
                return target_path

        except ToolCancelled:
            raise
        except Exception as e:
            if messages:
                messages.addWarningMessage(f"Nie udało się pobrać pliku z {url}: {e}")
        finally:
            if dl_tmp and os.path.exists(dl_tmp):
                try:
                    os.remove(dl_tmp)
                except OSError:
                    pass
        return None

    @classmethod
    def _find_gml_in_dir(cls, directory):
        gml_cands = []
        xml_cands = []
        for root_d, _, files in os.walk(directory):
            for f in files:
                low = f.lower()
                if not low.endswith((".gml", ".xml")):
                    continue
                full = os.path.join(root_d, f)
                try:
                    sz = os.path.getsize(full)
                except OSError:
                    sz = 0
                is_noise = any(k in low for k in ("xades", "signature", "podpis", "metadata", "metadane"))
                if low.endswith(".gml"):
                    gml_cands.append((is_noise, -sz, full))
                else:
                    xml_cands.append((is_noise, -sz, full))
        if gml_cands:
            gml_cands.sort()
            return gml_cands[0][2]
        if xml_cands:
            xml_cands.sort()
            return xml_cands[0][2]
        return None
