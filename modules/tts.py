"""
modules/tts.py
Синтез речи через Kokoro-82M (локально, CUDA).
Поддерживает длинные тексты — автоматически разбивает на чанки.
Генерирует BLEEP-звук для замены нежелательных слов.
"""

import logging
import math
import os
import re
import struct
import sys
import tempfile
import wave
from pathlib import Path
from typing import Optional

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
import config

logger = logging.getLogger(__name__)

# Максимум символов за один вызов Kokoro (безопасный предел)
CHUNK_MAX_CHARS = 500
SAMPLE_RATE = 24000  # Kokoro генерирует 24kHz


def _load_kokoro():
    """Ленивая загрузка Kokoro (чтобы не грузить при импорте)."""
    try:
        from kokoro import KPipeline
        return KPipeline
    except ImportError:
        logger.error("[TTS] kokoro package not installed. Run: pip install kokoro>=0.9.4")
        raise


def _generate_bleep(duration_sec: float = 0.5, sample_rate: int = SAMPLE_RATE) -> np.ndarray:
    """Генерирует синусоидальный BLEEP-тон (1000 Hz)."""
    freq = 1000.0
    t = np.linspace(0, duration_sec, int(sample_rate * duration_sec), endpoint=False)
    # Синус с быстрым fade-in/out
    wave_data = np.sin(2 * np.pi * freq * t)
    fade_samples = int(sample_rate * 0.02)  # 20ms fade
    fade = np.linspace(0, 1, fade_samples)
    wave_data[:fade_samples] *= fade
    wave_data[-fade_samples:] *= fade[::-1]
    return (wave_data * 0.6).astype(np.float32)


def _split_text_into_chunks(text: str, max_chars: int = CHUNK_MAX_CHARS) -> list[str]:
    """
    Разбивает длинный текст на чанки по предложениям.
    Старается не разрывать предложения.
    """
    # Разбиваем по предложениям
    sentences = re.split(r'(?<=[.!?])\s+', text.strip())
    chunks = []
    current = ""

    for sentence in sentences:
        if len(sentence) > max_chars:
            # Длинное предложение — режем по запятым/словам
            if current:
                chunks.append(current.strip())
                current = ""
            # Режем по словам
            words = sentence.split()
            sub = ""
            for word in words:
                if len(sub) + len(word) + 1 > max_chars:
                    if sub:
                        chunks.append(sub.strip())
                    sub = word
                else:
                    sub = f"{sub} {word}" if sub else word
            if sub:
                chunks.append(sub.strip())
        elif len(current) + len(sentence) + 1 > max_chars:
            if current:
                chunks.append(current.strip())
            current = sentence
        else:
            current = f"{current} {sentence}" if current else sentence

    if current:
        chunks.append(current.strip())

    return [c for c in chunks if c]


def _replace_bleep_placeholders(
    audio_chunks: list[tuple[str, np.ndarray]],
    sample_rate: int,
) -> list[np.ndarray]:
    """
    audio_chunks: список (text, audio_array).
    Заменяет [BLEEP] чанки на синус-тон.
    """
    result = []
    for text, audio in audio_chunks:
        if text.strip() == "[BLEEP]":
            # Длина bleep ~= длина слова в речи (0.3 сек)
            result.append(_generate_bleep(0.35, sample_rate))
        else:
            result.append(audio)
    return result


def _save_wav(audio: np.ndarray, path: str, sample_rate: int = SAMPLE_RATE) -> None:
    """Сохраняет numpy float32 array как WAV файл."""
    # Нормализуем и конвертируем в int16
    audio_normalized = np.clip(audio, -1.0, 1.0)
    audio_int16 = (audio_normalized * 32767).astype(np.int16)

    with wave.open(path, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)  # 16-bit
        wf.setframerate(sample_rate)
        wf.writeframes(audio_int16.tobytes())


