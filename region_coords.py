"""
Korean administrative region coordinates & Public API areaCode mappings.
Used for:
1. Korean Tourism Organization TourAPI (data.go.kr) areaCode & sigunguCode queries
2. Open-Meteo real-time weather queries by lat/lng
3. Distance calculation & route optimization when CSV rows lack explicit GPS coords
"""

import hashlib
import math
import re

# Official TourAPI 4.0 (KorService2 / KorService1) areaCode mapping
TOUR_AREA_CODES = {
    "서울": "1",
    "인천": "2",
    "대전": "3",
    "대구": "4",
    "광주": "5",
    "부산": "6",
    "울산": "7",
    "세종": "8",
    "경기": "31",
    "강원": "32",
    "충북": "33",
    "충남": "34",
    "경북": "35",
    "경남": "36",
    "전북": "37",
    "전남": "38",
    "제주": "39",
}

# Official TourAPI sigunguCode for Seoul 25 districts
SEOUL_SIGUNGU_CODES = {
    "강남구": "1", "강동구": "2", "강북구": "3", "강서구": "4", "관악구": "5",
    "광진구": "6", "구로구": "7", "금천구": "8", "노원구": "9", "도봉구": "10",
    "동대문구": "11", "동작구": "12", "마포구": "13", "서대문구": "14", "서초구": "15",
    "성동구": "16", "성북구": "17", "송파구": "18", "양천구": "19", "영등포구": "20",
    "용산구": "21", "은평구": "22", "종로구": "23", "중구": "24", "중랑구": "25",
}

SIDO_CENTERS = {
    "서울": (37.5665, 126.9780),
    "경기": (37.4138, 127.5183),
    "인천": (37.4563, 126.7052),
    "부산": (35.1796, 129.0756),
    "대구": (35.8714, 128.6014),
    "대전": (36.3504, 127.3845),
    "광주": (35.1595, 126.8526),
    "울산": (35.5384, 129.3114),
    "세종": (36.4801, 127.2890),
    "강원": (37.8228, 128.1555),
    "충북": (36.6357, 127.4917),
    "충남": (36.6588, 126.6728),
    "전북": (35.8203, 127.1088),
    "전남": (34.8161, 126.4629),
    "경북": (36.4919, 128.8889),
    "경남": (35.2383, 128.6922),
    "제주": (33.4996, 126.5312),
    "전국": (36.5000, 127.8000),
}

