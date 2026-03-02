"""
modules/subtitles.py
Генерация субтитров через OpenAI Whisper (локально, CUDA).
Транскрибирует аудио и сохраняет в формате SRT.
"""

import logging
import math
import os
import sys
import textwrap
from pathlib import Path
from typing import Optional

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
import config

logger = logging.getLogger(__name__)

# Максимальная длина строки субтитра (символов)
MAX_LINE_LENGTH = 42
# Максимальная длительность одного субтитра (секунды)
MAX_SUBTITLE_DURATION = 5.0


def _format_timestamp(seconds: float) -> str:
    """Форматирует секунды в формат SRT: HH:MM:SS,mmm"""
    hours = int(seconds // 3600)
    minutes = int((seconds % 3600) // 60)
    secs = int(seconds % 60)
    millis = int((seconds % 1) * 1000)
    return f"{hours:02d}:{minutes:02d}:{secs:02d},{millis:03d}"


def _split_segment_text(text: str, max_length: int = MAX_LINE_LENGTH) -> list[str]:
    """
    Разбивает длинный текст субтитра на строки.
    Старается делить по словам, максимум 2 строки.
    """
    text = text.strip()
    if len(text) <= max_length:
        return [text]

    # Пробуем разбить на 2 строки по середине
    words = text.split()
    mid = len(words) // 2

    line1 = " ".join(words[:mid])
    line2 = " ".join(words[mid:])

    # Если строки слишком длинные — обрезаем
    if len(line1) > max_length:
        line1 = line1[:max_length - 3] + "..."
    if len(line2) > max_length:
        line2 = line2[:max_length - 3] + "..."

    return [line1, line2]


def _segments_to_srt(segments: list[dict]) -> str:
    """
    Конвертирует сегменты Whisper в формат SRT.
    Разбивает длинные сегменты на более короткие.
    """
    srt_blocks = []
    idx = 1

    for segment in segments:
        start = segment.get("start", 0.0)
        end = segment.get("end", start + 1.0)
        text = segment.get("text", "").strip()

        if not text:
            continue

        # Ограничиваем длительность субтитра
        duration = end - start
        if duration > MAX_SUBTITLE_DURATION:
            # Разбиваем на подсегменты
            words = text.split()
            if len(words) > 1:
                sub_dur = duration / math.ceil(duration / MAX_SUBTITLE_DURATION)
                sub_count = math.ceil(duration / sub_dur)
                words_per_sub = max(1, len(words) // sub_count)

                for si in range(sub_count):
                    sub_start = start + si * sub_dur
                    sub_end = min(end, sub_start + sub_dur)
                    word_start = si * words_per_sub
                    word_end = min(len(words), word_start + words_per_sub)
                    sub_text = " ".join(words[word_start:word_end])

                    if not sub_text:
                        continue

                    lines = _split_segment_text(sub_text)
                    srt_blocks.append(
                        f"{idx}\n"
                        f"{_format_timestamp(sub_start)} --> {_format_timestamp(sub_end)}\n"
                        f"{chr(10).join(lines)}\n"
                    )
                    idx += 1
                continue

        lines = _split_segment_text(text)
        srt_blocks.append(
            f"{idx}\n"
            f"{_format_timestamp(start)} --> {_format_timestamp(end)}\n"
            f"{chr(10).join(lines)}\n"
        )
        idx += 1

    return "\n".join(srt_blocks)


def transcribe_audio(
    audio_path: str,
    output_srt: str,
    model_name: Optional[str] = None,
    device: Optional[str] = None,
    language: str = "en",
) -> str:
    """
    Транскрибирует аудио через Whisper и сохраняет как SRT.

    Args:
        audio_path: путь к аудиофайлу (WAV/MP3/etc)
        output_srt: путь для сохранения SRT файла
        model_name: модель Whisper (tiny/base/small/medium/large)
        device: cuda / cpu
        language: язык транскрипции

    Returns:
        Путь к SRT файлу
    """
    model_name = model_name or config.WHISPER_MODEL
    device = device or config.WHISPER_DEVICE

    logger.info(f"[Subtitles] Loading Whisper model: {model_name} on {device}")

    try:
        import whisper
    except ImportError:
        logger.error("[Subtitles] whisper not installed. Run: pip install openai-whisper")
        raise

    # Загрузка модели
    try:
        model = whisper.load_model(model_name, device=device)
        logger.info(f"[Subtitles] Whisper model loaded: {model_name}")
    except Exception as e:
        if device == "cuda":
            logger.warning(f"[Subtitles] CUDA failed ({e}), falling back to CPU")
            model = whisper.load_model(model_name, device="cpu")
        else:
            raise

    # Транскрипция
    logger.info(f"[Subtitles] Transcribing: {audio_path}")
    try:
        result = model.transcribe(
            audio_path,
            language=language,
            task="transcribe",
            verbose=False,
            word_timestamps=False,
            # Параметры для лучшего качества
            temperature=0.0,          # детерминированный режим
            compression_ratio_threshold=2.4,
            logprob_threshold=-1.0,
            no_speech_threshold=0.6,
            condition_on_previous_text=True,
        )
    except Exception as e:
        logger.error(f"[Subtitles] Transcription failed: {e}")
        raise

    segments = result.get("segments", [])
    logger.info(f"[Subtitles] Got {len(segments)} segments")

    if not segments:
        logger.warning("[Subtitles] No segments transcribed")
        # Создаём пустой SRT
        with open(output_srt, "w", encoding="utf-8") as f:
            f.write("")
        return output_srt

    # Конвертируем в SRT
    srt_content = _segments_to_srt(segments)

    with open(output_srt, "w", encoding="utf-8") as f:
        f.write(srt_content)

    # Статистика
    word_count = sum(len(s.get("text", "").split()) for s in segments)
    logger.info(f"[Subtitles] Saved {len(segments)} subtitles ({word_count} words) to: {output_srt}")

    return output_srt


def generate_srt_from_text(
    text: str,
    total_duration: float,
    output_srt: str,
    words_per_second: float = 2.8,
) -> str:
    """
    Генерирует приблизительный SRT без транскрипции (fallback).
    Распределяет текст равномерно по времени.

    Args:
        text: полный текст скрипта
        total_duration: длина аудио в секундах
        output_srt: путь для сохранения
        words_per_second: средняя скорость речи
    """
    logger.info(f"[Subtitles] Generating approximate SRT from text ({total_duration:.0f}s)")

    sentences = []
    import re
    raw_sentences = re.split(r'(?<=[.!?])\s+', text.strip())

    for sent in raw_sentences:
        sent = sent.strip()
        if sent:
            sentences.append(sent)

    if not sentences:
        with open(output_srt, "w", encoding="utf-8") as f:
            f.write("")
        return output_srt

    # Рассчитываем время каждого предложения
    total_words = sum(len(s.split()) for s in sentences)
    srt_blocks = []
    current_time = 0.0
    idx = 1

    for sentence in sentences:
        word_count = len(sentence.split())
        duration = (word_count / total_words) * total_duration
        duration = min(duration, MAX_SUBTITLE_DURATION * 3)

        end_time = min(current_time + duration, total_duration)

        # Разбиваем на чанки по MAX_SUBTITLE_DURATION
        remaining = sentence
        chunk_start = current_time
        chunk_dur = duration / max(1, math.ceil(duration / MAX_SUBTITLE_DURATION))

        while remaining and chunk_start < end_time:
            words = remaining.split()
            chunk_words = max(1, int(len(words) * chunk_dur / duration))
            chunk_text = " ".join(words[:chunk_words])
            remaining = " ".join(words[chunk_words:])

            chunk_end = min(chunk_start + chunk_dur, end_time)
            lines = _split_segment_text(chunk_text)

            srt_blocks.append(
                f"{idx}\n"
                f"{_format_timestamp(chunk_start)} --> {_format_timestamp(chunk_end)}\n"
                f"{chr(10).join(lines)}\n"
            )
            idx += 1
            chunk_start = chunk_end

        current_time = end_time

    srt_content = "\n".join(srt_blocks)
    with open(output_srt, "w", encoding="utf-8") as f:
        f.write(srt_content)

    logger.info(f"[Subtitles] Approximate SRT saved: {output_srt} ({idx-1} entries)")
    return output_srt
