"""Port en Python de cómo la app Android (ServerAutoImporter + LocalCoverResolver + HomeViewModel)
interpreta una ruta SMB: grupo (JSON), título de la card, portada y skip.

Tiene que quedar igual a la lógica Kotlin (MediaNameParser.kt / ServerAutoImporter.kt). Si se toca
una, se toca la otra.
"""
import json
import re
import unicodedata

VIDEO_EXT = {"mp4", "mkv", "avi", "webm", "mov", "flv", "mpg", "mpeg", "m4v", "ts", "3gp", "wmv"}
R2_BASE = "r2:"  # el bucket viejo ya no se usa: la url solo es informativa
NOT_FOUND = "no_encontrada/cover.jpg"

# Límites de "palabra" donde el guion bajo SÍ separa (\b de regex trata "_" como letra).
B = r"(?<![^\W_])"
E = r"(?![^\W_])"
I = re.IGNORECASE

RE_SEASON = [
    re.compile(r"temporada\s*(\d{1,2})", I),
    re.compile(B + r"temp\s*(\d{1,2})" + E, I),
    re.compile(B + r"season\s*(\d{1,2})" + E, I),
    re.compile(B + r"[st]\s*(\d{1,2})" + E, I),
]
RE_SE = [
    re.compile(B + r"[st](\d{1,2})[\s._\-]*e(\d{1,3})" + E, I),      # S01E01  S01_E12  T1_E1  s01 e1
    re.compile(B + r"[st](\d{1,2})\s*x\s*(\d{1,3})" + E, I),         # S1 x01
    re.compile(B + r"(\d{1,2})\s*x\s*(\d{1,3})" + E, I),             # 1x01  01x01
]
RE_EP_WORDS = re.compile(B + r"(?:episodio|episode|cap[ií]tulo|cap|ep|e|c)[\s._\-]*0*(\d{1,4})" + E, I)
RE_EP_TAIL = re.compile(r"[_\-\s.]0*(\d{1,4})\s*$")
RE_SAGA_PART = re.compile(r".*\b(\d{1,2}|i{1,6}|iv|v|vi)\b.*", I)
RE_MOVIE_KEY = [re.compile(r"\[(\d{1,3})]"), re.compile(r"^(\d{1,3})\D"), re.compile(r"\b(?:part|parte)\s*(\d{1,3})\b", I)]


def pad2(n):
    return str(n).zfill(2)


def normalize_name(s):
    return re.sub(r"\s+", " ", s.strip().replace("_", " ")).lower()


def split_parts(path):
    return [p for p in path.replace("\\", "/").strip("/").split("/") if p.strip()]


def file_base(path):
    name = path.rsplit("/", 1)[-1]
    return name.rsplit(".", 1)[0] if "." in name else name


def season_from_folder(name):
    n = re.sub(r"[_.]", " ", name.lower()).strip()
    for r in RE_SEASON:
        m = r.search(n)
        if m:
            return int(m.group(1))
    return int(n) if re.fullmatch(r"\d{1,2}", n) else None


def se_from_file(path):
    name = file_base(path)
    for r in RE_SE:
        m = r.search(name)
        if m:
            return int(m.group(1)), int(m.group(2))
    return None


def _ep(raw):
    """Número de episodio; un número de 4 cifras con forma de año (1900-2099) no es episodio."""
    n = int(raw)
    return None if len(raw.lstrip("0")) == 4 and 1900 <= n <= 2099 else n


def ep_only_from_file(path):
    name = file_base(path)
    ms = list(RE_EP_WORDS.finditer(name))
    if ms:
        return _ep(ms[-1].group(1))
    m = RE_EP_TAIL.search(name)
    if m:
        return _ep(m.group(1))
    if re.fullmatch(r"\d{1,4}", name.strip()):
        return _ep(name.strip())
    return None


def ep_for_sort(path):
    se = se_from_file(path)
    return se[1] if se else ep_only_from_file(path)


def detect_series_structure(parts, path):
    """(nombre de serie, temporada) si la ruta tiene forma de episodio; None si es película/saga."""
    if len(parts) >= 2:
        s = season_from_folder(parts[-2])
        if s is not None:
            return (parts[-3] if len(parts) >= 3 else None), s
    se = se_from_file(path)
    if se:
        return (parts[-2] if len(parts) >= 2 else None), se[0]
    return None


def build_query(path):
    parts = split_parts(path)
    if not parts:
        return ""
    file_no_ext = file_base(path)
    se = se_from_file(path)
    ep = ep_only_from_file(path)
    # Serie/Temporada X/archivo -> "serie s01e05"
    if len(parts) >= 3:
        season = season_from_folder(parts[-2])
        ep_num = first(se[1] if se else None, ep)
        if season is not None and ep_num is not None:
            return f"{normalize_name(parts[-3])} s{pad2(season)}e{pad2(ep_num)}"
    # 4x06, S01E01
    if se:
        name = parts[-3] if len(parts) >= 3 else parts[-2] if len(parts) >= 2 else re.sub(r"\d+.*", "", file_no_ext).strip()
        return f"{normalize_name(name)} {se[0]}x{pad2(se[1])}"
    # Episodios continuos en carpeta profunda: /Serie/Arco/012.mkv -> "serie_12"
    if len(parts) >= 3 and ep is not None and len(parts[-3]) > 1:
        return f"{normalize_name(parts[-3]).replace(' ', '_')}_{ep}"
    return normalize_name(file_no_ext)


