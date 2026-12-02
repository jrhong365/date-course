"""
Public API integration module for Date Navigation (데이트 내비게이션).

Integrates three real public/open APIs using zero external dependencies:
1. 서울 열린데이터 광장 문화행사정보 Open API (openapi.seoul.go.kr)
   - Works out-of-the-box with official 'sample' key (or personal SEOUL_API_KEY)
2. Open-Meteo 실시간 기상 API (api.open-meteo.com)
   - Keyless nationwide real-time weather & precipitation for indoor/outdoor scoring
3. 한국관광공사 TourAPI 4.0 (공공데이터포털 data.go.kr)
   - searchFestival2 / areaBasedList2 when TOUR_API_KEY is configured
"""

import datetime
import json
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request

from db_store import DateNavStore
from region_coords import (
    SEOUL_SIGUNGU_CODES,
    TOUR_AREA_CODES,
    estimate_place_coords,
    extract_dong,
    get_region_center,
)

CACHE_TTL_SECONDS = 1800  # 30 minutes
HTTP_TIMEOUT = 2.8  # Fast timeout so Vercel serverless always stays well under 10s

WMO_WEATHER_MAP = {
    0: ("맑음", "☀️", False),
    1: ("대체로 맑음", "🌤️", False),
    2: ("구름 조금", "⛅", False),
    3: ("흐림", "☁️", False),
    45: ("안개", "🌫️", False),
    48: ("안개", "🌫️", False),
    51: ("가벼운 이슬비", "🌦️", True),
    53: ("이슬비", "🌦️", True),
    55: ("강한 이슬비", "🌧️", True),
    61: ("약한 비", "🌧️", True),
    63: ("비", "🌧️", True),
    65: ("강한 비", "⛈️", True),
    71: ("약한 눈", "🌨️", True),
    73: ("눈", "❄️", True),
    75: ("강한 눈", "❄️", True),
    80: ("소나기", "🌦️", True),
    81: ("소나기", "🌧️", True),
    82: ("강한 소나기", "⛈️", True),
    95: ("뇌우", "⛈️", True),
}


def _http_get_json(url: str, timeout: float = HTTP_TIMEOUT) -> dict:
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "DateNavigationApp/2.0 (+https://data.go.kr)",
            "Accept": "application/json",
        },
    )
    ctx = ssl.create_default_context()
    with urllib.request.urlopen(req, timeout=timeout, context=ctx) as resp:
        raw = resp.read().decode("utf-8", errors="replace")
        return json.loads(raw)


def _format_tour_service_key(raw_key: str) -> str:
    key = raw_key.strip()
    if "%" in key:
        return key
    return urllib.parse.quote(key, safe="")


def fetch_weather(store: DateNavStore, sido: str, sigungu: str, force: bool = False) -> dict:
    """Fetch real-time weather via Open-Meteo (no API key required)."""
    lat, lng = get_region_center(sido, sigungu)
    cache_key = f"weather:{sido}:{sigungu}"
    if not force:
        cached = store.get_cache(cache_key, CACHE_TTL_SECONDS)
        if cached:
            return cached

    url = (
        f"https://api.open-meteo.com/v1/forecast"
        f"?latitude={lat}&longitude={lng}"
        f"&current=temperature_2m,weather_code,precipitation"
        f"&timezone=Asia%2FSeoul"
    )
    t0 = time.time()
    try:
        data = _http_get_json(url)
        cur = data.get("current", {})
        code = int(cur.get("weather_code", 0))
        temp = cur.get("temperature_2m")
        precip = cur.get("precipitation", 0)
        label, icon, is_rainy = WMO_WEATHER_MAP.get(code, ("맑음", "☀️", False))
        if precip and float(precip) > 0:
            is_rainy = True
        result = {
            "available": True,
            "provider": "Open-Meteo 실시간 기상 API",
            "temperature": round(float(temp), 1) if temp is not None else None,
            "label": label,
            "icon": icon,
            "is_rainy": is_rainy,
            "tip": (
                "비·눈 소식이 있어 실내 전시·감성 카페·공방 위주로 동선을 우선 추천했어요."
                if is_rainy
                else "야외 산책과 도보 이동하기 좋은 날씨예요!"
            ),
        }
        elapsed = int((time.time() - t0) * 1000)
        store.set_cache(cache_key, result)
        store.log_api(
            "Open-Meteo 기상 API",
            "v1/forecast",
            "OK",
            1,
            elapsed,
            f"{sido} {sigungu} {label} {result['temperature']}°C",
        )
        return result
    except Exception as exc:
        elapsed = int((time.time() - t0) * 1000)
        store.log_api("Open-Meteo 기상 API", "v1/forecast", "OFFLINE_FALLBACK", 0, elapsed, str(exc))
        return {
            "available": False,
            "provider": "Open-Meteo 실시간 기상 API",
            "temperature": None,
            "label": "연결 대기",
            "icon": "🌤️",
            "is_rainy": False,
            "tip": "검증된 공공데이터 기반으로 최적 동선을 생성했습니다.",
        }


