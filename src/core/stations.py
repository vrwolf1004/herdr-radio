"""방송 목록의 순수 규칙: 설정 항목 정리, 장르 목록 정리, 다음·이전 방송 고르기."""


def clean_stations(items):
    """{"name", "url", "country"} 목록을 고른다. 빈 url 은 건너뛰고, name 이 없으면 url 을 쓴다."""
    stations = []
    for item in items if isinstance(items, list) else []:
        if not isinstance(item, dict):
            continue
        url = item.get("url")
        if not isinstance(url, str) or not url.strip():
            continue
        name = item.get("name")
        name = name.strip() if isinstance(name, str) and name.strip() else url.strip()
        country = item.get("country")
        country = country.strip() if isinstance(country, str) else ""
        stations.append({"name": name, "url": url.strip(), "country": country})
    return stations


def normalize_genres(genres):
    """장르 목록을 정리한다. 방송이 하나도 없는 장르와 이름이 없는 장르는 뺀다."""
    result = []
    for genre in genres if isinstance(genres, list) else []:
        if not isinstance(genre, dict):
            continue
        stations = clean_stations(genre.get("stations"))
        name = genre.get("name")
        if stations and isinstance(name, str) and name.strip():
            result.append({"name": name.strip(), "stations": stations})
    return result


def step_source(stations, genres, url):
    """next/prev 가 돌 목록. 지금 방송이 stations 에 있으면 stations, 추천 장르에 있으면 그 장르의 방송들."""
    if url and url not in (s["url"] for s in stations):
        for genre in genres:
            if any(s["url"] == url for s in genre["stations"]):
                return genre["stations"]
    return stations


def pick_step_index(urls, current_url, delta):
    """urls 에서 current_url 의 다음(delta=1) 또는 이전(delta=-1) 자리. 현재 방송이 목록에 없으면 처음 또는 끝. urls 는 비어 있지 않아야 한다."""
    if current_url in urls:
        return (urls.index(current_url) + delta) % len(urls)
    return 0 if delta > 0 else len(urls) - 1
