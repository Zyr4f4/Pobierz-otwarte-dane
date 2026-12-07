# -*- coding: utf-8 -*-
import os
import re
import csv
import time
import json
import random
import shutil
import hashlib
import tempfile
import zipfile
import threading
import contextlib
import concurrent.futures
import http.client
import urllib.request
import urllib.parse
import urllib.error
import xml.etree.ElementTree as ET
import ssl
import zlib

CURRENT_VERSION = "1.0.0"
REPO_URL = "https://github.com/Zyr4f4/Pobierz-otwarte-dane"
LINKEDIN_URL = "https://www.linkedin.com/in/mateusz-luba%C5%84ski/"

try:
    import arcpy
except (ImportError, RuntimeError, Exception):
    arcpy = None


class DownloadError(Exception):
    """Błąd pobierania lub rozpakowania pliku."""
    pass


class ToolCancelled(Exception):
    """Przerwanie operacji przez użytkownika."""
    pass


def union_geometries(geoms):
    """Łączy listę geometrii ArcPy w zrównoważonym drzewie binarnym O(N log N)."""
    items = [g for g in (geoms or []) if g is not None]
    if not items:
        return None
    while len(items) > 1:
        next_level = []
        for i in range(0, len(items), 2):
            if i + 1 < len(items):
                next_level.append(items[i].union(items[i + 1]))
            else:
                next_level.append(items[i])
        items = next_level
    return items[0]


def add_fields_bulk(fc_path, field_specs):
    """
    Dodaje pola zbiorczo przez arcpy.management.AddFields z awaryjnym fallbackiem
    do pojedynczych wywołań AddField. Każda pozycja: (nazwa, typ[, alias[, dlugosc]]).
    """
    if arcpy is None or not field_specs:
        return
    existing = set()
    try:
        existing = {f.name.upper() for f in arcpy.ListFields(fc_path)}
    except Exception:
        existing = set()

    bulk_desc = []
    norm_specs = []
    for spec in field_specs:
        f_name = spec[0]
        if f_name and str(f_name).upper() in existing:
            continue
        f_type = spec[1]
        f_alias = spec[2] if len(spec) > 2 and spec[2] is not None else f_name
        f_len = spec[3] if len(spec) > 3 else None
        norm_specs.append((f_name, f_type, f_alias, f_len))
        if f_len:
            bulk_desc.append([f_name, f_type, f_alias, f_len])
        else:
            bulk_desc.append([f_name, f_type, f_alias])

    if not norm_specs:
        return
    try:
        arcpy.management.AddFields(fc_path, bulk_desc)
    except Exception:
        for f_name, f_type, f_alias, f_len in norm_specs:
            kwargs = {"field_type": f_type}
            if f_alias:
                kwargs["field_alias"] = f_alias
            if f_len:
                kwargs["field_length"] = f_len
            arcpy.management.AddField(fc_path, f_name, **kwargs)


TERYT_DB = None
_TERYT_LOCK = threading.Lock()
_BDOT_LOCK = threading.Lock()


def get_base_dir():
    try:
        return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    except Exception:
        import inspect
        return os.path.dirname(os.path.dirname(os.path.abspath(inspect.getfile(inspect.currentframe()))))



def get_user_cache_dir():
    """Zwraca katalog bufora użytkownika (%LOCALAPPDATA%\\GUGiK_Toolbox) odporny na brak praw zapisu w katalogu wtyczki."""
    root = os.environ.get("LOCALAPPDATA") or tempfile.gettempdir()
    cache_dir = os.path.join(root, "GUGiK_Toolbox")
    try:
        os.makedirs(cache_dir, exist_ok=True)
    except OSError:
        pass
    return cache_dir


def _resolve_asset_path(filename):
    filename = os.path.basename(filename)
    for folder in (get_base_dir(), get_user_cache_dir()):
        cand = os.path.join(folder, filename)
        if os.path.exists(cand):
            return cand
    return None


def _is_main_thread():
    return threading.current_thread() is threading.main_thread()


def download_missing_asset(filename, timeout=5):
    """Pobiera brakujący plik słownika lub zasobu z oficjalnego repozytorium GitHub."""
    filename = os.path.basename(filename)
    existing = _resolve_asset_path(filename)
    if existing:
        return existing

    urls = [
        f"https://raw.githubusercontent.com/Zyr4f4/Pobierz-otwarte-dane/main/{filename}",
        f"https://raw.githubusercontent.com/Zyr4f4/Pobierz-otwarte-dane/master/{filename}",
    ]
    if arcpy is not None and _is_main_thread():
        try:
            arcpy.AddMessage(f"Brak pliku '{filename}'. Trwa automatyczne pobieranie z repozytorium GitHub...")
        except Exception:
            pass

    for url in urls:
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "ArcGISPro-GUGiKTools/1.1"})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                if resp.status == 200:
                    data = HttpClient._read_response_bounded(resp, max_bytes=32 * 1024 * 1024)
                    if data and len(data) > 50 and not data.strip().startswith(b"404"):
                        if filename.lower().endswith(".json"):
                            json.loads(data.decode("utf-8"))
                        saved_path = None
                        for dest_dir in (get_base_dir(), get_user_cache_dir()):
                            dest_path = os.path.join(dest_dir, filename)
                            tmp_path = dest_path + ".tmp"
                            try:
                                os.makedirs(dest_dir, exist_ok=True)
                                with open(tmp_path, "wb") as f_out:
                                    f_out.write(data)
                                os.replace(tmp_path, dest_path)
                                saved_path = dest_path
                                break
                            except OSError:
                                if os.path.exists(tmp_path):
                                    try:
                                        os.remove(tmp_path)
                                    except OSError:
                                        pass
                                continue
                        if saved_path:
                            if arcpy is not None and _is_main_thread():
                                try:
                                    arcpy.AddMessage(f"Pomyślnie pobrano plik '{filename}'.")
                                except Exception:
                                    pass
                            return saved_path
        except Exception:
            continue
    return None