def fetch_seoul_cultural_events(
    store: DateNavStore,
    sigungu: str = "",
    force: bool = False,
) -> list[dict]:
    """
    Fetch live Seoul cultural events/exhibitions/festivals from Seoul Open Data Plaza.
    Uses official 'sample' key by default (returns up to 5 real events with zero signup).
    """
    api_key = store.get_setting("SEOUL_API_KEY", "sample")
    limit = 5 if api_key.lower() == "sample" else 40
    cache_key = f"seoul_events:{api_key[:6]}:{sigungu}"
    if not force:
        cached = store.get_cache(cache_key, CACHE_TTL_SECONDS)
        if cached is not None:
            return cached

    url = f"http://openapi.seoul.go.kr:8088/{urllib.parse.quote(api_key)}/json/culturalEventInfo/1/{limit}/"
    t0 = time.time()
    try:
        data = _http_get_json(url)
        block = data.get("culturalEventInfo", {})
        rows = block.get("row", [])
        places = []
        for idx, item in enumerate(rows):
            title = (item.get("TITLE") or "").strip()
            if not title:
                continue
            guname = (item.get("GUNAME") or "").strip() or sigungu or "종로구"
            codename = (item.get("CODENAME") or "문화행사").strip()
            place_name = (item.get("PLACE") or "").strip()
            date_str = (item.get("DATE") or "").strip()
            use_fee = (item.get("USE_FEE") or "").strip()
            org_link = (item.get("ORG_LINK") or item.get("HMPG_ADDR") or "").strip()
            img = (item.get("MAIN_IMG") or "").strip()

            lat, lng = None, None
            try:
                v1 = float(item.get("LAT") or 0)
                v2 = float(item.get("LOT") or 0)
                if 36.5 < v1 < 38.5 and 126.0 < v2 < 128.0:
                    lat, lng = v1, v2
                elif 36.5 < v2 < 38.5 and 126.0 < v1 < 128.0:
                    lat, lng = v2, v1
            except Exception:
                pass
            if lat is None or lng is None:
                lat, lng = estimate_place_coords("서울", guname, place_name, title)

            detail_parts = [p for p in [place_name, date_str, use_fee] if p]
            # Use venue name (place_name) for accurate map search when available!
            map_query_name = place_name or title
            places.append({
                "id": f"SEOUL_EVT_{idx}_{abs(hash(title)) % 100000}",
                "name": title,
                "map_query": f"서울 {guname} {map_query_name}".strip(),
                "category": "여행·명소",
                "sub_category": f"서울시 {codename}",
                "sido": "서울",
                "sigungu": guname,
                "address": f"서울특별시 {guname} {place_name}".strip(),
                "dong": extract_dong(place_name),
                "phone": "",
                "detail": " · ".join(detail_parts) or "서울 열린데이터 광장 실시간 문화행사",
                "url": org_link,
                "image": img,
                "lat": round(lat, 6),
                "lng": round(lng, 6),
                "is_cafe": 0,
                "date_score": 97,
                "concept_tags": "문화,힐링,감성",
                "source": "public_api_seoul",
                "source_label": "서울 공공 API 실시간",
            })

        # Keep only matching sigungu events when sigungu is specified so route stays tight!
        if sigungu:
            ordered = [p for p in places if p["sigungu"] == sigungu]
        else:
            ordered = places

        elapsed = int((time.time() - t0) * 1000)
        store.set_cache(cache_key, ordered)
        store.log_api(
            "서울 열린데이터 광장 API",
            "culturalEventInfo",
            "OK",
            len(places),
            elapsed,
            f"실시간 문화행사 {len(places)}건 수신 (해당 구 {len(ordered)}건)",
        )
        return ordered
    except Exception as exc:
        elapsed = int((time.time() - t0) * 1000)
        store.log_api("서울 열린데이터 광장 API", "culturalEventInfo", "OFFLINE_FALLBACK", 0, elapsed, str(exc))
        return []


