from fastapi import FastAPI, Query
from fastapi.middleware.cors import CORSMiddleware
from ytmusicapi import YTMusic
from typing import Optional, List, Dict, Any

app = FastAPI(title="RAYB YTMusic Catalog Service")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# Inisialisasi YTMusic mode publik (lokalisasi Indonesia)
yt = YTMusic(language="en", location="ID")


def parse_duration_to_seconds(item: Dict[str, Any]) -> int:
    if isinstance(item.get("duration_seconds"), int) and item["duration_seconds"] > 0:
        return item["duration_seconds"]
    raw_dur = item.get("duration")
    if isinstance(raw_dur, str) and ":" in raw_dur:
        parts = [int(p) for p in raw_dur.split(":") if p.isdigit()]
        if len(parts) == 2:
            return parts[0] * 60 + parts[1]
        if len(parts) == 3:
            return parts[0] * 3600 + parts[1] * 60 + parts[2]
    return 0


def get_best_thumbnail(thumbnails: Optional[List[Dict[str, Any]]]) -> str:
    if not thumbnails:
        return ""
    sorted_thumbs = sorted(thumbnails, key=lambda t: t.get("width", 0), reverse=True)
    url = sorted_thumbs[0].get("url", "")
    # Tingkatkan resolusi thumbnail googleusercontent jika tersedia
    if "lh3.googleusercontent.com" in url and "=w" in url:
        base = url.split("=w")[0]
        return f"{base}=w600-h600-l90-rj"
    return url


def normalize_track(raw: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    video_id = raw.get("videoId")
    title = raw.get("title")
    if not video_id or not title:
        return None

    artists_list = raw.get("artists") or []
    artist_names = ", ".join([a.get("name", "") for a in artists_list if a.get("name")])
    artist_id = artists_list[0].get("id") if artists_list else None

    album_obj = raw.get("album")
    album_name = album_obj.get("name") if isinstance(album_obj, dict) else None
    album_id = album_obj.get("id") if isinstance(album_obj, dict) else None

    return {
        "id": video_id,
        "title": title,
        "artist": artist_names or "Unknown Artist",
        "artistId": artist_id,
        "album": album_name or "Single",
        "albumId": album_id,
        "artworkUrl": get_best_thumbnail(raw.get("thumbnails")),
        "durationSec": parse_duration_to_seconds(raw),
        "provider": "ytmusic",
    }


@app.get("/health")
def health_check():
    return {"status": "ok", "service": "ytmusicapi"}


@app.get("/home")
def get_home():
    sections = yt.get_home(limit=6)
    formatted_sections = []
    for sec in sections:
        title = sec.get("title", "")
        contents = sec.get("contents", [])
        playlists = []
        tracks = []
        for item in contents:
            if item.get("playlistId"):
                playlists.append({
                    "id": item["playlistId"],
                    "title": item.get("title", "Playlist"),
                    "subtitle": item.get("description", ""),
                    "artworkUrl": get_best_thumbnail(item.get("thumbnails")),
                })
            elif item.get("videoId"):
                t = normalize_track(item)
                if t:
                    tracks.append(t)
        if playlists or tracks:
            formatted_sections.append({
                "title": title,
                "playlists": playlists,
                "tracks": tracks,
            })
    return {"sections": formatted_sections}


@app.get("/charts")
def get_charts(country: str = Query("ID", max_length=2)):
    data = yt.get_charts(country=country.upper())
    songs_raw = data.get("songs", {}).get("items", []) or data.get("videos", {}).get("items", [])
    tracks = [t for item in songs_raw if (t := normalize_track(item)) is not None]
    return {"country": country.upper(), "tracks": tracks}


@app.get("/moods")
def get_moods():
    categories = yt.get_mood_categories()
    result = []
    for group_name, items in categories.items():
        for item in items:
            result.append({
                "group": group_name,
                "title": item.get("title"),
                "params": item.get("params"),
            })
    return {"moods": result}


@app.get("/mood-playlists")
def get_mood_playlists(params: str):
    raw_playlists = yt.get_mood_playlists(params)
    playlists = []
    for pl in raw_playlists:
        if pl.get("playlistId"):
            playlists.append({
                "id": pl["playlistId"],
                "title": pl.get("title", "Playlist"),
                "subtitle": pl.get("description", ""),
                "artworkUrl": get_best_thumbnail(pl.get("thumbnails")),
            })
    return {"playlists": playlists}


@app.get("/playlist/{playlist_id}")
def get_playlist_detail(playlist_id: str):
    pl = yt.get_playlist(playlist_id, limit=40)
    tracks = [t for item in pl.get("tracks", []) if (t := normalize_track(item)) is not None]
    return {
        "id": pl.get("id", playlist_id),
        "title": pl.get("title", "Playlist"),
        "description": pl.get("description", ""),
        "artworkUrl": get_best_thumbnail(pl.get("thumbnails")),
        "tracks": tracks,
    }


@app.get("/search")
def search(q: str, filter: Optional[str] = None, limit: int = 20):
    # filter bisa: songs, albums, artists, playlists, atau None
    raw_results = yt.search(q, filter=filter, limit=limit)
    tracks = []
    playlists = []
    for item in raw_results:
        res_type = item.get("resultType")
        if res_type in ("song", "video"):
            t = normalize_track(item)
            if t:
                tracks.append(t)
        elif res_type == "playlist" and item.get("browseId"):
            playlists.append({
                "id": item["browseId"],
                "title": item.get("title", "Playlist"),
                "subtitle": item.get("author", ""),
                "artworkUrl": get_best_thumbnail(item.get("thumbnails")),
            })
    return {"tracks": tracks, "playlists": playlists}


@app.get("/suggestions")
def search_suggestions(q: str):
    return {"suggestions": yt.get_search_suggestions(q)}


@app.get("/watch/{video_id}")
def get_watch_data(video_id: str):
    watch = yt.get_watch_playlist(videoId=video_id, limit=15)
    up_next = [t for item in watch.get("tracks", []) if (t := normalize_track(item)) is not None]

    lyrics_text = None
    lyrics_browse_id = watch.get("lyrics")
    if lyrics_browse_id:
        try:
            lyr = yt.get_lyrics(lyrics_browse_id)
            lyrics_text = lyr.get("lyrics")
        except Exception:
            lyrics_text = None

    return {
        "upNext": up_next,
        "lyrics": lyrics_text,
        "relatedBrowseId": watch.get("related"),
    }