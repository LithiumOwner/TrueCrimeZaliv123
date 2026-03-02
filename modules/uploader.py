"""
modules/uploader.py
Загрузка видео на YouTube через YouTube Data API v3.
Использует OAuth 2.0 для авторизации.
"""

import logging
import os
import sys
import time
from pathlib import Path
from typing import Optional

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
import config

logger = logging.getLogger(__name__)

# YouTube API scopes
YOUTUBE_SCOPES = ["https://www.googleapis.com/auth/youtube.upload"]

# Размер чанка для resumable upload (256KB кратно)
CHUNK_SIZE = 256 * 1024 * 4  # 1MB


def _get_authenticated_service():
    """
    Аутентификация через OAuth 2.0.
    При первом запуске открывает браузер для авторизации.
    Сохраняет токен в YOUTUBE_CREDENTIALS_FILE.
    """
    try:
        import google.auth.transport.requests
        from google.oauth2.credentials import Credentials
        from google_auth_oauthlib.flow import InstalledAppFlow
        from googleapiclient.discovery import build
    except ImportError:
        raise ImportError(
            "Google API libraries not installed. Run:\n"
            "pip install google-api-python-client google-auth-httplib2 google-auth-oauthlib"
        )

    creds = None
    creds_file = config.YOUTUBE_CREDENTIALS_FILE
    client_secrets = config.YOUTUBE_CLIENT_SECRETS_FILE

    # Загружаем сохранённые credentials
    if os.path.exists(creds_file):
        try:
            creds = Credentials.from_authorized_user_file(creds_file, YOUTUBE_SCOPES)
            logger.info("[Uploader] Loaded existing credentials")
        except Exception as e:
            logger.warning(f"[Uploader] Could not load credentials: {e}")
            creds = None

    # Обновляем или получаем новые
    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            try:
                logger.info("[Uploader] Refreshing access token...")
                creds.refresh(google.auth.transport.requests.Request())
            except Exception as e:
                logger.warning(f"[Uploader] Token refresh failed: {e}")
                creds = None

        if not creds:
            if not os.path.exists(client_secrets):
                raise FileNotFoundError(
                    f"[Uploader] Client secrets file not found: {client_secrets}\n"
                    "Download it from Google Cloud Console:\n"
                    "https://console.cloud.google.com/apis/credentials"
                )

            logger.info("[Uploader] Starting OAuth flow (browser will open)...")
            flow = InstalledAppFlow.from_client_secrets_file(
                client_secrets,
                YOUTUBE_SCOPES,
            )
            creds = flow.run_local_server(
                port=0,
                prompt="consent",
                open_browser=True,
            )
            logger.info("[Uploader] OAuth completed successfully")

        # Сохраняем credentials
        with open(creds_file, "w") as f:
            f.write(creds.to_json())
        logger.info(f"[Uploader] Credentials saved: {creds_file}")

    service = build("youtube", "v3", credentials=creds)
    return service