def fetch_tour_api_places(
    store: DateNavStore,
    sido: str,
    sigungu: str = "",
    force: bool = False,
) -> list[dict]:
    """Fetch real-time places from Korea Tourism Organization TourAPI 4.0 when key is configured."""
    raw_key = store.get_setting("TOUR_API_KEY", "") or store.get_setting("PUBLIC_DATA_API_KEY", "")
    if not raw_key:
        return []

    area_code = TOUR_AREA_CODES.get(sido, "")
    if not area_code:
        return []

    sigungu_code = SEOUL_SIGUNGU_CODES.get(sigungu, "") if sido == "서울" else ""
    cache_key = f"tourapi:{area_code}:{sigungu_code}"
    if not force:
        cached = store.get_cache(cache_key, CACHE_TTL_SECONDS)
        if cached is not None:
            return cached

    encoded_key = _format_tour_service_key(raw_key)
    today_ymd = datetime.datetime.now().strftime("%Y%m%d")
    results = []
    endpoints = [
        ("KorService2", "searchFestival2", f"eventStartDate={today_ymd}&arrange=R"),
        ("KorService2", "areaBasedList2", "contentTypeId=14&arrange=Q"),
        ("KorService2", "areaBasedList2", "contentTypeId=12&arrange=Q"),
        ("KorService2", "areaBasedList2", "contentTypeId=39&arrange=Q"),
    ]

    for service_ver, op, extra_qs in endpoints:
        sig_qs = f"&sigunguCode={sigungu_code}" if sigungu_code else ""
        url = (
            f"https://apis.data.go.kr/B551011/{service_ver}/{op}"
            f"?serviceKey={encoded_key}&MobileOS=ETC&MobileApp=DateNavigation"
            f"&_type=json&numOfRows=10&pageNo=1&areaCode={area_code}{sig_qs}&{extra_qs}"
        )
        t0 = time.time()
        try:
            data = _http_get_json(url)
            body = data.get("response", {}).get("body", {})
            items_wrap = body.get("items", {})
            items = items_wrap.get("item", []) if isinstance(items_wrap, dict) else []
            if isinstance(items, dict):
                items = [items]

            parsed_count = 0
            for item in items:
                title = (item.get("title") or "").strip()
                if not title:
                    continue
                addr = (item.get("addr1") or f"{sido} {sigungu}").strip()
                tel = (item.get("tel") or "").strip()
                img = (item.get("firstimage") or item.get("firstimage2") or "").strip()
                cid = str(item.get("contentid") or abs(hash(title)) % 100000)
                ctype = str(item.get("contenttypeid") or "")
                cat3 = str(item.get("cat3") or "")

                try:
                    lng = float(item.get("mapx") or 0)
                    lat = float(item.get("mapy") or 0)
                    if not (32.0 < lat < 39.0 and 124.0 < lng < 132.0):
                        lat, lng = estimate_place_coords(sido, sigungu, addr, title)
                except Exception:
                    lat, lng = estimate_place_coords(sido, sigungu, addr, title)

                is_cafe = 0
                if ctype == "39":
                    t_lower = title.lower()
                    if cat3 == "A05020900" or any(k in t_lower for k in ("카페", "커피", "cafe", "coffee", "베이커리", "디저트", "찻집")):
                        category, sub_cat, detail, tags, is_cafe = (
                            "카페", "TourAPI 카페·디저트", "한국관광공사 TourAPI 검증 카페", "힐링,감성,카페", 1
                        )
                    else:
                        category, sub_cat, detail, tags = (
                            "식당", "TourAPI 검증 맛집", "한국관광공사 TourAPI 검증 음식점", "맛집,감성,힐링"
                        )
                elif "Festival" in op or ctype == "15":
                    s_dt, e_dt = item.get("eventstartdate", ""), item.get("eventenddate", "")
                    category, sub_cat = "여행·명소", "공공 축제·행사"
                    detail = f"행사 기간: {s_dt} ~ {e_dt}" if s_dt else "한국관광공사 TourAPI 실시간 축제"
                    tags = "문화,힐링,액티비티,감성"
                elif ctype == "14":
                    category, sub_cat, detail, tags = (
                        "여행·명소", "문화시설·전시", "한국관광공사 TourAPI 문화·전시 공간", "문화,감성,힐링"
                    )
                else:
                    category, sub_cat, detail, tags = (
                        "여행·명소", "관광지·공원", "한국관광공사 TourAPI 공원·명소", "힐링,감성,문화"
                    )

                results.append({
                    "id": f"TOURAPI_{cid}",
                    "name": title,
                    "category": category,
                    "sub_category": sub_cat,
                    "sido": sido,
                    "sigungu": sigungu or "",
                    "address": addr,
                    "dong": extract_dong(addr),
                    "phone": tel,
                    "detail": detail,
                    "url": "",
                    "image": img,
                    "lat": round(lat, 6),
                    "lng": round(lng, 6),
                    "is_cafe": is_cafe,
                    "date_score": 99,
                    "concept_tags": tags,
                    "source": "public_api_tour",
                    "source_label": "공공데이터포털 TourAPI",
                })
                parsed_count += 1

            elapsed = int((time.time() - t0) * 1000)
            store.log_api("공공데이터포털 TourAPI", op, "OK", parsed_count, elapsed, f"{sido} {sigungu} {parsed_count}건 수신")
        except Exception as exc:
            elapsed = int((time.time() - t0) * 1000)
            store.log_api("공공데이터포털 TourAPI", op, "ERROR", 0, elapsed, str(exc))

    unique = {p["id"]: p for p in results}
    final_list = list(unique.values())
    if final_list:
        store.set_cache(cache_key, final_list)
    return final_list


