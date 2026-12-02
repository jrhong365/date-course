"""
Date Course Generation, Route Optimization, and Radius-Expanding Swap Engine
for Date Navigation (데이트 내비게이션).

Works directly with in-memory PlaceCatalog (verified real places + sanitized
nationwide public data) and DateNavStore (Supabase PostgreSQL / SQLite fallback).
"""

import datetime
import random
import uuid

from db_store import DateNavStore, get_catalog
from public_api import fetch_live_public_places, fetch_weather
from region_coords import format_travel_segment, get_region_center, haversine_km

TIME_TEMPLATES = {
    "오전": [
        ("10:30", "culture_or_spot", "오전 산책 · 전시"),
        ("12:30", "restaurant", "추천 점심 맛집"),
        ("14:00", "cafe", "감성 카페 · 디저트"),
    ],
    "오후": [
        ("13:30", "cafe", "오후 카페 · 브런치"),
        ("15:30", "culture_or_spot", "전시 · 명소 나들이"),
        ("18:00", "restaurant", "추천 저녁 맛집"),
    ],
    "종일": [
        ("11:00", "culture_or_spot", "전시 · 명소 관람"),
        ("13:00", "restaurant", "추천 점심 맛집"),
        ("15:00", "cafe_or_healing", "감성 카페 · 휴식"),
        ("18:00", "dinner_or_activity", "저녁 식사 · 마무리"),
    ],
    "저녁": [
        ("17:30", "cafe_or_spot", "노을 산책 · 카페"),
        ("19:00", "restaurant", "분위기 저녁 맛집"),
        ("20:40", "activity_or_cafe", "여유로운 저녁 마무리"),
    ],
}

CONCEPT_SLOT_OVERRIDES = {
    "맛집": {
        "종일": [
            ("11:30", "restaurant", "로컬 점심 맛집"),
            ("13:30", "cafe", "디저트 · 커피 타임"),
            ("15:30", "culture_or_spot", "소화 겸 명소 산책"),
            ("18:00", "restaurant_alt", "저녁 미식 코스"),
        ],
    },
    "액티비티": {
        "종일": [
            ("11:00", "workshop_or_spot", "체험 · 공방 · 명소"),
            ("13:00", "restaurant", "에너지 충전 맛집"),
            ("15:00", "cafe", "휴식 카페 타임"),
            ("17:30", "activity_or_spot", "즐길거리 · 액티비티"),
        ],
    },
    "문화": {
        "종일": [
            ("11:00", "culture_or_spot", "전시 · 문화행사 관람"),
            ("13:00", "restaurant", "근처 추천 맛집"),
            ("15:00", "workshop_or_spot", "공방 · 문화 공간"),
            ("17:30", "cafe", "여운을 나누는 카페"),
        ],
    },
    "감성": {
        "종일": [
            ("11:30", "cafe", "브런치 · 감성 카페"),
            ("13:30", "culture_or_spot", "감성 명소 · 전시"),
            ("15:30", "workshop_or_cafe", "소품 공방 · 티타임"),
            ("18:00", "restaurant", "무드 있는 저녁 식사"),
        ],
    },
}

COMPANION_TIPS = {
    "커플": "연애 초기 커플에게 잘 어울리도록 대화하기 좋은 분위기와 자연스러운 도보 동선으로 구성했어요.",
    "부부": "부부 나들이에 맞춰 이동 부담을 줄이고 쾌적한 식사와 여유로운 휴식 비중을 높였어요.",
    "친구": "친구와 신나게 즐길 수 있도록 핫한 맛집과 체험·즐길거리를 균형 있게 담았어요.",
    "가족": "가족 모두가 편안하게 이동할 수 있도록 인접 권역 명소와 식사 위주로 구성했어요.",
}


def _matches_role(place: dict, role_key: str, concept: str, companion: str) -> bool:
    cat = place.get("category", "")
    is_cafe = int(place.get("is_cafe", 0)) == 1 or cat == "카페"

    if role_key in ("culture_or_spot", "workshop_or_spot", "activity_or_spot"):
        return cat in ("여행·명소", "공방·체험")
    if role_key in ("restaurant", "restaurant_alt", "dinner_or_activity"):
        return cat == "식당" and not is_cafe
    if role_key in ("cafe", "cafe_or_healing", "activity_or_cafe"):
        return is_cafe
    if role_key == "cafe_or_spot":
        return is_cafe or cat == "여행·명소"
    if role_key == "workshop_or_cafe":
        return cat == "공방·체험" or is_cafe
    return True