def upload_video(
    video_path: str,
    title: str,
    description: str,
    tags: list[str],
    thumbnail_path: Optional[str] = None,
    privacy_status: Optional[str] = None,
    category_id: Optional[str] = None,
    language: Optional[str] = None,
) -> dict:
    """
    Загружает видео на YouTube с метаданными и thumbnail.

    Args:
        video_path: путь к видеофайлу
        title: заголовок видео
        description: описание (автоматически добавляется AI disclosure)
        tags: список тегов
        thumbnail_path: путь к thumbnail (опционально)
        privacy_status: private/unlisted/public
        category_id: ID категории YouTube
        language: язык контента

    Returns:
        dict с video_id и url
    """
    try:
        from googleapiclient.errors import HttpError
        from googleapiclient.http import MediaFileUpload
    except ImportError:
        raise ImportError("googleapiclient not installed")

    privacy_status = privacy_status or config.YOUTUBE_PRIVACY_STATUS
    category_id = category_id or config.YOUTUBE_CATEGORY_ID
    language = language or config.YOUTUBE_DEFAULT_LANGUAGE

    if not os.path.exists(video_path):
        raise FileNotFoundError(f"[Uploader] Video file not found: {video_path}")

    file_size_mb = os.path.getsize(video_path) / 1024 / 1024
    logger.info(f"[Uploader] Starting upload: {Path(video_path).name} ({file_size_mb:.1f}MB)")
    logger.info(f"[Uploader] Title: {title}")
    logger.info(f"[Uploader] Privacy: {privacy_status}")

    # Добавляем AI disclosure к описанию
    full_description = description + config.YOUTUBE_AI_DISCLOSURE

    # Метаданные видео
    body = {
        "snippet": {
            "title": title[:100],  # YouTube max 100 chars
            "description": full_description[:5000],  # YouTube max 5000 chars
            "tags": tags[:500],  # YouTube max 500 tags
            "categoryId": category_id,
            "defaultLanguage": language,
            "defaultAudioLanguage": language,
        },
        "status": {
            "privacyStatus": privacy_status,
            "selfDeclaredMadeForKids": False,
            "containsSyntheticMedia": True,  # AI disclosure флаг
        },
    }

    # Подготовка файла для upload
    media = MediaFileUpload(
        video_path,
        mimetype="video/mp4",
        chunksize=CHUNK_SIZE,
        resumable=True,
    )

    service = _get_authenticated_service()

    # Создаём запрос на загрузку
    insert_request = service.videos().insert(
        part=",".join(body.keys()),
        body=body,
        media_body=media,
    )

    # Resumable upload с прогрессом
    video_id = None
    response = None
    error = None
    retry_count = 0
    max_retries = 10

    logger.info("[Uploader] Upload started (resumable)...")

    while response is None:
        try:
            status, response = insert_request.next_chunk()
            if status:
                progress = int(status.progress() * 100)
                logger.info(f"[Uploader] Upload progress: {progress}%")
        except HttpError as e:
            if e.resp.status in [500, 502, 503, 504]:
                # Временные ошибки сервера — повторяем
                error = e
                if retry_count < max_retries:
                    wait = min(2 ** retry_count, 64)
                    logger.warning(f"[Uploader] HTTP {e.resp.status}, retry {retry_count+1}/{max_retries} in {wait}s")
                    time.sleep(wait)
                    retry_count += 1
                else:
                    raise RuntimeError(f"[Uploader] Upload failed after {max_retries} retries: {e}")
            else:
                raise RuntimeError(f"[Uploader] HTTP error during upload: {e}")
        except Exception as e:
            if retry_count < max_retries:
                wait = min(2 ** retry_count, 64)
                logger.warning(f"[Uploader] Error: {e}, retry {retry_count+1}/{max_retries} in {wait}s")
                time.sleep(wait)
                retry_count += 1
            else:
                raise RuntimeError(f"[Uploader] Upload failed: {e}")

    if response:
        video_id = response.get("id")
        logger.info(f"[Uploader] Upload complete! Video ID: {video_id}")
        logger.info(f"[Uploader] URL: https://www.youtube.com/watch?v={video_id}")

    # Загружаем thumbnail
    if thumbnail_path and video_id and os.path.exists(thumbnail_path):
        try:
            logger.info(f"[Uploader] Uploading thumbnail: {thumbnail_path}")
            service.thumbnails().set(
                videoId=video_id,
                media_body=MediaFileUpload(thumbnail_path, mimetype="image/jpeg"),
            ).execute()
            logger.info("[Uploader] Thumbnail uploaded successfully")
        except Exception as e:
            logger.error(f"[Uploader] Thumbnail upload failed: {e}")

    return {
        "video_id": video_id,
        "url": f"https://www.youtube.com/watch?v={video_id}" if video_id else "",
        "title": title,
        "privacy_status": privacy_status,
    }


def update_video_metadata(
    video_id: str,
    title: Optional[str] = None,
    description: Optional[str] = None,
    tags: Optional[list] = None,
) -> bool:
    """Обновляет метаданные уже загруженного видео."""
    try:
        from googleapiclient.errors import HttpError
    except ImportError:
        raise ImportError("googleapiclient not installed")

    service = _get_authenticated_service()

    # Сначала получаем текущие данные
    try:
        current = service.videos().list(
            part="snippet,status",
            id=video_id,
        ).execute()

        if not current.get("items"):
            logger.error(f"[Uploader] Video not found: {video_id}")
            return False

        snippet = current["items"][0]["snippet"]

        if title:
            snippet["title"] = title[:100]
        if description:
            snippet["description"] = description[:5000]
        if tags:
            snippet["tags"] = tags

        service.videos().update(
            part="snippet",
            body={
                "id": video_id,
                "snippet": snippet,
            },
        ).execute()

        logger.info(f"[Uploader] Metadata updated for video: {video_id}")
        return True

    except Exception as e:
        logger.error(f"[Uploader] Failed to update metadata: {e}")
        return False
