# TrueCrime YouTube Farm — Setup Guide

## 1. Системные требования

- Windows 10/11 (x64)
- Python 3.10+
- NVIDIA RTX 4060 Ti 8GB (CUDA 12.x)
- FFmpeg (системная установка)
- ~20GB свободного места (модели + видео)
- RAM: 16GB+ рекомендуется

---

## 2. Установка FFmpeg (Windows)

1. Скачать: https://www.gyan.dev/ffmpeg/builds/ → "ffmpeg-release-essentials.zip"
2. Распаковать в `C:\ffmpeg\`
3. Добавить `C:\ffmpeg\bin` в системный PATH
4. Проверить: `ffmpeg -version`

---

## 3. Установка Python зависимостей

```bash
# Создаём виртуальное окружение
python -m venv venv
venv\Scripts\activate

# Устанавливаем PyTorch с CUDA (СНАЧАЛА!)
pip install torch torchvision torchaudio --index-url https://download.pytorch.org/whl/cu121

# Устанавливаем остальные зависимости
pip install -r requirements.txt
```

---

## 4. Установка Ollama + Llama 3.1

```bash
# Скачать Ollama для Windows: https://ollama.com/download
# После установки:
ollama pull llama3.1:8b

# Запустить сервер (оставить работать в фоне):
ollama serve
```

---

## 5. Настройка Kokoro TTS

```bash
# Kokoro устанавливается через pip
pip install kokoro>=0.9.4

# Модель скачивается автоматически при первом запуске
# Голоса: am_adam (мужской американский) — рекомендуется
```

---

## 6. Получение API ключей

### Pexels API (бесплатно):
1. Зарегистрироваться: https://www.pexels.com/api/
2. Создать приложение → получить API ключ
3. Бесплатный лимит: 200 запросов/час, 20,000/месяц

### YouTube Data API v3:
1. Google Cloud Console: https://console.cloud.google.com/
2. Создать проект → APIs & Services → Enable APIs
3. Включить "YouTube Data API v3"
4. Создать Credentials → OAuth 2.0 Client ID → Desktop App
5. Скачать JSON → сохранить как `client_secrets.json` в корне проекта

---

## 7. Настройка .env

```bash
cp .env.example .env
# Открыть .env и заполнить ключи
```

---

## 8. Фоновая музыка

Скачать 2-5 треков в `assets/bg_music/`:
- Pixabay: https://pixabay.com/music/?genre=ambient
- Искать: "dark ambient", "thriller", "suspense", "mystery"
- Форматы: MP3 или WAV

---

## 9. Запуск

```bash
# Активировать venv
venv\Scripts\activate

# Базовый запуск (без загрузки)
python main.py --topic "The Zodiac Killer"

# С загрузкой на YouTube (private)
python main.py --topic "Ted Bundy" --upload

# С загрузкой как public
python main.py --topic "Al Capone" --upload --privacy public

# Подробный лог
python main.py --topic "BTK Killer" --verbose

# Пропустить субтитры (быстрее)
python main.py --topic "Jack the Ripper" --skip-subtitles

# Возобновить прерванный запуск
python main.py --topic "The Zodiac Killer" --resume
```

---

## 10. Первый запуск YouTube (OAuth)

При первом `--upload` откроется браузер:
1. Войти в Google аккаунт
2. Разрешить доступ к YouTube
3. Токен сохранится в `youtube_credentials.json`
4. Следующие запуски — без браузера

---

## Структура output/

```
output/
├── zodiac_killer_20241201_143022.mp4    # готовое видео
├── zodiac_killer_thumbnail.jpg          # thumbnail 1280x720
├── zodiac_killer_script.txt             # текст скрипта
└── zodiac_killer_metadata.json          # SEO данные
```

---

## Типичное время выполнения (RTX 4060 Ti)

| Этап | Время |
|------|-------|
| Генерация скрипта (Llama 8B) | 2-5 мин |
| TTS Kokoro (10 мин аудио) | 3-8 мин |
| Скачивание клипов (20 шт) | 5-15 мин |
| Субтитры (Whisper medium) | 3-7 мин |
| Монтаж (FFmpeg) | 5-15 мин |
| Загрузка YouTube | 10-30 мин |
| **ИТОГО** | **~30-80 мин** |

---

## Частые проблемы

**"CUDA out of memory"**: Уменьшить WHISPER_MODEL до "small" или "base"

**"Pexels 429"**: Превышен rate limit, подождать 1 час

**"FFmpeg not found"**: Добавить ffmpeg/bin в PATH и перезапустить терминал

**"kokoro ImportError"**: `pip install kokoro>=0.9.4 --upgrade`

**Видео слишком тёмное**: Нормально для True Crime стиля, стоковые клипы приглушаются для атмосферы
