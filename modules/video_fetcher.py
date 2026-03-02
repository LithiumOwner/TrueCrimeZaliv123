"""
modules/video_fetcher.py
Загрузка стоковых видеоклипов и фото с Pexels API.
Бесплатный tier: 200 запросов/час.
"""

import hashlib
import logging
import os
import random
import sys
import time
from pathlib import Path
from typing import Optional
from urllib.parse import urlencode

import requests

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
import config

logger = logging.getLogger(__name__)

PEXELS_VIDEO_API = "https://api.pexels.com/videos/search"
PEXELS_PHOTO_API = "https://api.pexels.com/v1/search"

# Fallback ключевые слова если основные не дают результатов
FALLBACK_KEYWORDS = [
    "dark city night",
    "detective silhouette",
    "crime scene investigation",
    "courtroom law",
    "police lights",
    "prison bars",
    "newspaper reading",
    "old documents files",
    "city streets rain",
    "interrogation room",
]


def _get_headers() -> dict:
    if not config.PEXELS_API_KEY:
        raise RuntimeError("[VideoFetcher] PEXELS_API_KEY not set in .env")
    return {"Authorization": config.PEXELS_API_KEY}


def _download_file(url: str, dest_path: str, timeout: int = 60) -> bool:
    """Скачивает файл по URL с прогрессом."""
    try:
        with requests.get(url, stream=True, timeout=timeout) as r:
            r.raise_for_status()
            total = int(r.headers.get("content-length", 0))
            downloaded = 0
            with open(dest_path, "wb") as f:
                for chunk in r.iter_content(chunk_size=1024 * 256):
                    if chunk:
                        f.write(chunk)
                        downloaded += len(chunk)
            logger.debug(f"[VideoFetcher] Downloaded {downloaded/1024/1024:.1f}MB -> {dest_path}")
            return True
    except Exception as e:
        logger.error(f"[VideoFetcher] Download failed {url}: {e}")
        if os.path.exists(dest_path):
            os.remove(dest_path)
        return False


def _pick_best_video_file(video_files: list) -> Optional[dict]:
    """
    Выбирает лучший видеофайл из списка вариантов Pexels.
    Приоритет: HD (1920px), затем SD.
    """
    if not video_files:
        return None

    # Сортируем по ширине (убывание)
    sorted_files = sorted(video_files, key=lambda x: x.get("width", 0), reverse=True)

    # Пробуем найти Full HD
    for vf in sorted_files:
        if vf.get("width", 0) >= 1920:
            return vf

    # Берём максимальное доступное
    return sorted_files[0]


def search_videos(
    keyword: str,
    per_page: int = 5,
    page: int = 1,
    orientation: str = "landscape",
    min_width: int = 1280,
) -> list[dict]:
    """
    Ищет видеоклипы на Pexels по ключевому слову.

    Returns:
        Список dict с полями: id, url, duration, width, height, download_url
    """
    params = {
        "query": keyword,
        "per_page": per_page,
        "page": page,
        "orientation": orientation,
    }
    url = f"{PEXELS_VIDEO_API}?{urlencode(params)}"

    try:
        response = requests.get(url, headers=_get_headers(), timeout=15)
        response.raise_for_status()
        data = response.json()
        videos = data.get("videos", [])

        results = []
        for video in videos:
            files = video.get("video_files", [])
            best_file = _pick_best_video_file(files)
            if not best_file:
                continue
            if best_file.get("width", 0) < min_width:
                continue

            results.append({
                "id": video["id"],
                "duration": video.get("duration", 0),
                "width": best_file.get("width", 0),
                "height": best_file.get("height", 0),
                "download_url": best_file.get("link", ""),
                "keyword": keyword,
            })

        logger.debug(f"[VideoFetcher] '{keyword}': {len(results)} usable videos found")
        return results

    except requests.exceptions.HTTPError as e:
        if e.response.status_code == 429:
            logger.warning("[VideoFetcher] Rate limited by Pexels API, waiting 60s...")
            time.sleep(60)
        else:
            logger.error(f"[VideoFetcher] HTTP error for '{keyword}': {e}")
        return []
    except Exception as e:
        logger.error(f"[VideoFetcher] Error searching '{keyword}': {e}")
        return []