def check_for_updates(messages=None):
    """Sprawdza w tle (z buforowaniem 24h w katalogu użytkownika), czy na GitHubie dostępna jest nowsza wersja przybornika."""
    cache_file = os.path.join(get_user_cache_dir(), ".version_cache.json")
    now_ts = time.time()

    if os.path.exists(cache_file):
        try:
            with open(cache_file, "r", encoding="utf-8") as f:
                c = json.load(f)
                last_check = c.get("last_check", 0)
                remote_ver = c.get("remote_version")
                ttl = 86400 if remote_ver else 3600
                if now_ts - last_check < ttl:
                    if remote_ver and _compare_versions(remote_ver, CURRENT_VERSION) > 0:
                        _notify_update(remote_ver, messages)
                    return
        except Exception:
            pass

    version_urls = [
        "https://raw.githubusercontent.com/Zyr4f4/Pobierz-otwarte-dane/main/version.json",
        "https://raw.githubusercontent.com/Zyr4f4/Pobierz-otwarte-dane/master/version.json",
    ]
    remote_ver = None
    for u in version_urls:
        try:
            req = urllib.request.Request(u, headers={"User-Agent": "ArcGISPro-GUGiKTools/1.1"})
            with urllib.request.urlopen(req, timeout=2) as resp:
                if resp.status == 200:
                    data = json.loads(resp.read().decode("utf-8"))
                    remote_ver = data.get("version")
                    if remote_ver:
                        break
        except Exception:
            continue

    try:
        with open(cache_file, "w", encoding="utf-8") as f:
            json.dump({"last_check": now_ts, "remote_version": remote_ver}, f)
    except Exception:
        pass

    if remote_ver and _compare_versions(remote_ver, CURRENT_VERSION) > 0:
        _notify_update(remote_ver, messages)


def _compare_versions(v1, v2):
    try:
        p1 = [int(x) for x in re.findall(r"\d+", str(v1))]
        p2 = [int(x) for x in re.findall(r"\d+", str(v2))]
        return (p1 > p2) - (p1 < p2)
    except Exception:
        return 0


def _notify_update(remote_ver, messages=None):
    msg = (
        f"[AKTUALIZACJA] Dostępna jest nowa wersja przybornika GUGiK: v{remote_ver} "
        f"(używasz: v{CURRENT_VERSION}).\nPobierz najnowszą wersję: {REPO_URL}"
    )
    if messages is not None:
        try:
            messages.addWarningMessage(msg)
            return
        except Exception:
            pass
    if arcpy is not None:
        try:
            arcpy.AddWarning(msg)
        except Exception:
            pass

def load_teryt_db():
    global TERYT_DB
    if TERYT_DB is None:
        with _TERYT_LOCK:
            if TERYT_DB is None:
                try:
                    db_path = _resolve_asset_path("slownik_teryt.json") or download_missing_asset("slownik_teryt.json")
                    if db_path and os.path.exists(db_path):
                        with open(db_path, 'r', encoding='utf-8') as f:
                            TERYT_DB = json.load(f)
                    else:
                        TERYT_DB = False
                except Exception:
                    TERYT_DB = False
    return TERYT_DB


BDOT_DB = None


def load_bdot_db():
    global BDOT_DB
    if BDOT_DB is None:
        with _BDOT_LOCK:
            if BDOT_DB is None:
                try:
                    db_path = _resolve_asset_path("slownik_bdot.json") or download_missing_asset("slownik_bdot.json")
                    if db_path and os.path.exists(db_path):
                        with open(db_path, 'r', encoding='utf-8') as f:
                            BDOT_DB = json.load(f)
                    else:
                        BDOT_DB = {}
                except Exception:
                    BDOT_DB = {}
    return BDOT_DB