class Resolver:
    def __init__(self, index, series_map):
        self.alias = {}
        for it in index["items"]:
            for a in (it.get("aliases") or []) + [it["id"]]:
                n = self.norm(a)
                if n:
                    self.alias[n] = it
        self.series_map = series_map

    @staticmethod
    def norm(q):
        if not q:
            return ""
        # Sin tildes ni diéresis: "Rápido" == "rapido", "Araña" == "arana"
        q = "".join(c for c in unicodedata.normalize("NFD", q) if unicodedata.category(c) != "Mn")
        q = re.sub(r"\s+", "_", q.strip().lower())
        q = re.sub(r"-+", "_", q)
        return re.sub(r"__+", "_", q)

    def resolve(self, query):
        q = self.norm(re.sub(r"\.(mkv|mp4|avi|mov|wmv|webm)$", "", query, flags=I))
        item, matched, cur = None, "", q
        while cur:
            if cur in self.alias:
                item, matched = self.alias[cur], cur
                break
            cur = cur[:-1]
        if item is None:
            return {"type": None, "url": f"{R2_BASE}/{NOT_FOUND}", "alias": None}
        typ = "series" if item.get("type") == "series" else "movie"
        season, episode = 1, 1
        if typ == "series":
            m = re.search(r"(?:^|_)(s|t)(\d{1,2})(?:_?e)(\d{1,3})(?:_|$)", q, I) or None
            m2 = re.search(r"(?:^|_)(\d{1,2})x(\d{1,3})(?:_|$)", q, I)
            if m:
                season, episode = int(m.group(2)), int(m.group(3))
            elif m2:
                season, episode = int(m2.group(1)), int(m2.group(2))
            else:
                rest = q[len(matched):] if q.startswith(matched) else q
                rest = rest.lstrip("_")
                g = None
                if re.fullmatch(r"\d{1,4}", rest):
                    g = int(rest)
                else:
                    mm = re.fullmatch(r"ep_?(\d{1,4})", rest, I)
                    if mm:
                        g = int(mm.group(1))
                if g is not None:
                    rem = g
                    for i, c in enumerate(item.get("seasonEpisodeCounts") or []):
                        if rem <= c:
                            season, episode = i + 1, rem
                            break
                        rem -= c
        if typ == "series":
            skip = ((item.get("episodeSkips") or {}).get(str(season)) or {}).get(str(episode)) or item.get("episodeSkipDefault") or 0
            if self.series_map.get(item["dir"]):
                url = f"series/{item['dir']}/cover.jpg"
            else:
                url = f"series/{item['dir']}/s{pad2(season)}/cover.jpg"
        else:
            skip = item.get("skipSeconds") or 0
            url = f"peliculas/{item['dir']}/{item.get('coverFile') or 'cover.jpg'}"
        return {"type": typ, "id": item["id"], "dir": item["dir"], "alias": matched,
                "season": season if typ == "series" else None,
                "episode": episode if typ == "series" else None,
                "skip": skip, "url": f"{R2_BASE}/{url}" + (f"?v={item['coverVersion']}" if (item.get("coverVersion") or 0) > 0 else ""),
                "path": url}


def first(*vals):
    for v in vals:
        if v is not None:
            return v
    return None


def pretty_folder(name):
    return re.sub(r"\s+", " ", (name or "").replace("_", " ").replace(".", " ")).strip()


def display_title(path, cover, is_series, folder_series):
    """Título de la card. Películas: nombre de la película. Episodios: 'T01 Cap 05 - Serie'."""
    if not is_series:
        return cover.get("id") or pretty_folder(file_base(path))
    name = cover.get("id") or pretty_folder(folder_series) or pretty_folder(file_base(path))
    parts = split_parts(path)
    se = se_from_file(path)
    season = first(se[0] if se else None, season_from_folder(parts[-2]) if len(parts) >= 2 else None, cover.get("season"))
    ep = first(se[1] if se else None, ep_only_from_file(path), cover.get("episode"))
    cap = f"Cap {pad2(ep)}" if ep is not None and ep >= 0 else None
    temp = f"T{pad2(season)}" if season and season > 0 else None
    if temp and cap:
        return f"{temp} {cap} - {name}"
    if cap:
        return f"{cap} - {name}"
    return name


def saga_name(path):
    parts = split_parts(path)
    if len(parts) < 2:
        return "Películas"
    parent = parts[-2]
    looks = RE_SAGA_PART.match(normalize_name(parent)) or "part" in parent.lower()
    return parts[-3] if looks and len(parts) >= 3 else parent


def describe(path, share, resolver):
    """Lo que la app guarda para un archivo: dict con group/title/img/skip/is_series."""
    parts = split_parts(path)
    q = build_query(path)
    cover = resolver.resolve(q) if resolver else {"type": None, "url": f"{R2_BASE}/{NOT_FOUND}"}
    st = detect_series_structure(parts, path)
    is_series = st is not None or cover.get("type") == "series"
    if is_series:
        sname = (st[0] if st else None) or cover.get("id") or re.sub(r"\d+.*", "", file_base(path)).strip() or share
        season = first(st[1] if st else None, cover.get("season"), 1)
        group = f"{normalize_name(sname)}_s{pad2(season)}"
    else:
        sname, season, group = None, None, None
    title = display_title(path, cover, is_series, st[0] if st else None)
    return {"path": path, "query": q, "is_series": is_series, "series": sname, "season": season,
            "group": group, "title": title, "img": cover["url"], "cover": cover,
            "skip": cover.get("skip", 0) if is_series else 0}


def load_index(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)