def _query_candidates(
    sido: str,
    sigungu: str,
    role_key: str,
    concept: str,
    companion: str,
    is_rainy: bool,
    exclude_ids: set[str],
    live_places: list[dict],
) -> list[dict]:
    catalog = get_catalog()
    candidates: list[dict] = []

    # 1. Live Public API places matching role
    for lp in live_places:
        if lp["id"] in exclude_ids:
            continue
        if _matches_role(lp, role_key, concept, companion):
            item = dict(lp)
            item["_rank_bonus"] = 35 if (not sigungu or item.get("sigungu") == sigungu) else 15
            candidates.append(item)

    # 2. Exact sigungu places from catalog (verified real places lead via high date_score!)
    regional = catalog.query(sido, sigungu)
    matched_local = [
        dict(p) for p in regional
        if p["id"] not in exclude_ids and _matches_role(p, role_key, concept, companion)
    ]

    # Fallback 1: broaden to nearest neighboring districts in same sido if sigungu has < 3 matching venues
    center_lat, center_lng = get_region_center(sido, sigungu)
    if len(matched_local) + len(candidates) < 3:
        seen = {p["id"] for p in matched_local} | exclude_ids
        sido_cands = [
            p for p in catalog.query(sido, "")
            if p["id"] not in seen and _matches_role(p, role_key, concept, companion)
        ]
        sido_cands.sort(key=lambda p: haversine_km(center_lat, center_lng, p["lat"], p["lng"]))
        for p in sido_cands[:20]:
            cp = dict(p)
            cp["_expanded_region"] = True
            matched_local.append(cp)
            seen.add(p["id"])

    # Fallback 2: any nearest high-score place in same sido
    if len(matched_local) + len(candidates) < 2:
        seen = {p["id"] for p in matched_local} | exclude_ids
        sido_any = [p for p in catalog.query(sido, "") if p["id"] not in seen]
        sido_any.sort(key=lambda p: haversine_km(center_lat, center_lng, p["lat"], p["lng"]))
        for p in sido_any[:15]:
            cp = dict(p)
            cp["_expanded_region"] = True
            matched_local.append(cp)
            seen.add(p["id"])

    for p in matched_local[:50]:
        bonus = 0
        if p.get("source") == "verified_public":
            bonus += 24  # Strongly prefer verified real venues!
        if concept in (p.get("concept_tags") or ""):
            bonus += 10
        if is_rainy and (p.get("category") in ("카페", "공방·체험", "식당") or p.get("is_cafe")):
            bonus += 8
        if p.get("category") == "공방·체험" and role_key in ("workshop_or_spot", "workshop_or_cafe"):
            bonus += 14
        if p.get("_expanded_region"):
            dist_center = haversine_km(center_lat, center_lng, p["lat"], p["lng"])
            bonus -= min(45, 22 + int(dist_center * 3))
        p["_rank_bonus"] = bonus
        candidates.append(p)

    return candidates


def _pick_best_candidate(
    candidates: list[dict],
    anchor: dict | None,
    used_names: set[str],
    used_sub_cats: set[str],
    role_key: str,
    avoid_ids: set[str] | None = None,
    diversify: bool = False,
) -> dict | None:
    filtered = [c for c in candidates if c["name"] not in used_names]
    if not filtered:
        filtered = candidates
    if not filtered:
        return None

    avoid_ids = avoid_ids or set()
    # When regenerating ("다른 조합 추천"), prefer candidates NOT in previous courses first
    if avoid_ids:
        fresh = [c for c in filtered if c["id"] not in avoid_ids]
        if fresh:
            filtered = fresh

    scored = []
    for c in filtered:
        total = int(c.get("date_score", 50)) + int(c.get("_rank_bonus", 0))
        if role_key in ("restaurant_alt", "dinner_or_activity") and c.get("sub_category") in used_sub_cats:
            total -= 10
        if anchor is not None:
            dist = haversine_km(anchor["lat"], anchor["lng"], c["lat"], c["lng"])
            if dist <= 1.0:
                total += 20
            elif dist <= 2.5:
                total += 12
            elif dist <= 5.0:
                total += 2
            else:
                total -= min(28, dist * 2.5)
            if anchor.get("dong") and c.get("dong") and anchor["dong"] == c["dong"]:
                total += 6
        total += random.uniform(0, 14.0 if diversify else 7.0)
        scored.append((total, c))

    scored.sort(key=lambda x: x[0], reverse=True)
    # Weighted pick from top-K quality candidates so every regeneration feels genuinely fresh!
    top_k = scored[: (8 if diversify else 4)]
    if len(top_k) == 1:
        return top_k[0][1]
    min_s = min(s for s, _ in top_k)
    weights = [max(1.0, (s - min_s) + (6.0 if diversify else 3.0)) for s, _ in top_k]
    return random.choices([c for _, c in top_k], weights=weights, k=1)[0]