class HttpClient:
    DEFAULT_TIMEOUT = 60
    MAX_RESPONSE_BYTES = 256 * 1024 * 1024
    ALLOW_INSECURE_SSL_FALLBACK = True
    DEFAULT_HEADERS = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36",
        "Accept-Encoding": "gzip",
    }
    _SSL_FALLBACK_HOSTS = set()
    _SSL_LOCK = threading.Lock()
    _CANCEL_EVENT = threading.Event()
    _WORKER_SCOPE_DEPTH = 0
    _SCOPE_LOCK = threading.Lock()
    _PENDING_WARNINGS = []
    _WARN_LOCK = threading.Lock()

    @classmethod
    def reset_cancel(cls):
        cls._CANCEL_EVENT.clear()

    @classmethod
    def request_cancel(cls):
        cls._CANCEL_EVENT.set()

    @classmethod
    def _emit_warning(cls, msg):
        if _is_main_thread() and arcpy is not None:
            try:
                arcpy.AddWarning(msg)
                return
            except Exception:
                pass
        with cls._WARN_LOCK:
            cls._PENDING_WARNINGS.append(msg)

    @classmethod
    def flush_warnings(cls, messages=None):
        if not _is_main_thread():
            return
        with cls._WARN_LOCK:
            if not cls._PENDING_WARNINGS:
                return
            pending = list(cls._PENDING_WARNINGS)
            cls._PENDING_WARNINGS.clear()
        for msg in pending:
            if messages is not None:
                try:
                    messages.addWarningMessage(msg)
                    continue
                except Exception:
                    pass
            if arcpy is not None:
                try:
                    arcpy.AddWarning(msg)
                except Exception:
                    pass

    @classmethod
    @contextlib.contextmanager
    def worker_scope(cls, messages=None):
        """Bezpieczny zakres wykonywania zapytań w puli wątków bez bezpośrednich wywołań ArcPy."""
        with cls._SCOPE_LOCK:
            if cls._WORKER_SCOPE_DEPTH == 0:
                cls._CANCEL_EVENT.clear()
            cls._WORKER_SCOPE_DEPTH += 1
        if cls.is_cancelled():
            cls._CANCEL_EVENT.set()
        try:
            yield cls._CANCEL_EVENT
        finally:
            with cls._SCOPE_LOCK:
                cls._WORKER_SCOPE_DEPTH = max(0, cls._WORKER_SCOPE_DEPTH - 1)
                if cls._WORKER_SCOPE_DEPTH == 0:
                    cls._CANCEL_EVENT.clear()
            cls.flush_warnings(messages)

    @classmethod
    def iter_completed_cancellable(cls, futures, poll_interval=0.5):
        """Iteruje po zakończonych Future na wątku głównym, sprawdzając anulowanie ArcPy."""
        pending = set(futures)
        while pending:
            if cls.is_cancelled():
                cls.request_cancel()
                raise ToolCancelled("Operacja anulowana przez użytkownika.")
            done, pending = concurrent.futures.wait(
                pending, timeout=poll_interval, return_when=concurrent.futures.FIRST_COMPLETED
            )
            for fut in done:
                yield fut

    @classmethod
    def is_cancelled(cls):
        if cls._CANCEL_EVENT.is_set():
            return True
        if _is_main_thread() and arcpy is not None:
            try:
                if bool(arcpy.env.isCancelled):
                    if cls._WORKER_SCOPE_DEPTH > 0:
                        cls._CANCEL_EVENT.set()
                    return True
            except Exception:
                pass
        return False

    @classmethod
    def _interruptible_sleep(cls, seconds):
        end = time.time() + max(0.0, seconds)
        while time.time() < end:
            if cls.is_cancelled():
                raise ToolCancelled("Operacja anulowana przez użytkownika.")
            time.sleep(min(0.5, end - time.time()))

    @staticmethod
    def _create_unverified_ssl_context():
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        return ctx

    @staticmethod
    def _is_ssl_verify_error(exc):
        if isinstance(exc, ssl.SSLCertVerificationError):
            return True
        reason = getattr(exc, "reason", None)
        if isinstance(reason, ssl.SSLCertVerificationError):
            return True
        if isinstance(reason, ssl.SSLError) and "CERTIFICATE_VERIFY_FAILED" in str(reason):
            return True
        return "CERTIFICATE_VERIFY_FAILED" in str(exc)

    @classmethod
    def _allow_insecure_ssl_fallback(cls):
        if not cls.ALLOW_INSECURE_SSL_FALLBACK:
            return False
        strict = str(os.environ.get("GUGIK_STRICT_SSL", "")).strip().lower()
        return strict not in ("1", "true", "yes", "on")

    @classmethod
    def _read_response_bounded(cls, resp, max_bytes=None):
        limit = cls.MAX_RESPONSE_BYTES if max_bytes is None else int(max_bytes)
        headers = getattr(resp, "headers", None)
        content_enc = (headers.get("Content-Encoding") or "") if hasattr(headers, "get") else ""
        is_gzip = "gzip" in str(content_enc).lower()
        decomp = zlib.decompressobj(16 + zlib.MAX_WBITS) if is_gzip else None

        chunks = []
        total = 0
        while True:
            if cls.is_cancelled():
                raise ToolCancelled("Operacja anulowana przez użytkownika.")
            chunk = resp.read(65536)
            if not chunk:
                break
            if decomp is not None:
                remaining = limit - total
                out = decomp.decompress(chunk, max_length=remaining + 1)
                total += len(out)
                if total > limit or decomp.unconsumed_tail:
                    raise ValueError(f"Odpowiedź HTTP przekracza limit rozmiaru ({limit} B).")
                if out:
                    chunks.append(out)
            else:
                total += len(chunk)
                if total > limit:
                    raise ValueError(f"Odpowiedź HTTP przekracza limit rozmiaru ({limit} B).")
                chunks.append(chunk)

        if decomp is not None:
            tail = decomp.flush()
            total += len(tail)
            if total > limit:
                raise ValueError(f"Odpowiedź HTTP przekracza limit rozmiaru ({limit} B).")
            if tail:
                chunks.append(tail)

        return b"".join(chunks)

    @classmethod
    def open_url_with_ssl(cls, req, timeout, host=None):
        """Otwiera żądanie HTTP/HTTPS ze spójną obsługą kontekstu SSL i opcjonalnym fallbackiem."""
        if host is None:
            host = (urllib.parse.urlparse(req.full_url).hostname or "").lower()
        else:
            host = str(host).lower()

        allow_fallback = cls._allow_insecure_ssl_fallback()
        with cls._SSL_LOCK:
            use_unverified = allow_fallback and (host in cls._SSL_FALLBACK_HOSTS)

        ctx = cls._create_unverified_ssl_context() if use_unverified else ssl.create_default_context()
        try:
            return urllib.request.urlopen(req, timeout=timeout, context=ctx)
        except urllib.error.HTTPError:
            raise
        except Exception as e:
            if allow_fallback and not use_unverified and cls._is_ssl_verify_error(e):
                with cls._SSL_LOCK:
                    already_warned = host in cls._SSL_FALLBACK_HOSTS
                    cls._SSL_FALLBACK_HOSTS.add(host)
                if not already_warned:
                    cls._emit_warning(
                        f"Uwaga: Błąd weryfikacji certyfikatu SSL dla hosta '{host}' – ponawiam połączenie bez weryfikacji certyfikatu."
                    )
                return urllib.request.urlopen(req, timeout=timeout, context=cls._create_unverified_ssl_context())
            raise

    @classmethod
    def fetch_bytes(cls, url, headers=None, timeout=None, retries=4, delay=3.0, data=None, max_bytes=None):
        parsed_url = urllib.parse.urlparse(str(url))
        if parsed_url.scheme.lower() not in ("http", "https"):
            raise ValueError(f"Niedozwolony schemat URL: {parsed_url.scheme}")
        req_headers = cls.DEFAULT_HEADERS.copy()
        if headers:
            req_headers.update(headers)
        to = timeout or cls.DEFAULT_TIMEOUT

        host = (parsed_url.hostname or "").lower()
        req = urllib.request.Request(url, data=data, headers=req_headers)
        last_exc = None
        # retries = liczba prób; wartość 0 lub mniejsza oznacza jedną próbę bez ponowień
        attempts = max(1, int(retries or 0))
        for attempt in range(1, attempts + 1):
            if cls.is_cancelled():
                raise ToolCancelled("Operacja anulowana przez użytkownika.")
            try:
                with cls.open_url_with_ssl(req, timeout=to, host=host) as resp:
                    return cls._read_response_bounded(resp, max_bytes=max_bytes)
            except urllib.error.HTTPError as e:
                last_exc = e
                if e.code in (400, 401, 403, 404, 410):
                    raise
                if attempt < attempts:
                    wait_s = delay * (2 ** (attempt - 1)) * random.uniform(0.8, 1.2)
                    retry_after = getattr(getattr(e, "headers", None), "get", lambda *_: None)("Retry-After")
                    if retry_after:
                        try:
                            wait_s = max(wait_s, min(float(retry_after), 60.0))
                        except (TypeError, ValueError):
                            pass
                    cls._interruptible_sleep(wait_s)
            except ToolCancelled:
                raise
            except Exception as e:
                last_exc = e
                if attempt < attempts:
                    wait_s = delay * (2 ** (attempt - 1)) * random.uniform(0.8, 1.2)
                    retry_after = getattr(getattr(last_exc, "headers", None), "get", lambda *_: None)("Retry-After")
                    if retry_after:
                        try:
                            wait_s = max(wait_s, min(float(retry_after), 60.0))
                        except (TypeError, ValueError):
                            pass
                    cls._interruptible_sleep(wait_s)
        raise last_exc

    @classmethod
    def fetch_text(cls, url, headers=None, timeout=None, retries=4, delay=3.0, encoding='utf-8'):
        data = cls.fetch_bytes(url, headers=headers, timeout=timeout, retries=retries, delay=delay)
        return data.decode(encoding, errors='ignore').strip()

    @classmethod
    def download_stream(cls, url, out_path, **kwargs):
        """Metoda zgodności wstecznej - deleguje do FileDownloader."""
        downloader = FileDownloader()
        if kwargs.get("timeout"):
            downloader.TIMEOUT_S = kwargs["timeout"]
        return downloader.download(
            url,
            os.path.dirname(out_path) or ".",
            target_filename=os.path.basename(out_path),
            overwrite=True,
            check_type=kwargs.get("check_type"),
        )