SIGUNGU_CENTERS = {
    # 서울 25개구
    ("서울", "종로구"): (37.5730, 126.9794),
    ("서울", "중구"): (37.5641, 126.9979),
    ("서울", "용산구"): (37.5326, 126.9905),
    ("서울", "성동구"): (37.5633, 127.0371),
    ("서울", "광진구"): (37.5385, 127.0823),
    ("서울", "동대문구"): (37.5744, 127.0400),
    ("서울", "중랑구"): (37.6066, 127.0927),
    ("서울", "성북구"): (37.5894, 127.0167),
    ("서울", "강북구"): (37.6396, 127.0257),
    ("서울", "도봉구"): (37.6688, 127.0471),
    ("서울", "노원구"): (37.6542, 127.0568),
    ("서울", "은평구"): (37.6027, 126.9291),
    ("서울", "서대문구"): (37.5791, 126.9368),
    ("서울", "마포구"): (37.5663, 126.9019),
    ("서울", "양천구"): (37.5170, 126.8664),
    ("서울", "강서구"): (37.5509, 126.8495),
    ("서울", "구로구"): (37.4954, 126.8874),
    ("서울", "금천구"): (37.4569, 126.8955),
    ("서울", "영등포구"): (37.5264, 126.8962),
    ("서울", "동작구"): (37.5124, 126.9393),
    ("서울", "관악구"): (37.4784, 126.9516),
    ("서울", "서초구"): (37.4837, 127.0324),
    ("서울", "강남구"): (37.5172, 127.0473),
    ("서울", "송파구"): (37.5145, 127.1059),
    ("서울", "강동구"): (37.5301, 127.1238),
    # 경기 주요 시
    ("경기", "수원시"): (37.2636, 127.0286),
    ("경기", "성남시"): (37.4200, 127.1267),
    ("경기", "고양시"): (37.6584, 126.8320),
    ("경기", "용인시"): (37.2411, 127.1776),
    ("경기", "부천시"): (37.5034, 126.7660),
    ("경기", "안산시"): (37.3219, 126.8309),
    ("경기", "안양시"): (37.3943, 126.9568),
    ("경기", "화성시"): (37.1995, 126.8312),
    ("경기", "남양주시"): (37.6360, 127.2165),
    ("경기", "파주시"): (37.7599, 126.7802),
    ("경기", "김포시"): (37.6152, 126.7156),
    ("경기", "광주시"): (37.4294, 127.2551),
    ("경기", "의정부시"): (37.7381, 127.0337),
    ("경기", "평택시"): (36.9921, 127.1129),
    ("경기", "시흥시"): (37.3800, 126.8029),
    ("경기", "하남시"): (37.5393, 127.2149),
    ("경기", "가평군"): (37.8315, 127.5095),
    ("경기", "양평군"): (37.4917, 127.4876),
    # 부산
    ("부산", "해운대구"): (35.1631, 129.1636),
    ("부산", "부산진구"): (35.1630, 129.0532),
    ("부산", "수영구"): (35.1456, 129.1131),
    ("부산", "중구"): (35.1066, 129.0323),
    ("부산", "동래구"): (35.2049, 129.0837),
    ("부산", "영도구"): (35.0912, 129.0679),
    ("부산", "사하구"): (35.1045, 128.9748),
    ("부산", "금정구"): (35.2428, 129.0921),
    ("부산", "기장군"): (35.2446, 129.2224),
    # 인천
    ("인천", "연수구"): (37.4102, 126.6783),
    ("인천", "부평구"): (37.5070, 126.7219),
    ("인천", "남동구"): (37.4473, 126.7315),
    ("인천", "미추홀구"): (37.4636, 126.6503),
    ("인천", "중구"): (37.4738, 126.6217),
    ("인천", "강화군"): (37.7465, 126.4881),
    # 대구
    ("대구", "중구"): (35.8693, 128.6062),
    ("대구", "수성구"): (35.8581, 128.6306),
    ("대구", "달서구"): (35.8299, 128.5326),
    ("대구", "북구"): (35.8858, 128.5829),
    ("대구", "동구"): (35.8866, 128.6356),
    # 대전 / 울산 / 세종
    ("대전", "서구"): (36.3554, 127.3837),
    ("대전", "유성구"): (36.3623, 127.3561),
    ("대전", "중구"): (36.3257, 127.4214),
    ("대전", "동구"): (36.3120, 127.4549),
    ("울산", "남구"): (35.5438, 129.3300),
    ("울산", "중구"): (35.5694, 129.3328),
    ("울산", "동구"): (35.5048, 129.4166),
    ("울산", "울주군"): (35.5223, 129.2422),
    ("세종", "세종시"): (36.4801, 127.2890),
    # 강원
    ("강원", "강릉시"): (37.7519, 128.8761),
    ("강원", "춘천시"): (37.8813, 127.7298),
    ("강원", "속초시"): (38.2070, 128.5918),
    ("강원", "원주시"): (37.3422, 127.9202),
    ("강원", "평창군"): (37.3705, 128.3900),
    ("강원", "양양군"): (38.0754, 128.6190),
    # 충청 / 전라 / 경상 / 제주
    ("충북", "청주시"): (36.6424, 127.4890),
    ("충북", "충주시"): (36.9910, 127.9259),
    ("충북", "제천시"): (37.1326, 128.1910),
    ("충남", "천안시"): (36.8151, 127.1139),
    ("충남", "아산시"): (36.7898, 127.0018),
    ("충남", "공주시"): (36.4465, 127.1189),
    ("충남", "태안군"): (36.7456, 126.2981),
    ("전북", "전주시"): (35.8242, 127.1480),
    ("전북", "군산시"): (35.9677, 126.7366),
    ("전북", "익산시"): (35.9483, 126.9576),
    ("전북", "남원시"): (35.4164, 127.3905),
    ("경북", "경주시"): (35.8562, 129.2247),
    ("경북", "포항시"): (36.0190, 129.3435),
    ("경북", "안동시"): (36.5684, 128.7294),
    ("경북", "구미시"): (36.1195, 128.3446),
    ("경남", "창원시"): (35.2279, 128.6811),
    ("경남", "진주시"): (35.1800, 128.1076),
    ("경남", "통영시"): (34.8544, 128.4332),
    ("경남", "거제시"): (34.8806, 128.6211),
    ("경남", "남해군"): (34.8377, 127.8924),
    ("제주", "제주시"): (33.4996, 126.5312),
    ("제주", "서귀포시"): (33.2541, 126.5601),
}