def fetch_video_clips(
    keywords: list[str],
    output_dir: str,
    total_clips: int = 20,
) -> list[str]:
    """
    Скачивает нужное количество видеоклипов по ключевым словам.

    Args:
        keywords: список ключевых слов для поиска
        output_dir: директория для сохранения клипов
        total_clips: сколько всего клипов нужно скачать

    Returns:
        Список путей к скачанным клипам
    """
    output_path = Path(output_dir)
    output_path.mkdir(parents=True, exist_ok=True)

    logger.info(f"[VideoFetcher] Fetching {total_clips} clips using {len(keywords)} keywords")

    # Перемешиваем ключевые слова
    kw_list = list(keywords)
    random.shuffle(kw_list)

    # Дополняем fallback ключевыми словами если мало
    if len(kw_list) < 5:
        kw_list.extend(FALLBACK_KEYWORDS)

    # Собираем пул видео
    video_pool: list[dict] = []
    seen_ids: set = set()

    clips_per_keyword = max(2, total_clips // len(kw_list) + 1)

    for keyword in kw_list:
        if len(video_pool) >= total_clips * 2:
            break

        results = search_videos(keyword, per_page=clips_per_keyword)
        for video in results:
            if video["id"] not in seen_ids and video["download_url"]:
                seen_ids.add(video["id"])
                video_pool.append(video)

        time.sleep(0.3)  # Небольшая задержка чтобы не попасть в rate limit

    # Если пула мало — добавляем fallback
    if len(video_pool) < total_clips // 2:
        logger.warning(f"[VideoFetcher] Pool too small ({len(video_pool)}), using fallback keywords")
        for keyword in FALLBACK_KEYWORDS:
            results = search_videos(keyword, per_page=5)
            for video in results:
                if video["id"] not in seen_ids:
                    seen_ids.add(video["id"])
                    video_pool.append(video)
            time.sleep(0.3)

    logger.info(f"[VideoFetcher] Video pool: {len(video_pool)} candidates")

    # Скачиваем нужное количество
    downloaded: list[str] = []
    random.shuffle(video_pool)

    for i, video in enumerate(video_pool[:total_clips + 5]):
        if len(downloaded) >= total_clips:
            break

        # Имя файла на основе ID и keyword
        safe_kw = re.sub(r'[^\w]', '_', video.get("keyword", "clip"))[:20]
        filename = f"clip_{i:03d}_{video['id']}_{safe_kw}.mp4"
        dest = str(output_path / filename)

        # Пропускаем если уже скачан
        if os.path.exists(dest) and os.path.getsize(dest) > 10240:
            logger.debug(f"[VideoFetcher] Already exists: {filename}")
            downloaded.append(dest)
            continue

        logger.info(f"[VideoFetcher] Downloading {i+1}: {filename} ({video['width']}x{video['height']}, {video['duration']}s)")

        if _download_file(video["download_url"], dest):
            if os.path.getsize(dest) > 10240:  # минимум 10KB
                downloaded.append(dest)
            else:
                logger.warning(f"[VideoFetcher] File too small, skipping: {filename}")
                os.remove(dest)
        else:
            logger.warning(f"[VideoFetcher] Failed to download: {filename}")

        time.sleep(0.2)

    logger.info(f"[VideoFetcher] Successfully downloaded {len(downloaded)}/{total_clips} clips")

    if len(downloaded) < 3:
        raise RuntimeError(f"[VideoFetcher] Not enough clips downloaded: {len(downloaded)}")

    return downloaded


def fetch_thumbnail_photo(
    keywords: list[str],
    output_dir: str,
) -> Optional[str]:
    """
    Скачивает стоковое фото для thumbnail.

    Returns:
        Путь к скачанному фото или None
    """
    output_path = Path(output_dir)
    output_path.mkdir(parents=True, exist_ok=True)

    # Приоритетные ключевые слова для thumbnail
    thumb_keywords = keywords[:3] + ["mystery dark", "crime investigation", "detective"]

    for keyword in thumb_keywords:
        try:
            params = {
                "query": keyword,
                "per_page": 3,
                "orientation": "landscape",
                "size": "large",
            }
            url = f"{PEXELS_PHOTO_API}?{urlencode(params)}"
            response = requests.get(url, headers=_get_headers(), timeout=10)
            response.raise_for_status()
            data = response.json()
            photos = data.get("photos", [])

            if not photos:
                continue

            # Берём первое подходящее фото
            for photo in photos:
                src = photo.get("src", {})
                photo_url = src.get("large2x") or src.get("large") or src.get("original")
                if not photo_url:
                    continue

                dest = str(output_path / f"thumb_photo_{photo['id']}.jpg")
                if os.path.exists(dest) and os.path.getsize(dest) > 10240:
                    return dest

                if _download_file(photo_url, dest):
                    logger.info(f"[VideoFetcher] Thumbnail photo downloaded: {dest}")
                    return dest

            time.sleep(0.3)

        except Exception as e:
            logger.error(f"[VideoFetcher] Thumbnail photo search failed for '{keyword}': {e}")

    logger.warning("[VideoFetcher] No thumbnail photo found, will generate without photo")
    return None


# Добавляем re в импорты
import re
