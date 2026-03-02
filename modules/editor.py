"""
modules/editor.py
Видеомонтаж через FFmpeg + MoviePy.
- Нарезает/зацикливает клипы под длину аудио
- Добавляет переходы (fade)
- Микширует фоновую музыку
- Сжигает субтитры в финальное видео
"""

import glob
import logging
import math
import os
import random
import subprocess
import sys
from pathlib import Path
from typing import Optional

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
import config

logger = logging.getLogger(__name__)

# Длительность перехода fade (секунды)
FADE_DURATION = 0.8

# Минимальная длина клипа (сек) — короче обрезаем
MIN_CLIP_DURATION = 3.0


def _run_ffmpeg(args: list[str], desc: str = "") -> subprocess.CompletedProcess:
    """Запускает FFmpeg команду с логированием."""
    cmd = ["ffmpeg", "-y"] + args
    logger.debug(f"[Editor] FFmpeg: {' '.join(cmd[:10])}...")
    result = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if result.returncode != 0:
        logger.error(f"[Editor] FFmpeg error ({desc}):\n{result.stderr[-2000:]}")
        raise RuntimeError(f"FFmpeg failed ({desc}): return code {result.returncode}")
    return result


def get_video_duration(video_path: str) -> float:
    """Получает длительность видео через ffprobe."""
    result = subprocess.run(
        [
            "ffprobe", "-v", "quiet",
            "-print_format", "json",
            "-show_streams",
            video_path,
        ],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    if result.returncode != 0:
        raise RuntimeError(f"ffprobe failed for {video_path}")

    import json
    data = json.loads(result.stdout)
    for stream in data.get("streams", []):
        if stream.get("codec_type") == "video":
            duration = stream.get("duration")
            if duration:
                return float(duration)
    raise RuntimeError(f"Could not determine duration for {video_path}")


def get_audio_duration(audio_path: str) -> float:
    """Получает длительность аудио через ffprobe."""
    result = subprocess.run(
        [
            "ffprobe", "-v", "quiet",
            "-print_format", "json",
            "-show_streams",
            audio_path,
        ],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    if result.returncode != 0:
        raise RuntimeError(f"ffprobe failed for {audio_path}")

    import json
    data = json.loads(result.stdout)
    for stream in data.get("streams", []):
        if stream.get("codec_type") == "audio":
            duration = stream.get("duration")
            if duration:
                return float(duration)
    raise RuntimeError(f"Could not determine audio duration for {audio_path}")


def prepare_clip(
    clip_path: str,
    target_duration: float,
    output_path: str,
    resolution: tuple = (1920, 1080),
    fps: int = 30,
) -> str:
    """
    Подготавливает клип: обрезает до target_duration или зацикливает если короткий.
    Масштабирует до нужного разрешения с crop.

    Returns:
        Путь к подготовленному клипу
    """
    try:
        clip_dur = get_video_duration(clip_path)
    except Exception as e:
        logger.warning(f"[Editor] Cannot get duration for {clip_path}: {e}")
        clip_dur = 0

    w, h = resolution

    # Фильтр масштабирования с сохранением aspect ratio + crop
    scale_filter = (
        f"scale={w}:{h}:force_original_aspect_ratio=increase,"
        f"crop={w}:{h},"
        f"fps={fps},"
        f"format=yuv420p"
    )

    if clip_dur <= 0:
        # Не можем определить длину — берём первые target_duration секунд
        _run_ffmpeg([
            "-i", clip_path,
            "-t", str(target_duration),
            "-vf", scale_filter,
            "-an",
            "-c:v", config.VIDEO_CODEC,
            "-b:v", config.VIDEO_BITRATE,
            "-preset", "fast",
            output_path,
        ], f"prepare_clip_unknown_dur")
        return output_path

    if clip_dur >= target_duration:
        # Обрезаем — берём случайный момент из середины клипа
        max_start = clip_dur - target_duration
        start = random.uniform(0, max_start * 0.7)  # не с самого конца
        _run_ffmpeg([
            "-ss", str(start),
            "-i", clip_path,
            "-t", str(target_duration),
            "-vf", scale_filter,
            "-an",
            "-c:v", config.VIDEO_CODEC,
            "-b:v", config.VIDEO_BITRATE,
            "-preset", "fast",
            output_path,
        ], "prepare_clip_trim")
    else:
        # Зацикливаем: нужное количество повторений
        loops = math.ceil(target_duration / clip_dur) + 1
        _run_ffmpeg([
            "-stream_loop", str(loops),
            "-i", clip_path,
            "-t", str(target_duration),
            "-vf", scale_filter,
            "-an",
            "-c:v", config.VIDEO_CODEC,
            "-b:v", config.VIDEO_BITRATE,
            "-preset", "fast",
            output_path,
        ], "prepare_clip_loop")

    return output_path


def add_fade_to_clip(clip_path: str, output_path: str, duration: float) -> str:
    """Добавляет fade-in и fade-out к клипу."""
    fade_d = min(FADE_DURATION, duration / 3)
    fade_out_start = max(0, duration - fade_d)

    _run_ffmpeg([
        "-i", clip_path,
        "-vf", (
            f"fade=t=in:st=0:d={fade_d},"
            f"fade=t=out:st={fade_out_start:.3f}:d={fade_d}"
        ),
        "-c:v", config.VIDEO_CODEC,
        "-b:v", config.VIDEO_BITRATE,
        "-preset", "fast",
        "-an",
        output_path,
    ], "add_fade")
    return output_path


def concatenate_clips(clip_paths: list[str], output_path: str) -> str:
    """
    Конкатенирует подготовленные видеоклипы в один файл через filter_complex.
    Использует concat demuxer (быстрее) для одинаковых параметров.
    """
    if len(clip_paths) == 1:
        import shutil
        shutil.copy2(clip_paths[0], output_path)
        return output_path

    # Создаём файл-список для concat demuxer
    list_path = str(Path(output_path).parent / "concat_list.txt")
    with open(list_path, "w", encoding="utf-8") as f:
        for clip in clip_paths:
            # Экранируем пути для FFmpeg
            safe_path = clip.replace("\\", "/").replace("'", "\\'")
            f.write(f"file '{safe_path}'\n")

    _run_ffmpeg([
        "-f", "concat",
        "-safe", "0",
        "-i", list_path,
        "-c:v", config.VIDEO_CODEC,
        "-b:v", config.VIDEO_BITRATE,
        "-preset", "fast",
        "-an",
        output_path,
    ], "concatenate_clips")

    # Удаляем временный список
    try:
        os.remove(list_path)
    except Exception:
        pass

    return output_path


def mix_background_music(
    voice_audio: str,
    bg_music_dir: str,
    output_path: str,
    bg_volume: float = None,
) -> str:
    """
    Микширует голос с фоновой музыкой.
    Фоновая музыка зациклена на всю длину голоса и приглушена.

    Returns:
        Путь к смешанному аудио
    """
    bg_volume = bg_volume if bg_volume is not None else config.BG_MUSIC_VOLUME

    # Ищем музыкальные файлы
    music_files = []
    for ext in ("*.mp3", "*.wav", "*.ogg", "*.flac", "*.m4a"):
        music_files.extend(glob.glob(str(Path(bg_music_dir) / ext)))

    if not music_files:
        logger.warning("[Editor] No background music found, using voice only")
        import shutil
        shutil.copy2(voice_audio, output_path)
        return output_path

    music_file = random.choice(music_files)
    logger.info(f"[Editor] Using background music: {Path(music_file).name} (volume={bg_volume})")

    try:
        voice_dur = get_audio_duration(voice_audio)
    except Exception:
        voice_dur = 600  # fallback 10 минут

    # Микшируем: voice полная громкость + music приглушена
    # amerge + pan для суммирования в mono, затем конвертируем в stereo
    filter_complex = (
        f"[1:a]volume={bg_volume},aloop=loop=-1:size=2e+09[bg];"
        f"[0:a][bg]amix=inputs=2:duration=first:dropout_transition=2[out]"
    )

    _run_ffmpeg([
        "-i", voice_audio,
        "-stream_loop", "-1",
        "-i", music_file,
        "-filter_complex", filter_complex,
        "-map", "[out]",
        "-c:a", config.AUDIO_CODEC,
        "-b:a", config.AUDIO_BITRATE,
        "-t", str(voice_dur),
        output_path,
    ], "mix_bg_music")

    return output_path


def combine_video_audio(
    video_path: str,
    audio_path: str,
    output_path: str,
) -> str:
    """Объединяет видео (без звука) и аудиодорожку."""
    _run_ffmpeg([
        "-i", video_path,
        "-i", audio_path,
        "-c:v", "copy",
        "-c:a", config.AUDIO_CODEC,
        "-b:a", config.AUDIO_BITRATE,
        "-shortest",
        output_path,
    ], "combine_video_audio")
    return output_path


def burn_subtitles(
    video_path: str,
    subtitle_path: str,
    output_path: str,
) -> str:
    """
    Сжигает субтитры (SRT) в видео.
    Стиль: белый жирный текст, чёрная обводка, центр-низ.
    """
    if not os.path.exists(subtitle_path):
        logger.warning(f"[Editor] Subtitles file not found: {subtitle_path}")
        import shutil
        shutil.copy2(video_path, output_path)
        return output_path

    # Экранируем путь к SRT для FFmpeg subtitles filter
    safe_srt = subtitle_path.replace("\\", "/").replace(":", "\\:")

    subtitle_style = (
        "FontName=Arial,"
        "FontSize=24,"
        "PrimaryColour=&H00FFFFFF,"   # белый текст
        "OutlineColour=&H00000000,"   # чёрная обводка
        "BackColour=&H80000000,"      # полупрозрачный фон
        "Bold=1,"
        "Outline=3,"
        "Shadow=2,"
        "Alignment=2,"                # центр-низ
        "MarginV=40"
    )

    _run_ffmpeg([
        "-i", video_path,
        "-vf", f"subtitles='{safe_srt}':force_style='{subtitle_style}'",
        "-c:v", config.VIDEO_CODEC,
        "-b:v", config.VIDEO_BITRATE,
        "-preset", "fast",
        "-c:a", "copy",
        output_path,
    ], "burn_subtitles")

    return output_path


def assemble_video(
    clip_paths: list[str],
    voice_audio: str,
    output_path: str,
    temp_dir: str,
    subtitle_path: Optional[str] = None,
    bg_music_dir: Optional[str] = None,
    resolution: tuple = None,
    fps: int = None,
) -> str:
    """
    Полный пайплайн монтажа:
    1. Определяет длину аудио
    2. Распределяет клипы равномерно
    3. Подготавливает каждый клип (обрезка/зацикливание + масштаб)
    4. Добавляет fade transitions
    5. Конкатенирует клипы
    6. Микширует фоновую музыку
    7. Объединяет видео + аудио
    8. Сжигает субтитры (если есть)

    Returns:
        Путь к финальному видеофайлу
    """
    resolution = resolution or config.VIDEO_RESOLUTION
    fps = fps or config.VIDEO_FPS
    temp = Path(temp_dir)
    bg_dir = bg_music_dir or str(config.BG_MUSIC_DIR)

    # ── 1. Длина аудио ──────────────────────────────────────
    logger.info("[Editor] Step 1: Getting audio duration")
    try:
        audio_duration = get_audio_duration(voice_audio)
    except Exception as e:
        logger.error(f"[Editor] Cannot get audio duration: {e}")
        raise
    logger.info(f"[Editor] Audio duration: {audio_duration:.1f}s ({audio_duration/60:.1f} min)")

    # ── 2. Распределяем клипы ────────────────────────────────
    logger.info(f"[Editor] Step 2: Distributing {len(clip_paths)} clips")
    n_clips = len(clip_paths)
    if n_clips == 0:
        raise RuntimeError("[Editor] No clips to assemble")

    clip_duration = audio_duration / n_clips
    clip_duration = max(clip_duration, MIN_CLIP_DURATION)
    logger.info(f"[Editor] Each clip: {clip_duration:.1f}s")

    # Перемешиваем клипы для разнообразия
    clips_shuffled = list(clip_paths)
    random.shuffle(clips_shuffled)

    # ── 3. Подготовка клипов ─────────────────────────────────
    logger.info("[Editor] Step 3: Preparing clips")
    prepared_clips: list[str] = []

    for i, clip in enumerate(clips_shuffled):
        prepared_path = str(temp / f"prepared_{i:03d}.mp4")
        faded_path = str(temp / f"faded_{i:03d}.mp4")

        try:
            logger.info(f"[Editor] Preparing clip {i+1}/{n_clips}: {Path(clip).name}")
            prepare_clip(clip, clip_duration, prepared_path, resolution, fps)
            add_fade_to_clip(prepared_path, faded_path, clip_duration)
            prepared_clips.append(faded_path)

            # Удаляем промежуточный файл
            try:
                os.remove(prepared_path)
            except Exception:
                pass

        except Exception as e:
            logger.error(f"[Editor] Failed to prepare clip {clip}: {e}")
            # Пропускаем проблемный клип
            continue

    if len(prepared_clips) < 2:
        raise RuntimeError(f"[Editor] Too few clips prepared: {len(prepared_clips)}")

    # ── 4. Конкатенация ──────────────────────────────────────
    logger.info(f"[Editor] Step 4: Concatenating {len(prepared_clips)} clips")
    raw_video = str(temp / "raw_video.mp4")
    concatenate_clips(prepared_clips, raw_video)

    # Удаляем подготовленные клипы
    for cp in prepared_clips:
        try:
            os.remove(cp)
        except Exception:
            pass

    # ── 5. Фоновая музыка ────────────────────────────────────
    logger.info("[Editor] Step 5: Mixing background music")
    mixed_audio = str(temp / "mixed_audio.aac")
    mix_background_music(voice_audio, bg_dir, mixed_audio)

    # ── 6. Объединение видео + аудио ─────────────────────────
    logger.info("[Editor] Step 6: Combining video + audio")
    combined = str(temp / "combined.mp4")
    combine_video_audio(raw_video, mixed_audio, combined)

    try:
        os.remove(raw_video)
        os.remove(mixed_audio)
    except Exception:
        pass

    # ── 7. Субтитры ──────────────────────────────────────────
    if subtitle_path and os.path.exists(subtitle_path):
        logger.info("[Editor] Step 7: Burning subtitles")
        final = output_path
        burn_subtitles(combined, subtitle_path, final)
        try:
            os.remove(combined)
        except Exception:
            pass
    else:
        logger.info("[Editor] Step 7: No subtitles, copying combined")
        import shutil
        shutil.move(combined, output_path)

    logger.info(f"[Editor] Final video: {output_path}")
    return output_path