class FileDownloader:
    """Odporny downloader plików z GUGiK (pauzy, backoff, wznawianie Range, walidacja, rozpakowywanie)."""

    USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) ArcGISPro-GUGiK-Downloader"
    TIMEOUT_S = 120
    MAX_RETRIES = 4
    BACKOFF_BASE_S = 4.0
    BACKOFF_MAX_S = 90.0
    RETRY_AFTER_MAX_S = 120.0
    CHUNK = 256 * 1024
    PROGRESS_INTERVAL_S = 5.0
    MAX_EXTRACT_BYTES = 15 * 1024 ** 3

    def __init__(self, pause_between=0.8, cooldown_fail=15.0, max_consecutive_fails=3):
        self.pause_between = pause_between
        self.cooldown_fail = cooldown_fail
        self.max_consecutive_fails = max_consecutive_fails
        self.reset_stats()

    def reset_stats(self):
        self.stat_files = 0
        self.stat_bytes = 0
        self.stat_seconds = 0.0
        self.stat_skipped = 0
        self.stat_skipped_bytes = 0

    @staticmethod
    def is_cancelled():
        return HttpClient.is_cancelled()

    def interruptible_sleep(self, seconds):
        end = time.time() + max(0.0, seconds)
        while time.time() < end:
            if self.is_cancelled():
                return
            time.sleep(min(0.5, end - time.time()))

    @staticmethod
    def fmt_size(n):
        n = float(n)
        if n >= 1024 ** 3: return f"{n / (1024 ** 3):.2f} GB"
        if n >= 1024 ** 2: return f"{n / (1024 ** 2):.1f} MB"
        if n >= 1024: return f"{n / 1024:.0f} KB"
        return f"{int(n)} B"

    def _backoff(self, attempt, retry_after=None):
        wait = min(self.BACKOFF_MAX_S, self.BACKOFF_BASE_S * (2 ** (attempt - 1))) * random.uniform(0.75, 1.25)
        if retry_after:
            wait = max(wait, min(float(retry_after), self.RETRY_AFTER_MAX_S))
        return wait

    @staticmethod
    def _parse_retry_after(value):
        try:
            return float(value) if value is not None and str(value).strip().isdigit() else None
        except Exception:
            return None

    def _fetch_once(self, url, part_path, label=""):
        parsed_url = urllib.parse.urlparse(str(url))
        if parsed_url.scheme.lower() not in ("http", "https"):
            raise DownloadError(f"Niedozwolony schemat URL: {parsed_url.scheme}")
        resume_from = os.path.getsize(part_path) if os.path.exists(part_path) else 0
        headers = {
            "User-Agent": self.USER_AGENT,
            "Accept": "*/*",
            "Accept-Encoding": "identity",
        }
        if resume_from:
            headers["Range"] = f"bytes={resume_from}-"

        req = urllib.request.Request(url, headers=headers)
        try:
            resp = HttpClient.open_url_with_ssl(req, timeout=self.TIMEOUT_S, host=parsed_url.hostname)
        except urllib.error.HTTPError as e:
            if e.code == 416 and resume_from:
                try:
                    os.remove(part_path)
                except OSError:
                    pass
                raise DownloadError("Nie można wznowić pobierania, ponawiam od zera.")
            raise

        with resp:
            status = getattr(resp, "status", None) or resp.getcode()
            length = resp.headers.get("Content-Length")
            length = int(length) if length and str(length).isdigit() else None

            ctype = (resp.headers.get("Content-Type") or "").lower()
            if "text/html" in ctype:
                if os.path.exists(part_path):
                    try:
                        os.remove(part_path)
                    except OSError:
                        pass
                raise DownloadError("Serwer zwrócił stronę HTML zamiast pliku.")

            if resume_from and status == 206:
                mode = "ab"
                expected = (resume_from + length) if length is not None else None
            else:
                mode = "wb"
                expected = length

            done = resume_from if mode == "ab" else 0
            if arcpy:
                info = f"  Rozmiar pliku: {self.fmt_size(expected)}" if expected else "  Rozmiar pliku: nieznany"
                if done and expected:
                    info += f" (wznowienie od {self.fmt_size(done)})"
                arcpy.AddMessage(info)

            session = 0
            t0 = time.time()
            last_label = t0
            last_log = t0
            with open(part_path, mode) as f:
                while True:
                    chunk = resp.read(self.CHUNK)
                    if not chunk:
                        break
                    f.write(chunk)
                    done += len(chunk)
                    session += len(chunk)
                    now = time.time()
                    if now - last_label >= 1.0:
                        last_label = now
                        if self.is_cancelled():
                            raise ToolCancelled("Przerwano przez użytkownika.")
                        speed = session / max(now - t0, 1e-6)
                        txt = (
                            f"{label}: {self.fmt_size(done)} / {self.fmt_size(expected)} ({done * 100.0 / expected:.0f}%), {self.fmt_size(speed)}/s"
                            if expected else f"{label}: {self.fmt_size(done)}, {self.fmt_size(speed)}/s")
                        if arcpy:
                            try:
                                arcpy.SetProgressorLabel(txt)
                            except Exception:
                                pass
                        if now - last_log >= self.PROGRESS_INTERVAL_S:
                            last_log = now
                            if arcpy:
                                arcpy.AddMessage("  " + txt)

        size = os.path.getsize(part_path)
        if expected is not None and size != expected:
            if size > expected:
                try:
                    os.remove(part_path)
                except OSError:
                    pass
            raise DownloadError(f"Niepełny plik: {size} z {expected} B")

    def _http_download(self, url, dest_path, label=""):
        part = dest_path + ".part"
        last_err = None
        for attempt in range(1, self.MAX_RETRIES + 1):
            if self.is_cancelled():
                raise ToolCancelled("Przerwano przez użytkownika.")
            retry_after = None
            try:
                self._fetch_once(url, part, label)
                os.replace(part, dest_path)
                return
            except urllib.error.HTTPError as e:
                last_err = f"HTTP {e.code}"
                if e.code in (400, 404, 410):
                    raise DownloadError(f"HTTP {e.code} - plik niedostępny pod tym adresem")
                retry_after = self._parse_retry_after(e.headers.get("Retry-After") if e.headers else None)
            except (OSError, http.client.HTTPException, DownloadError) as e:
                last_err = str(e) or e.__class__.__name__

            if attempt < self.MAX_RETRIES:
                wait = self._backoff(attempt, retry_after)
                if arcpy:
                    arcpy.AddMessage(
                        f"  próba {attempt}/{self.MAX_RETRIES} nieudana ({last_err}); ponowię za {wait:.0f} s")
                self.interruptible_sleep(wait)

        raise DownloadError(f"{last_err} (po {self.MAX_RETRIES} próbach)")

    def looks_valid(self, path, check_type=None):
        """Weryfikacja integralności pliku."""
        try:
            if os.path.getsize(path) == 0:
                return False
            if zipfile.is_zipfile(path):
                return True
            with open(path, "rb") as fh:
                head = fh.read(512)
        except OSError:
            return False

        low = path.lower()
        if check_type in ("gml_or_zip", "gml", "xml") or low.endswith((".gml", ".xml")):
            stripped = head
            for bom in (b"\xef\xbb\xbf", b"\xff\xfe", b"\xfe\xff"):
                if stripped.startswith(bom):
                    stripped = stripped[len(bom):]
                    break
            if b"\x00" in stripped[:64]:
                stripped = stripped.replace(b"\x00", b"")
            clean = stripped.lstrip(b" \t\r\n").lower()
            if not clean.startswith(b"<"):
                return False
            if clean.startswith((b"<!doctype html", b"<html", b"<head", b"<body")):
                return False
            return True

        if head.lstrip()[:1] == b"<":
            return False

        if check_type == "zip" or low.endswith(".zip"):
            return False

        if check_type == "pdf" or low.endswith(".pdf"):
            return head[:5] == b"%PDF-"

        if low.endswith((".las", ".laz")):
            return head[:4] == b"LASF"

        if low.endswith((".tif", ".tiff")):
            return head[:4] in (b"II*\x00", b"MM\x00*", b"II+\x00", b"MM\x00+")

        if low.endswith(".jp2"):
            return head[:12] == b"\x00\x00\x00\x0cjP  \r\n\x87\n" or head[:4] == b"\xff\x4f\xff\x51"

        if low.endswith(".asc"):
            clean_head = head.lstrip(b"\xef\xbb\xbf \t\r\n").lower()
            return clean_head.startswith((b"ncols", b"nrows", b"xllcorner", b"xllcenter", b"cellsize", b"nodata_value")) or (len(clean_head) > 0 and clean_head[:1] not in (b"<", b"\x00"))

        if low.endswith((".xyz", ".ecw", ".img")):
            return True

        if check_type == "lidar":
            return head[:4] == b"LASF"

        if check_type == "raster":
            if head[:4] in (b"II*\x00", b"MM\x00*", b"II+\x00", b"MM\x00+"):
                return True
            if head[:12] == b"\x00\x00\x00\x0cjP  \r\n\x87\n" or head[:4] == b"\xff\x4f\xff\x51":
                return True
            clean_head = head.lstrip(b"\xef\xbb\xbf \t\r\n").lower()
            if clean_head.startswith((b"ncols", b"nrows", b"xllcorner", b"xllcenter", b"cellsize")):
                return True
            return False

        return True

    @staticmethod
    def _sanitize_filename(name, fallback_seed=""):
        raw = os.path.basename(str(name or "").replace("\\", "/"))
        clean = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "_", raw).strip(". ")
        if not clean or clean in (".", ".."):
            clean = "plik_" + hashlib.md5(str(fallback_seed).encode("utf-8")).hexdigest()[:8]
        return clean

    def download(self, url, out_folder, prefix="", target_filename=None, overwrite=False, check_type=None):
        out_folder_abs = os.path.abspath(out_folder)
        os.makedirs(out_folder_abs, exist_ok=True)
        safe_prefix = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "_", str(prefix or "").strip()).strip(". ")
        if safe_prefix in (".", ".."):
            safe_prefix = ""

        if target_filename:
            base_name = self._sanitize_filename(target_filename, fallback_seed=url)
        else:
            parsed_name = os.path.basename(urllib.parse.urlparse(url).path)
            base_name = self._sanitize_filename(parsed_name, fallback_seed=url)

        fname = f"{safe_prefix}_{base_name}" if safe_prefix else base_name
        out_path = os.path.abspath(os.path.join(out_folder_abs, fname))
        if not self._is_inside(out_folder_abs, out_path) or os.path.normcase(out_path) == os.path.normcase(out_folder_abs):
            raise DownloadError(f"Niedozwolona ścieżka pliku docelowego: {fname}")
        part_path = out_path + ".part"

        if overwrite and os.path.exists(part_path):
            try:
                os.remove(part_path)
            except OSError:
                pass

        if os.path.exists(out_path) and not overwrite and not self.looks_valid(out_path, check_type):
            if arcpy:
                arcpy.AddWarning(f"  Istniejący plik {fname} jest uszkodzony - pobieram ponownie.")
            try:
                os.remove(out_path)
            except OSError:
                pass

        if overwrite or not os.path.exists(out_path):
            if arcpy:
                arcpy.AddMessage(f"  Rozpoczynanie pobierania: {fname}...")
            t_start = time.time()
            self._http_download(url, out_path, fname)
            if not self.looks_valid(out_path, check_type):
                if os.path.exists(out_path):
                    try:
                        os.remove(out_path)
                    except OSError:
                        pass
                raise DownloadError("Pobrany plik jest uszkodzony lub serwer zwrócił stronę błędu.")

            size = os.path.getsize(out_path)
            elapsed = time.time() - t_start
            self.stat_files += 1
            self.stat_bytes += size
            self.stat_seconds += elapsed
            speed = size / elapsed if elapsed > 0 else 0
            if arcpy:
                arcpy.AddMessage(
                    f"  Pobrano: {fname} ({self.fmt_size(size)} w {elapsed:.1f} s, {self.fmt_size(speed)}/s)")
        else:
            size = os.path.getsize(out_path)
            self.stat_skipped += 1
            self.stat_skipped_bytes += size
            if arcpy:
                arcpy.AddMessage(f"  Pominięto pobieranie (plik już istnieje): {fname} ({self.fmt_size(size)})")

        return out_path

    @staticmethod
    def _is_inside(folder_abs, path_abs):
        try:
            common = os.path.commonpath([folder_abs, path_abs])
        except ValueError:
            return False
        return os.path.normcase(common) == os.path.normcase(folder_abs)

    def extract_files(self, archive_path, out_folder, prefix="", target_exts=(), aux_exts=(), overwrite=False, remove_archive=False):
        """Strumieniowe rozpakowywanie z archiwum ZIP lub zwrócenie pliku, jeśli już jest docelowy."""
        out_folder_abs = os.path.abspath(out_folder)
        os.makedirs(out_folder_abs, exist_ok=True)

        if zipfile.is_zipfile(archive_path):
            extracted = []
            with zipfile.ZipFile(archive_path) as z:
                names = [n for n in z.namelist() if not n.endswith("/")]
                targets = [n for n in names if n.lower().endswith(target_exts)]
                if not targets:
                    raise DownloadError(f"W archiwum brak plików o rozszerzeniach {target_exts}.")

                def _extract_one(name):
                    base = os.path.basename(name)
                    if not base:
                        return None
                    out_name = f"{prefix}_{base}" if prefix else base
                    target_path = os.path.abspath(os.path.join(out_folder, out_name))
                    if not self._is_inside(out_folder_abs, target_path):
                        return None
                    if overwrite or not os.path.exists(target_path):
                        tmp = target_path + ".part"
                        with z.open(name) as src, open(tmp, "wb") as dst:
                            shutil.copyfileobj(src, dst, 1024 * 1024)
                        os.replace(tmp, target_path)
                    return target_path

                for name in targets:
                    p = _extract_one(name)
                    if p:
                        extracted.append(p)

                for name in names:
                    if name.lower().endswith(aux_exts) and name not in targets:
                        _extract_one(name)

            if not extracted:
                raise DownloadError("Po rozpakowaniu archiwum nie uzyskano żadnego pliku.")
            if remove_archive and all(os.path.exists(p) for p in extracted):
                try:
                    os.remove(archive_path)
                except OSError:
                    pass
            return extracted

        if archive_path.lower().endswith(target_exts):
            return [archive_path]

        raise DownloadError(f"Nieznany format pliku: {os.path.basename(archive_path)}")

    def safe_extract_all(self, archive_path, out_folder, max_total_bytes=None):
        """Bezpieczne, strumieniowe rozpakowanie archiwum ZIP (ochrona przed Zip Slip, symlinkami i Zip Bomb)."""
        out_folder_abs = os.path.abspath(out_folder)
        os.makedirs(out_folder_abs, exist_ok=True)
        limit = self.MAX_EXTRACT_BYTES if max_total_bytes is None else int(max_total_bytes)

        with zipfile.ZipFile(archive_path, "r") as z:
            declared_total = 0
            members_targets = []
            for member in z.infolist():
                mode = (member.external_attr >> 16) & 0o170000
                if mode == 0o120000:
                    raise DownloadError(f"Niedozwolony symlink w archiwum ZIP: {member.filename}")
                target_path = os.path.abspath(os.path.join(out_folder_abs, member.filename))
                if not self._is_inside(out_folder_abs, target_path):
                    raise DownloadError(f"Niedozwolona ścieżka w archiwum ZIP: {member.filename}")
                declared_total += max(0, int(getattr(member, "file_size", 0) or 0))
                if declared_total > limit:
                    raise DownloadError("Archiwum ZIP przekracza dopuszczalny rozmiar po rozpakowaniu.")
                members_targets.append((member, target_path))

            written_total = 0
            for member, target_path in members_targets:
                if self.is_cancelled():
                    raise ToolCancelled("Operacja anulowana przez użytkownika.")
                if member.is_dir() or member.filename.endswith(("/", "\\")):
                    os.makedirs(target_path, exist_ok=True)
                    continue
                parent = os.path.dirname(target_path)
                if parent:
                    os.makedirs(parent, exist_ok=True)
                tmp_path = target_path + ".part"
                try:
                    with z.open(member, "r") as src, open(tmp_path, "wb") as dst:
                        while True:
                            if self.is_cancelled():
                                raise ToolCancelled("Operacja anulowana przez użytkownika.")
                            chunk = src.read(self.CHUNK)
                            if not chunk:
                                break
                            written_total += len(chunk)
                            if written_total > limit:
                                raise DownloadError("Archiwum ZIP przekracza dopuszczalny rozmiar po rozpakowaniu.")
                            dst.write(chunk)
                    os.replace(tmp_path, target_path)
                except Exception:
                    if os.path.exists(tmp_path):
                        try:
                            os.remove(tmp_path)
                        except OSError:
                            pass
                    raise