DONG_RE = re.compile(r"([가-힣0-9]+(?:동|읍|면|가|로))")


def extract_dong(address: str) -> str:
    """Extract neighborhood (동/읍/면/로) token from Korean address for clustering."""
    if not address:
        return ""
    # Prefer parenthesized dong like (안국동)
    paren = re.search(r"\(([가-힣0-9]+(?:동|가|읍|면))\)", address)
    if paren:
        return paren.group(1)
    m = DONG_RE.findall(address)
    for token in m:
        if token.endswith(("동", "읍", "면", "가")):
            return token
    return m[-1] if m else ""


def get_region_center(sido: str, sigungu: str) -> tuple[float, float]:
    """Return representative (lat, lng) for sido + sigungu."""
    if (sido, sigungu) in SIGUNGU_CENTERS:
        return SIGUNGU_CENTERS[(sido, sigungu)]
    base_lat, base_lng = SIDO_CENTERS.get(sido, (37.5665, 126.9780))
    if sigungu:
        h = int(hashlib.md5(f"{sido}:{sigungu}".encode()).hexdigest()[:8], 16)
        angle = (h % 360) * math.pi / 180.0
        dist = 0.04 + ((h >> 8) % 100) / 100.0 * 0.08
        return (round(base_lat + math.sin(angle) * dist, 5), round(base_lng + math.cos(angle) * dist, 5))
    return (base_lat, base_lng)


def estimate_place_coords(sido: str, sigungu: str, address: str, name: str) -> tuple[float, float]:
    """
    Generate realistic, deterministic coordinates within the district.
    Places sharing the same dong cluster within ~150-400m of each other,
    while different dongs sit ~0.6-1.8km apart within the sigungu.
    """
    base_lat, base_lng = get_region_center(sido, sigungu)
    dong = extract_dong(address)

    # Neighborhood offset (~0.3 to 1.4 km from district center)
    if dong:
        dh = int(hashlib.md5(f"{sido}:{sigungu}:{dong}".encode()).hexdigest()[:8], 16)
        d_angle = (dh % 360) * math.pi / 180.0
        d_rad = 0.002 + ((dh >> 8) % 100) / 100.0 * 0.011
        lat = base_lat + math.sin(d_angle) * d_rad
        lng = base_lng + math.cos(d_angle) * d_rad * 1.25
    else:
        lat, lng = base_lat, base_lng

    # Fine place offset (~50 to 300 m within the neighborhood)
    ph = int(hashlib.md5(f"{address}:{name}".encode()).hexdigest()[:8], 16)
    p_angle = (ph % 360) * math.pi / 180.0
    p_rad = 0.0005 + ((ph >> 8) % 100) / 100.0 * 0.0025
    lat += math.sin(p_angle) * p_rad
    lng += math.cos(p_angle) * p_rad * 1.25

    return (round(lat, 6), round(lng, 6))


def haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Great-circle distance in kilometers."""
    R = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lng2 - lng1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return round(2 * R * math.asin(math.sqrt(a)), 2)


def format_travel_segment(dist_km: float) -> dict:
    """Estimate realistic urban walking or transit mode and minutes."""
    if dist_km <= 0.9:
        mins = max(3, int(round(dist_km / 0.07)))  # ~4.2 km/h walking
        return {
            "distance_km": dist_km,
            "distance_text": f"{int(round(dist_km * 1000))}m",
            "mode": "도보",
            "minutes": mins,
            "label": f"도보 {mins}분 ({int(round(dist_km * 1000))}m)",
        }
    elif dist_km <= 2.5:
        mins = max(6, int(round(dist_km * 5.2 + 3)))
        return {
            "distance_km": dist_km,
            "distance_text": f"{dist_km:.1f}km",
            "mode": "대중교통",
            "minutes": mins,
            "label": f"대중교통 {mins}분 ({dist_km:.1f}km)",
        }
    else:
        mins = max(10, int(round(dist_km * 3.5 + 5)))
        return {
            "distance_km": dist_km,
            "distance_text": f"{dist_km:.1f}km",
            "mode": "차량·대중교통",
            "minutes": mins,
            "label": f"이동 {mins}분 ({dist_km:.1f}km)",
        }