def _attach_route_metrics(stops: list[dict]) -> dict:
    total_km = 0.0
    total_travel_min = 0
    for idx, stop in enumerate(stops):
        if idx < len(stops) - 1:
            nxt = stops[idx + 1]
            d_km = haversine_km(stop["lat"], stop["lng"], nxt["lat"], nxt["lng"])
            seg = format_travel_segment(d_km)
            stop["next_segment"] = seg
            total_km += d_km
            total_travel_min += seg["minutes"]
        else:
            stop["next_segment"] = None

    return {
        "total_distance_km": round(total_km, 2),
        "total_travel_minutes": total_travel_min,
        "stop_count": len(stops),
    }


def _strip_internal_keys(place: dict) -> dict:
    return {k: v for k, v in place.items() if not k.startswith("_")}


def generate_course(
    store: DateNavStore,
    sido: str,
    sigungu: str,
    time_slot: str = "종일",
    concept: str = "힐링",
    companion: str = "커플",
    enable_public_api: bool = True,
    exclude_ids: list[str] | None = None,
) -> dict:
    weather = fetch_weather(store, sido, sigungu)
    live_places, active_api_providers = fetch_live_public_places(
        store, sido, sigungu, enable_public_api=enable_public_api
    )

    template = CONCEPT_SLOT_OVERRIDES.get(concept, {}).get(time_slot) or TIME_TEMPLATES.get(
        time_slot, TIME_TEMPLATES["종일"]
    )

    stops = []
    used_ids: set[str] = set()
    used_names: set[str] = set()
    used_sub_cats: set[str] = set()
    avoid_ids: set[str] = set(exclude_ids or [])
    diversify = bool(avoid_ids)
    anchor = None

    for time_label, role_key, role_title in template:
        cands = _query_candidates(
            sido=sido,
            sigungu=sigungu,
            role_key=role_key,
            concept=concept,
            companion=companion,
            is_rainy=weather.get("is_rainy", False),
            exclude_ids=used_ids,
            live_places=live_places,
        )
        chosen = _pick_best_candidate(
            cands, anchor, used_names, used_sub_cats, role_key,
            avoid_ids=avoid_ids, diversify=diversify,
        )
        if not chosen:
            continue

        clean = _strip_internal_keys(chosen)
        clean["slot_index"] = len(stops)
        clean["time"] = time_label
        clean["role_key"] = role_key
        clean["role_title"] = role_title
        clean["liked"] = None

        reasons = []
        if str(clean.get("source", "")).startswith("public_api"):
            reasons.append("실시간 공공 API 최신 정보 반영")
        elif clean.get("source") == "verified_public":
            reasons.append("실존 검증 공공데이터 선별")
        else:
            reasons.append("광고 없는 공공데이터 선별")
        if anchor and clean.get("dong") and clean["dong"] == anchor.get("dong"):
            reasons.append(f"같은 {clean['dong']} 도보권 동선")
        elif clean.get("dong"):
            reasons.append(f"{clean['dong']} 권역")
        if weather.get("is_rainy") and (clean["category"] in ("카페", "공방·체험", "식당") or clean.get("is_cafe")):
            reasons.append("우천 실내 추천")
        clean["recommend_reason"] = " · ".join(reasons)

        stops.append(clean)
        used_ids.add(clean["id"])
        used_names.add(clean["name"])
        used_sub_cats.add(clean.get("sub_category", ""))
        anchor = clean

    route_summary = _attach_route_metrics(stops)
    region_display = f"{sido} {sigungu}".strip() if sigungu else sido
    title = f"{sigungu or sido} {concept} 데이트"
    course_id = uuid.uuid4().hex[:10]
    created_at = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=9))).strftime(
        "%Y-%m-%d %H:%M:%S"
    )
    public_api_count = sum(1 for s in stops if str(s.get("source", "")).startswith("public_api"))

    course = {
        "course_id": course_id,
        "title": title,
        "region_display": region_display,
        "sido": sido,
        "sigungu": sigungu,
        "time_slot": time_slot,
        "concept": concept,
        "companion": companion,
        "companion_tip": COMPANION_TIPS.get(companion, COMPANION_TIPS["커플"]),
        "weather": weather,
        "public_api_used": enable_public_api,
        "active_api_providers": active_api_providers,
        "public_api_stop_count": public_api_count,
        "route_summary": route_summary,
        "stops": stops,
        "is_saved": False,
        "share_count": 0,
        "created_at": created_at,
    }

    store.upsert_course(course, is_saved=False)
    store.log_metric("course_generated", f"{region_display}|{concept}|{companion}")
    return course