def extract_date(attrs):
    """
    Ekstrakcja pełnej daty aktualności danych (YYYY-MM-DD) lub roku z atrybutów WFS.
    """
    if not attrs or not isinstance(attrs, dict):
        return ""
    for k in ('akt_data', 'aktualnosc', 'data_aktualnosci', 'data_zdjecia', 'data_nalotu', 'data'):
        val = attrs.get(k)
        if val:
            m = re.search(r'\d{4}-\d{2}-\d{2}', str(val))
            if m:
                return m.group(0)
            return str(val).strip()
    for k, v in attrs.items():
        if ('akt' in k and 'data' in k) or 'aktual' in k:
            m = re.search(r'\d{4}-\d{2}-\d{2}', str(v))
            if m:
                return m.group(0)
            if v and str(v).strip():
                return str(v).strip()
    for k in ('akt_rok', 'rok', 'rok_nalotu', 'rok_zdjecia', 'rok_skorowidza', 'rok_wydania'):
        val = attrs.get(k)
        if val:
            m = re.search(r'(19|20)\d{2}', str(val))
            if m:
                return m.group(0)
    return ""


def save_metadata_csv(csv_path, all_metadata):
    """
    Zapisuje metadane pobierania do pliku CSV z czystym i logicznym układem kolumn,
    eliminując powielone kolumny (akt_data vs aktualnosc, rok_skorowidza vs akt_rok,
    rastry vs lokalna_sciezka) oraz szum wewnętrznych tagów geometrii GML.
    """
    if not all_metadata:
        return

    # Normalizacja pól w rekordach
    for md in all_metadata:
        # 1. Rok - ujednolicenie w akt_rok
        if not md.get('akt_rok'):
            md['akt_rok'] = md.get('rok') or md.get('rok_skorowidza') or ""
        # 2. Data wykonania zdjęcia / aktualność - ujednolicenie w aktualnosc
        if not md.get('aktualnosc'):
            md['aktualnosc'] = md.get('akt_data') or md.get('data_aktualnosci') or md.get('akt_rok') or ""
        # 3. Data przekazania do zasobu PZGiK
        if not md.get('dt_pzgik') and md.get('timeposition'):
            md['dt_pzgik'] = md.get('timeposition')
        # 4. Ścieżka docelowa - jeśli rozpakowano z archiwum, wskaż rozpakowane pliki
        if md.get('rastry') and (not md.get('lokalna_sciezka') or md.get('lokalna_sciezka', '').lower().endswith('.zip')):
            md['lokalna_sciezka'] = md['rastry']
        elif md.get('pliki_las') and (not md.get('lokalna_sciezka') or md.get('lokalna_sciezka', '').lower().endswith('.zip')):
            md['lokalna_sciezka'] = md['pliki_las']

    # Klucze wykluczane z pliku CSV (powielone lub techniczne znaczniki GML)
    ignore_keys = {
        'msgeometry', 'poslist', 'envelope', 'boundedby', 'exterior',
        'linearring', 'polygon', 'lowercorner', 'uppercorner', 'timeposition',
        'akt_data', 'rok_skorowidza', 'rastry', 'pliki_las'
    }

    # Priorytetowy, czytelny układ kolumn
    # Obie kluczowe daty (wykonania zdjęcia i przekazania do zasobu) zaraz po godle!
    priority_order = [
        'godlo', 'aktualnosc', 'dt_pzgik', 'akt_rok',
        'piksel', 'kolor', 'format', 'asortyment', 'char_przestrz',
        'uklad_xy', 'uklad_h', 'blad_sr_wys', 'blad_sr_syt',
        'nr_zglosz', 'zrodlo_danych', 'modul_archiwizacji', 'czy_ark_wypelniony',
        'wlk_pliku_mb', 'status', 'lokalna_sciezka', 'rozmiar_bajty',
        'url_do_pobrania', 'blad'
    ]

    all_keys = set(k for md in all_metadata for k in md.keys()) - ignore_keys
    all_keys = {k for k in all_keys if not k.startswith("skorowidz")}

    ordered_fields = [k for k in priority_order if k in all_keys]
    remaining_fields = sorted(all_keys - set(ordered_fields))
    fieldnames = ordered_fields + remaining_fields

    with open(csv_path, 'w', newline='', encoding='utf-8-sig') as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames, delimiter=';', extrasaction='ignore')
        writer.writeheader()
        writer.writerows(all_metadata)


