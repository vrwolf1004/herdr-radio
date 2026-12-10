"""Radio Browser 검색의 순수 규칙: 요청 인자, 결과 정리, 캐시 항목의 신선도, 호스트 순서. 네트워크와 파일은 extend/radio.py 가 맡는다."""


def search_params(keyword, limit):
    return {
        "name": keyword,
        "limit": limit,
        "hidebroken": "true",
        "order": "clickcount",
        "reverse": "true",
    }


def parse_results(stations):
    """검색 응답을 {"name", "country", "url"} 목록으로 바꾼다. 재생할 주소가 없는 항목은 뺀다."""
    results = []
    for station in stations:
        url = station.get("url_resolved") or station.get("url") or ""
        if not url:
            continue
        results.append(
            {
                "name": (station.get("name") or "").strip(),
                "country": station.get("country") or "",
                "url": url,
            }
        )
    return results


def cache_key(keyword, limit):
    return f"{limit}:{keyword.strip().lower()}"


def is_fresh(entry, now, ttl):
    return isinstance(entry, dict) and now - entry.get("at", 0) < ttl


def prune(cache, now, ttl):
    """기간이 지난 캐시 항목을 뺀 사본을 돌려준다."""
    return {k: v for k, v in (cache if isinstance(cache, dict) else {}).items()
            if isinstance(v, dict) and now - v.get("at", 0) < ttl}


def host_order(last_good, hosts):
    """마지막으로 성공한 호스트를 먼저 두고, 나머지는 hosts 순서를 그대로 쓴다."""
    if last_good in hosts:
        return [last_good] + [host for host in hosts if host != last_good]
    return list(hosts)