def fetch_live_public_places(
    store: DateNavStore,
    sido: str,
    sigungu: str,
    enable_public_api: bool = True,
) -> tuple[list[dict], list[str]]:
    if not enable_public_api:
        return [], []

    live_places = []
    providers = []

    tour_places = fetch_tour_api_places(store, sido, sigungu)
    if tour_places:
        live_places.extend(tour_places)
        providers.append(f"공공데이터포털 TourAPI ({len(tour_places)}건)")

    if sido == "서울":
        seoul_places = fetch_seoul_cultural_events(store, sigungu)
        if seoul_places:
            live_places.extend(seoul_places)
            providers.append(f"서울 열린데이터 광장 ({len(seoul_places)}건)")

    return live_places, providers


def get_api_status_summary(store: DateNavStore) -> dict:
    tour_key = store.get_setting("TOUR_API_KEY", "") or store.get_setting("PUBLIC_DATA_API_KEY", "")
    seoul_key = store.get_setting("SEOUL_API_KEY", "sample")

    return {
        "tour_api": {
            "name": "한국관광공사 TourAPI 4.0 (공공데이터포털)",
            "configured": bool(tour_key),
            "key_preview": (tour_key[:6] + "••••" + tour_key[-4:]) if len(tour_key) > 10 else ("설정됨" if tour_key else ""),
            "endpoints": [
                "apis.data.go.kr/B551011/KorService2/searchFestival2",
                "apis.data.go.kr/B551011/KorService2/areaBasedList2",
            ],
            "description": "공공데이터포털 인증키 설정 시 전국 실시간 문화축제·공원·전시·맛집을 자동 조합합니다.",
        },
        "seoul_api": {
            "name": "서울 열린데이터 광장 문화행사정보 API",
            "configured": True,
            "using_sample_key": seoul_key.lower() == "sample",
            "key_preview": "sample (기본 제공)" if seoul_key.lower() == "sample" else (seoul_key[:6] + "••••"),
            "endpoints": ["openapi.seoul.go.kr:8088/{KEY}/json/culturalEventInfo"],
            "description": "별도 키 발급 없이도 기본 sample 키로 서울 실시간 전시·공연·축제를 즉시 조회합니다.",
        },
        "weather_api": {
            "name": "Open-Meteo 실시간 기상 API",
            "configured": True,
            "endpoints": ["api.open-meteo.com/v1/forecast"],
            "description": "키 없이 전국 지역별 실시간 날씨·강수 여부를 조회해 실내/야외 추천에 반영합니다.",
        },
        "recent_logs": store.get_recent_api_logs(15),
    }