def synthesize_speech(
    text: str,
    output_path: str,
    voice: Optional[str] = None,
    speed: Optional[float] = None,
    device: Optional[str] = None,
) -> str:
    """
    Синтезирует текст в аудио через Kokoro TTS.

    Args:
        text: текст для синтеза (может содержать [BLEEP])
        output_path: путь для сохранения WAV файла
        voice: голос Kokoro (по умолчанию из config)
        speed: скорость речи (по умолчанию из config)
        device: устройство cuda/cpu (по умолчанию из config)

    Returns:
        Путь к сохранённому WAV файлу
    """
    voice = voice or config.TTS_VOICE
    speed = speed or config.TTS_SPEED
    device = device or config.TTS_DEVICE

    logger.info(f"[TTS] Starting synthesis | voice={voice} | speed={speed} | device={device}")
    logger.info(f"[TTS] Text length: {len(text)} chars")

    KPipeline = _load_kokoro()

    # Инициализация pipeline
    # lang_code: 'a' = American English
    try:
        pipeline = KPipeline(lang_code="a", device=device)
        logger.info(f"[TTS] Kokoro pipeline loaded on {device}")
    except Exception as e:
        if device == "cuda":
            logger.warning(f"[TTS] CUDA failed ({e}), falling back to CPU")
            pipeline = KPipeline(lang_code="a", device="cpu")
        else:
            raise

    # Разбиваем текст на чанки (учитываем [BLEEP] маркеры)
    # Сначала разделяем по [BLEEP]
    parts = re.split(r'(\[BLEEP\])', text)
    all_chunks: list[str] = []
    for part in parts:
        if part == "[BLEEP]":
            all_chunks.append("[BLEEP]")
        elif part.strip():
            all_chunks.extend(_split_text_into_chunks(part))

    logger.info(f"[TTS] Processing {len(all_chunks)} chunks")

    all_audio: list[np.ndarray] = []
    silence_short = np.zeros(int(SAMPLE_RATE * 0.05), dtype=np.float32)  # 50ms тишина
    silence_long = np.zeros(int(SAMPLE_RATE * 0.3), dtype=np.float32)    # 300ms пауза

    for i, chunk in enumerate(all_chunks):
        if not chunk.strip():
            continue

        if chunk == "[BLEEP]":
            logger.debug(f"[TTS] Chunk {i+1}: BLEEP")
            all_audio.append(_generate_bleep(0.35))
            all_audio.append(silence_short)
            continue

        logger.debug(f"[TTS] Chunk {i+1}/{len(all_chunks)}: {chunk[:60]}...")

        try:
            # Kokoro возвращает generator (graphemes, phonemes, audio)
            chunk_audio_parts = []
            for _, _, audio_tensor in pipeline(chunk, voice=voice, speed=speed):
                if audio_tensor is not None:
                    arr = audio_tensor.numpy() if hasattr(audio_tensor, "numpy") else np.array(audio_tensor)
                    chunk_audio_parts.append(arr.flatten().astype(np.float32))

            if chunk_audio_parts:
                chunk_audio = np.concatenate(chunk_audio_parts)
                all_audio.append(chunk_audio)

            # Добавляем паузу между предложениями
            if chunk.rstrip().endswith((".", "!", "?")):
                all_audio.append(silence_long)
            else:
                all_audio.append(silence_short)

        except Exception as e:
            logger.error(f"[TTS] Error on chunk {i+1}: {e}")
            # Продолжаем со следующим чанком
            all_audio.append(np.zeros(int(SAMPLE_RATE * 0.5), dtype=np.float32))

    if not all_audio:
        raise RuntimeError("[TTS] No audio generated")

    # Объединяем всё аудио
    final_audio = np.concatenate(all_audio)
    duration = len(final_audio) / SAMPLE_RATE
    logger.info(f"[TTS] Total audio duration: {duration:.1f}s ({duration/60:.1f} min)")

    # Сохраняем
    _save_wav(final_audio, output_path, SAMPLE_RATE)
    logger.info(f"[TTS] Saved to: {output_path}")

    return output_path


def get_audio_duration(wav_path: str) -> float:
    """Возвращает длительность WAV файла в секундах."""
    with wave.open(wav_path, "rb") as wf:
        frames = wf.getnframes()
        rate = wf.getframerate()
        return frames / float(rate)


def synthesize_with_timestamps(
    sections: dict[str, str],
    output_dir: str,
    voice: Optional[str] = None,
    speed: Optional[float] = None,
) -> dict[str, dict]:
    """
    Синтезирует каждую секцию скрипта отдельно.
    Полезно для синхронизации видео по секциям.

    Returns:
        {section_name: {"path": str, "duration": float}}
    """
    results = {}
    for section_name, text in sections.items():
        if not text.strip():
            continue
        out_path = str(Path(output_dir) / f"section_{section_name}.wav")
        try:
            synthesize_speech(text, out_path, voice=voice, speed=speed)
            duration = get_audio_duration(out_path)
            results[section_name] = {"path": out_path, "duration": duration}
            logger.info(f"[TTS] Section '{section_name}': {duration:.1f}s")
        except Exception as e:
            logger.error(f"[TTS] Failed section '{section_name}': {e}")
    return results