class WFSClient:
    def __init__(self, http_client=HttpClient):
        self.http = http_client

    def get_all_typenames(self, base_url):
        url = f"{base_url}?SERVICE=WFS&REQUEST=GetCapabilities&VERSION=2.0.0"
        xml_text = self.http.fetch_text(url)

        names = sorted(set(re.findall(
            r"<(?:\w+:)?Name>([^<]*Skorowidz[^<]*)</(?:\w+:)?Name>",
            xml_text, re.IGNORECASE
        )))
        if not names:
            raise RuntimeError("Nie znaleziono żadnej warstwy skorowidza w GetCapabilities.")

        def year_of(name):
            years = re.findall(r"(?:19|20)\d{2}", name)
            return int(years[-1]) if years else None

        dated = [(year_of(n), n) for n in names]
        dated.sort(key=lambda t: (t[0] is None, -(t[0] or 0)))
        return dated

    def get_features(self, base_url, typename, bbox_2180, page_size=500, max_pages=100):
        xmin, ymin, xmax, ymax = bbox_2180
        bbox_param = f"{ymin},{xmin},{ymax},{xmax},urn:ogc:def:crs:EPSG::2180"
        base_params = (
            f"{base_url}?SERVICE=WFS&REQUEST=GetFeature&VERSION=2.0.0"
            f"&TYPENAMES={urllib.parse.quote(typename)}"
            f"&SRSNAME=urn:ogc:def:crs:EPSG::2180&BBOX={bbox_param}"
        )

        results = []
        start_index = 0
        last_first_sig = None

        for _page in range(max_pages):
            if self.http.is_cancelled():
                raise ToolCancelled("Operacja anulowana przez użytkownika.")

            url = f"{base_params}&COUNT={int(page_size)}&STARTINDEX={int(start_index)}"
            data = self.http.fetch_bytes(url)
            root = ET.fromstring(data)

            root_tag = root.tag.split("}")[-1]
            if root_tag in ("ExceptionReport", "ServiceExceptionReport"):
                msg = " ".join(t.strip() for t in root.itertext() if t.strip())
                raise RuntimeError(f"Błąd usługi WFS ({typename}): {msg[:300]}")

            matched_total = None
            raw_matched = root.attrib.get("numberMatched")
            if raw_matched and str(raw_matched).isdigit():
                matched_total = int(raw_matched)

            feature_elems = []
            for el in root.iter():
                local = el.tag.split("}")[-1]
                if local in ("member", "featureMember"):
                    feature_elems.extend(list(el))

            batch_count = len(feature_elems)
            if batch_count == 0:
                break

            first_el = feature_elems[0]
            first_sig = (
                first_el.attrib.get("{http://www.opengis.net/gml/3.2}id")
                or first_el.attrib.get("id")
                or "".join(first_el.itertext())[:120]
            )
            if start_index > 0 and first_sig and first_sig == last_first_sig:
                break
            last_first_sig = first_sig

            geom_containers = {
                "msgeometry", "geometry", "geometria", "polygon", "multipolygon",
                "multisurface", "surface", "polygonpatch", "exterior", "interior",
                "outerboundaryis", "innerboundaryis", "linearring", "envelope",
                "boundedby", "point", "linestring", "multilinestring", "multicurve", "curve",
            }
            for feat in feature_elems:
                attrs = {}
                for child in feat.iter():
                    if child is feat or list(child):
                        continue
                    local = child.tag.split("}")[-1].lower()
                    if local in geom_containers:
                        continue
                    text = (child.text or "").strip()
                    if text:
                        attrs[local] = text
                for prop in feat:
                    prop_tag = prop.tag.split("}")[-1].lower()
                    if prop_tag in geom_containers:
                        continue
                    prop_text = "".join(prop.itertext()).strip()
                    if prop_text:
                        attrs[prop_tag] = prop_text
                if attrs:
                    akt = extract_date(attrs)
                    if akt:
                        attrs['aktualnosc'] = akt
                    results.append(attrs)

            start_index += batch_count
            from src.core.wfs import should_stop_wfs_pagination
            if should_stop_wfs_pagination(root, batch_count, start_index, page_size):
                break

        return results