"""
Shared API Router for Date Navigation (데이트 내비게이션).
Used identically by:
- Vercel Serverless Function (api/index.py)
- Local Full-Stack Dev Server (app.py)
"""

import datetime
import urllib.parse

from db_store import DateNavStore, get_catalog
from planner import apply_swap_to_course, find_swap_alternatives, generate_course
from public_api import (
    fetch_seoul_cultural_events,
    fetch_tour_api_places,
    fetch_weather,
    get_api_status_summary,
)

PRESETS = [
    {
        "label": "서울 종로 힐링 데이트",
        "sido": "서울",
        "sigungu": "종로구",
        "time_slot": "종일",
        "concept": "힐링",
        "companion": "커플",
        "desc": "국립현대미술관·경복궁 → 북촌 맛집 → 한옥 카페",
    },
    {
        "label": "서울 성수·서울숲 감성 코스",
        "sido": "서울",
        "sigungu": "성동구",
        "time_slot": "종일",
        "concept": "감성",
        "companion": "커플",
        "desc": "서울숲·디뮤지엄 → 성수 핫플 다이닝 → 루프탑 카페",
    },
    {
        "label": "서울 마포 연남·홍대 나들이",
        "sido": "서울",
        "sigungu": "마포구",
        "time_slot": "오후",
        "concept": "감성",
        "companion": "커플",
        "desc": "연남 로스터리 카페 → 경의선숲길·상상마당 → 맛집",
    },
    {
        "label": "부산 해운대 오션뷰 데이트",
        "sido": "부산",
        "sigungu": "해운대구",
        "time_slot": "종일",
        "concept": "힐링",
        "companion": "부부",
        "desc": "블루라인파크·동백섬 → 해운대 맛집 → 오션뷰 카페",
    },
    {
        "label": "경기 수원 행궁동 체험·맛집",
        "sido": "경기",
        "sigungu": "수원시",
        "time_slot": "종일",
        "concept": "액티비티",
        "companion": "친구",
        "desc": "행궁동 공방거리 → 수원화성 산책 → 성곽뷰 카페",
    },
]


def get_bootstrap_data(store: DateNavStore) -> dict:
    summary = get_catalog().get_summary()
    return {
        "total_places": summary["total_places"],
        "verified_places": summary["verified_places"],
        "clean_public_places": summary["clean_public_places"],
        "categories": summary["categories"],
        "regions": summary["regions"],
        "presets": PRESETS,
        "db_status": store.get_db_status(),
        "api_status": get_api_status_summary(store),
        "metrics": store.get_metrics(),
    }


