"""
config.py — централизованные настройки и переменные окружения.
Загружает .env файл автоматически.
"""

import os
from pathlib import Path
from dotenv import load_dotenv

# Загружаем .env из корня проекта
BASE_DIR = Path(__file__).parent
load_dotenv(BASE_DIR / ".env")

# ─────────────────────────────────────────────
# API KEYS
# ─────────────────────────────────────────────
PEXELS_API_KEY: str = os.getenv("PEXELS_API_KEY", "")
YOUTUBE_CLIENT_SECRETS_FILE: str = os.getenv(
    "YOUTUBE_CLIENT_SECRETS_FILE",
    str(BASE_DIR / "client_secrets.json"),
)
YOUTUBE_CREDENTIALS_FILE: str = os.getenv(
    "YOUTUBE_CREDENTIALS_FILE",
    str(BASE_DIR / "youtube_credentials.json"),
)

# ─────────────────────────────────────────────
# LLM (Ollama / OpenAI-compatible)
# ─────────────────────────────────────────────
LLM_BASE_URL: str = os.getenv("LLM_BASE_URL", "http://localhost:11434/v1")
LLM_API_KEY: str = os.getenv("LLM_API_KEY", "ollama")
LLM_MODEL: str = os.getenv("LLM_MODEL", "llama3.1:8b")
LLM_TEMPERATURE: float = float(os.getenv("LLM_TEMPERATURE", "0.7"))
LLM_MAX_TOKENS: int = int(os.getenv("LLM_MAX_TOKENS", "4096"))

# ─────────────────────────────────────────────
# TTS — Kokoro
# ─────────────────────────────────────────────
# Голоса Kokoro: am_adam, am_michael, af_sarah, af_nicole и др.
TTS_VOICE: str = os.getenv("TTS_VOICE", "am_adam")   # американский мужской
TTS_SPEED: float = float(os.getenv("TTS_SPEED", "0.95"))  # чуть медленнее для драмы
TTS_DEVICE: str = os.getenv("TTS_DEVICE", "cuda")         # cuda / cpu

# ─────────────────────────────────────────────
# Whisper
# ─────────────────────────────────────────────
WHISPER_MODEL: str = os.getenv("WHISPER_MODEL", "medium")  # tiny/base/small/medium/large
WHISPER_DEVICE: str = os.getenv("WHISPER_DEVICE", "cuda")

# ─────────────────────────────────────────────
# Видео / монтаж
# ─────────────────────────────────────────────
VIDEO_RESOLUTION: tuple = (1920, 1080)
VIDEO_FPS: int = 30
VIDEO_CODEC: str = "libx264"
AUDIO_CODEC: str = "aac"
VIDEO_BITRATE: str = "6000k"
AUDIO_BITRATE: str = "192k"

PEXELS_PER_PAGE: int = 5        # клипов за один запрос
PEXELS_TOTAL_CLIPS: int = 20    # всего клипов для монтажа
PEXELS_VIDEO_MIN_WIDTH: int = 1920
PEXELS_ORIENTATION: str = "landscape"

# Громкость фоновой музыки (0.0 – 1.0)
BG_MUSIC_VOLUME: float = float(os.getenv("BG_MUSIC_VOLUME", "0.07"))

# ─────────────────────────────────────────────
# Thumbnail
# ─────────────────────────────────────────────
THUMBNAIL_WIDTH: int = 1280
THUMBNAIL_HEIGHT: int = 720

# ─────────────────────────────────────────────
# Пути
# ─────────────────────────────────────────────
ASSETS_DIR: Path = BASE_DIR / "assets"
BG_MUSIC_DIR: Path = ASSETS_DIR / "bg_music"
TEMP_DIR: Path = BASE_DIR / "temp"
OUTPUT_DIR: Path = BASE_DIR / "output"
FONTS_DIR: Path = ASSETS_DIR / "fonts"

# Создаём директории при импорте
for _d in (TEMP_DIR, OUTPUT_DIR, BG_MUSIC_DIR, FONTS_DIR):
    _d.mkdir(parents=True, exist_ok=True)

# ─────────────────────────────────────────────
# Контент-фильтр
# ─────────────────────────────────────────────
# Слова, которые нужно запикать в аудио (заменяем на [BLEEP])
BLEEP_WORDS: list = [
    "fuck", "fucking", "fucker",
    "shit", "bullshit",
    "bitch",
    "asshole", "ass",
    "damn", "goddamn",
    "cunt",
    "bastard",
    "motherfucker",
    "nigger", "nigga",
    "faggot",
    "retard",
    "whore",
    "piss",
    "cock", "dick",
    "pussy",
]

# Темы/ключевые слова о детях — LLM получит инструкцию избегать
AVOID_TOPICS: list = [
    "children victim",
    "child victim",
    "minor victim",
    "underage victim",
    "kid victim",
    "infant",
    "toddler",
    "abuse of children",
    "child abuse details",
    "sexual abuse of minor",
]

# ─────────────────────────────────────────────
# YouTube
# ─────────────────────────────────────────────
YOUTUBE_CATEGORY_ID: str = "27"   # Education
YOUTUBE_DEFAULT_LANGUAGE: str = "en"
YOUTUBE_PRIVACY_STATUS: str = os.getenv("YOUTUBE_PRIVACY_STATUS", "private")  # private/unlisted/public
YOUTUBE_AI_DISCLOSURE: str = (
    "\n\n⚠️ AI Disclosure: This video was created with the assistance of artificial intelligence "
    "tools, including AI-generated voiceover and script assistance. All factual information "
    "is based on publicly available sources. This content is for educational and entertainment "
    "purposes only.\n\n"
    "Sources: Public court records, FBI archives, and investigative journalism.\n"
)