def find_swap_alternatives(
    store: DateNavStore,
    sido: str,
    sigungu: str,
    current_stop: dict,
    neighbor_lat: float,
    neighbor_lng: float,
    exclude_ids: list[str],
    concept: str = "힐링",
    companion: str = "커플",
    enable_public_api: bool = True,
) -> dict:
    """
    Find replacement places when user clicks [마음에 드나요? - 아니오].
    Implements IA Exception #1: when <3 same-category options within 1.5km,
    automatically expand search radius (1km -> 3km+) & suggest popular other categories.
    """
    catalog = get_catalog()
    excl = set(exclude_ids)
    role_key = current_stop.get("role_key", "culture_or_spot")
    target_cat = current_stop.get("category", "식당")
    is_cafe_slot = role_key == "cafe" or int(current_stop.get("is_cafe", 0)) == 1

    live_places, _ = fetch_live_public_places(store, sido, sigungu, enable_public_api=enable_public_api)

    def same_cat(p: dict) -> bool:
        if is_cafe_slot:
            return p.get("category") == "카페" or int(p.get("is_cafe", 0)) == 1
        return p.get("category") == target_cat

    same_cat_list = []
    if target_cat in ("여행·명소", "공방·체험"):
        for lp in live_places:
            if lp["id"] not in excl:
                d = haversine_km(neighbor_lat, neighbor_lng, lp["lat"], lp["lng"])
                item = dict(lp)
                item["distance_km"] = d
                item["match_badge"] = "공공 API · 실시간"
                same_cat_list.append(item)

    for p in catalog.query(sido, sigungu):
        if p["id"] in excl or not same_cat(p):
            continue
        item = dict(p)
        d = haversine_km(neighbor_lat, neighbor_lng, p["lat"], p["lng"])
        item["distance_km"] = d
        item["match_badge"] = "같은 권역 · 같은 카테고리" if d <= 1.5 else "반경 확장 (3km) · 같은 카테고리"
        same_cat_list.append(item)

    same_cat_list.sort(
        key=lambda x: (
            x["distance_km"] > 1.5,
            -(int(x.get("date_score", 50)) + (20 if x.get("source") == "verified_public" else 0))
            + x["distance_km"] * 10,
        )
    )
    primary = same_cat_list[:5]

    expanded_notice = ""
    need_expand = len([x for x in primary if x["distance_km"] <= 1.5]) < 3

    if need_expand:
        expanded_notice = (
            "주변 1km 내 동일 카테고리 대안이 적어 검색 반경을 3km로 넓히고 "
            "다른 카테고리의 인기 장소를 함께 제안했어요."
        )
        if len(primary) < 4:
            seen = excl | {x["id"] for x in primary}
            for p in catalog.query(sido, ""):
                if p["id"] in seen or not same_cat(p):
                    continue
                item = dict(p)
                d = haversine_km(neighbor_lat, neighbor_lng, p["lat"], p["lng"])
                item["distance_km"] = d
                item["match_badge"] = "반경 확장 (3km+) · 같은 카테고리"
                primary.append(item)
                seen.add(p["id"])
                if len(primary) >= 5:
                    break

    seen_all = excl | {x["id"] for x in primary}
    other_cat_list = []
    for pool in (catalog.query(sido, sigungu), catalog.query(sido, "")):
        for p in pool:
            if p["id"] in seen_all or p.get("category") == target_cat:
                continue
            item = dict(p)
            d = haversine_km(neighbor_lat, neighbor_lng, p["lat"], p["lng"])
            item["distance_km"] = d
            item["match_badge"] = "다른 카테고리 · 인기"
            other_cat_list.append(item)
            seen_all.add(p["id"])
        if len(other_cat_list) >= 3:
            break

    other_cat_list.sort(
        key=lambda x: (
            -(int(x.get("date_score", 50)) + (20 if x.get("source") == "verified_public" else 0))
            + x["distance_km"] * 8
        )
    )
    combined = primary[:4] + other_cat_list[:3]

    return {
        "expanded": need_expand,
        "notice": expanded_notice,
        "radius_label": "3km 확장 탐색" if need_expand else "1km 동일 권역",
        "alternatives": combined,
    }


def apply_swap_to_course(
    store: DateNavStore,
    course_id: str,
    slot_index: int,
    new_place: dict,
) -> dict | None:
    course = store.get_course(course_id)
    if not course:
        return None
    stops = course.get("stops", [])
    if slot_index < 0 or slot_index >= len(stops):
        return None

    old = stops[slot_index]
    replacement = _strip_internal_keys(new_place)
    replacement["slot_index"] = slot_index
    replacement["time"] = old["time"]
    replacement["role_key"] = old["role_key"]
    replacement["role_title"] = old["role_title"]
    replacement["liked"] = True
    replacement["recommend_reason"] = (
        f"직접 교체한 장소 · {replacement.get('source_label', '공공데이터 검증 장소')}"
    )
    stops[slot_index] = replacement

    course["stops"] = stops
    course["route_summary"] = _attach_route_metrics(stops)
    course["public_api_stop_count"] = sum(
        1 for s in stops if str(s.get("source", "")).startswith("public_api")
    )

    store.update_course_json(course_id, course)
    store.log_metric("place_swapped", f"{course_id}|slot={slot_index}|{replacement['name']}")
    return course