def handle_api_request(method: str, path: str, body: dict | None = None) -> tuple[int, dict]:
    """Dispatch any /api/* HTTP request and return (status_code, json_dict)."""
    body = body or {}
    store = DateNavStore()
    try:
        if method == "GET":
            if path == "/api/health":
                summary = get_catalog().get_summary()
                return 200, {
                    "ok": True,
                    "service": "Date Navigation (데이트 내비게이션)",
                    "db": store.get_db_status(),
                    "catalog": {
                        "total_places": summary["total_places"],
                        "verified_places": summary["verified_places"],
                        "regions_count": len(summary["regions"]),
                    },
                    "checked_at": datetime.datetime.now(
                        datetime.timezone(datetime.timedelta(hours=9))
                    ).strftime("%Y-%m-%d %H:%M:%S"),
                }

            if path == "/api/bootstrap":
                return 200, get_bootstrap_data(store)

            if path == "/api/metrics":
                return 200, store.get_metrics()

            if path == "/api/public-api/status":
                status = get_api_status_summary(store)
                status["db_status"] = store.get_db_status()
                return 200, status

            if path == "/api/courses/saved":
                return 200, {"courses": store.list_saved_courses(50)}

            if path.startswith("/api/courses/"):
                course_id = path.split("/api/courses/", 1)[1].strip("/")
                course = store.get_course(course_id)
                if not course:
                    return 404, {"error": "코스를 찾을 수 없습니다."}
                return 200, {"course": course}

            return 404, {"error": "Unknown endpoint"}

        if method == "POST":
            if path == "/api/courses/generate":
                sido = (body.get("sido") or "서울").strip()
                sigungu = (body.get("sigungu") or "").strip()
                time_slot = (body.get("time_slot") or "종일").strip()
                concept = (body.get("concept") or "힐링").strip()
                companion = (body.get("companion") or "커플").strip()
                enable_public_api = bool(body.get("enable_public_api", True))
                exclude_ids = body.get("exclude_ids") if isinstance(body.get("exclude_ids"), list) else []

                course = generate_course(
                    store=store,
                    sido=sido,
                    sigungu=sigungu,
                    time_slot=time_slot,
                    concept=concept,
                    companion=companion,
                    enable_public_api=enable_public_api,
                    exclude_ids=[str(x) for x in exclude_ids[:30]],
                )
                return 200, {"course": course}

            if path.startswith("/api/courses/") and path.endswith("/save"):
                parts = path.strip("/").split("/")
                course_id = parts[2] if len(parts) >= 4 else ""
                save_flag = bool(body.get("save", True))
                ok = store.set_course_saved(course_id, save_flag)
                if not ok:
                    return 404, {"error": "코스를 찾을 수 없습니다."}
                return 200, {"saved": save_flag, "course_id": course_id}

            if path.startswith("/api/courses/") and path.endswith("/share"):
                parts = path.strip("/").split("/")
                course_id = parts[2] if len(parts) >= 4 else ""
                store.increment_share(course_id)
                return 200, {"ok": True, "share_path": f"/?share={course_id}"}

            if path.startswith("/api/courses/") and path.endswith("/alternatives"):
                parts = path.strip("/").split("/")
                course_id = parts[2] if len(parts) >= 4 else ""
                slot_index = int(body.get("slot_index", 0))
                course = store.get_course(course_id)
                if not course:
                    return 404, {"error": "코스를 찾을 수 없습니다."}
                stops = course.get("stops", [])
                if slot_index < 0 or slot_index >= len(stops):
                    return 400, {"error": "잘못된 일정 슬롯입니다."}
                current_stop = stops[slot_index]
                neighbor = stops[slot_index - 1] if slot_index > 0 else (stops[1] if len(stops) > 1 else current_stop)
                exclude_ids = [s["id"] for s in stops]
                result = find_swap_alternatives(
                    store=store,
                    sido=course["sido"],
                    sigungu=course["sigungu"],
                    current_stop=current_stop,
                    neighbor_lat=neighbor["lat"],
                    neighbor_lng=neighbor["lng"],
                    exclude_ids=exclude_ids,
                    concept=course["concept"],
                    companion=course["companion"],
                    enable_public_api=course.get("public_api_used", True),
                )
                return 200, result

            if path.startswith("/api/courses/") and path.endswith("/swap"):
                parts = path.strip("/").split("/")
                course_id = parts[2] if len(parts) >= 4 else ""
                slot_index = int(body.get("slot_index", 0))
                new_place = body.get("place")
                if not isinstance(new_place, dict):
                    return 400, {"error": "교체할 장소 정보가 필요합니다."}
                updated = apply_swap_to_course(store, course_id, slot_index, new_place)
                if not updated:
                    return 404, {"error": "코스 업데이트에 실패했습니다."}
                return 200, {"course": updated}

            if path == "/api/feedback":
                rating = max(1, min(5, int(body.get("rating", 5))))
                tags = body.get("tags", [])
                tags_str = ",".join(tags) if isinstance(tags, list) else str(tags)
                comment = (body.get("comment") or "").strip()[:300]
                course_id = (body.get("course_id") or "").strip()
                sido = (body.get("sido") or "").strip()
                sigungu = (body.get("sigungu") or "").strip()
                concept = (body.get("concept") or "").strip()
                store.add_feedback(course_id, rating, tags_str, comment, sido, sigungu, concept)
                return 200, {"ok": True, "metrics": store.get_metrics()}

            if path == "/api/public-api/config":
                if "tour_api_key" in body:
                    store.set_setting("TOUR_API_KEY", str(body["tour_api_key"]))
                if "seoul_api_key" in body:
                    val = str(body["seoul_api_key"]).strip() or "sample"
                    store.set_setting("SEOUL_API_KEY", val)
                store.clear_cache()
                status = get_api_status_summary(store)
                status["db_status"] = store.get_db_status()
                return 200, {"ok": True, "api_status": status}

            if path == "/api/public-api/test":
                sido = (body.get("sido") or "서울").strip()
                sigungu = (body.get("sigungu") or "종로구").strip()
                weather = fetch_weather(store, sido, sigungu, force=True)
                seoul_events = fetch_seoul_cultural_events(store, sigungu, force=True) if sido == "서울" else []
                tour_places = fetch_tour_api_places(store, sido, sigungu, force=True)
                status = get_api_status_summary(store)
                status["db_status"] = store.get_db_status()
                return 200, {
                    "region": f"{sido} {sigungu}".strip(),
                    "weather": weather,
                    "seoul_events_count": len(seoul_events),
                    "seoul_events_sample": seoul_events[:3],
                    "tour_places_count": len(tour_places),
                    "tour_places_sample": tour_places[:3],
                    "api_status": status,
                }

            if path == "/api/places/refresh":
                sido = (body.get("sido") or "서울").strip()
                sigungu = (body.get("sigungu") or "").strip()
                name = (body.get("name") or "").strip()
                seoul_events = fetch_seoul_cultural_events(store, sigungu, force=False) if sido == "서울" else []
                tour_places = fetch_tour_api_places(store, sido, sigungu, force=False)
                query = name.split(" · ")[0].strip() or f"{sigungu} {name}".strip()
                return 200, {
                    "checked_at": datetime.datetime.now(
                        datetime.timezone(datetime.timedelta(hours=9))
                    ).strftime("%Y-%m-%d %H:%M:%S"),
                    "place_name": name,
                    "live_public_count": len(seoul_events) + len(tour_places),
                    "naver_map_url": f"https://map.naver.com/p/search/{urllib.parse.quote(query)}",
                    "kakao_map_url": f"https://map.kakao.com/?q={urllib.parse.quote(query)}",
                    "message": "공공데이터 최신 상태를 확인했습니다. 실시간 영업시간·예약은 네이버지도·카카오맵에서 바로 확인하실 수 있어요.",
                }

            return 404, {"error": "Unknown endpoint"}

        if method == "DELETE":
            if path.startswith("/api/courses/"):
                course_id = path.split("/api/courses/", 1)[1].strip("/")
                store.set_course_saved(course_id, False)
                return 200, {"deleted": True}
            return 404, {"error": "Unknown endpoint"}

        return 405, {"error": "Method not allowed"}
    except Exception as exc:
        return 500, {"error": f"서버 처리 중 오류가 발생했습니다: {str(exc)}"}
    finally:
        store.close()
