"""
main.py — оркестратор пайплайна TrueCrime YouTube Farm.

Запуск:
    python main.py --topic "The Zodiac Killer"
    python main.py --topic "Ted Bundy" --upload
    python main.py --topic "Jack the Ripper" --upload --privacy public
    python main.py --topic "Al Capone" --skip-tts --skip-video   # только скрипт
"""

import argparse
import json
import logging
import os
import re
import shutil
import sys
import time
from datetime import datetime
from pathlib import Path

# ─── Настройка логирования ────────────────────────────────────────────────────
def setup_logging(verbose: bool = False) -> logging.Logger:
    level = logging.DEBUG if verbose else logging.INFO
    fmt = "[%(asctime)s] %(levelname)-8s %(message)s"
    datefmt = "%H:%M:%S"

    # Консоль
    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setLevel(level)
    console_handler.setFormatter(logging.Formatter(fmt, datefmt))

    # Файл
    log_dir = Path(__file__).parent / "logs"
    log_dir.mkdir(exist_ok=True)
    log_file = log_dir / f"run_{datetime.now().strftime('%Y%m%d_%H%M%S')}.log"
    file_handler = logging.FileHandler(log_file, encoding="utf-8")
    file_handler.setLevel(logging.DEBUG)
    file_handler.setFormatter(logging.Formatter(fmt, datefmt))

    root_logger = logging.getLogger()
    root_logger.setLevel(logging.DEBUG)
    root_logger.addHandler(console_handler)
    root_logger.addHandler(file_handler)

    return logging.getLogger("main"), log_file


logger = None  # инициализируется в main()


def safe_filename(text: str, max_len: int = 50) -> str:
    """Создаёт безопасное имя файла из текста."""
    safe = re.sub(r'[^\w\s-]', '', text).strip()
    safe = re.sub(r'[\s-]+', '_', safe)
    return safe[:max_len]


def print_banner():
    banner = """
╔══════════════════════════════════════════════════════════════╗
║          TRUE CRIME YOUTUBE AUTOMATION SYSTEM v1.0          ║
║          Powered by: Ollama + Kokoro + Pexels + Whisper     ║
╚══════════════════════════════════════════════════════════════╝
"""
    print(banner)


def print_stage(n: int, total: int, name: str):
    bar = "█" * n + "░" * (total - n)
    print(f"\n[{bar}] Stage {n}/{total}: {name}")
    print("─" * 65)


def check_dependencies() -> bool:
    """Проверяет наличие всех необходимых зависимостей."""
    ok = True

    # FFmpeg
    if shutil.which("ffmpeg") is None:
        logger.error("FFmpeg not found. Install: https://ffmpeg.org/download.html")
        ok = False
    else:
        logger.info("✓ FFmpeg found")

    if shutil.which("ffprobe") is None:
        logger.error("ffprobe not found (part of FFmpeg)")
        ok = False
    else:
        logger.info("✓ ffprobe found")

    # Python пакеты
    required_packages = {
        "openai": "openai",
        "requests": "requests",
        "PIL": "Pillow",
        "numpy": "numpy",
        "dotenv": "python-dotenv",
    }
    for module, package in required_packages.items():
        try:
            __import__(module)
            logger.info(f"✓ {package}")
        except ImportError:
            logger.error(f"✗ {package} not installed: pip install {package}")
            ok = False

    # Kokoro (опционально — покажем warning)
    try:
        import kokoro
        logger.info("✓ kokoro TTS")
    except ImportError:
        logger.warning("⚠ kokoro not installed: pip install kokoro>=0.9.4 (required for TTS)")

    # Whisper (опционально)
    try:
        import whisper
        logger.info("✓ openai-whisper")
    except ImportError:
        logger.warning("⚠ whisper not installed: pip install openai-whisper (required for subtitles)")

    return ok


def save_checkpoint(checkpoint_file: str, data: dict):
    """Сохраняет прогресс пайплайна (для возобновления)."""
    with open(checkpoint_file, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def load_checkpoint(checkpoint_file: str) -> dict:
    """Загружает сохранённый прогресс."""
    if os.path.exists(checkpoint_file):
        with open(checkpoint_file, "r", encoding="utf-8") as f:
            return json.load(f)
    return {}


def run_pipeline(args: argparse.Namespace) -> dict:
    """
    Главный пайплайн. Возвращает результаты всех этапов.
    """
    import config

    topic = args.topic
    safe_topic = safe_filename(topic)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    run_id = f"{safe_topic}_{timestamp}"

    # Рабочие директории для этого запуска
    temp_dir = Path(config.TEMP_DIR) / run_id
    temp_dir.mkdir(parents=True, exist_ok=True)
    output_dir = Path(config.OUTPUT_DIR)
    checkpoint_file = str(temp_dir / "checkpoint.json")

    logger.info(f"Topic: {topic}")
    logger.info(f"Run ID: {run_id}")
    logger.info(f"Temp dir: {temp_dir}")
    logger.info(f"Output dir: {output_dir}")

    # Загружаем checkpoint если есть
    cp = load_checkpoint(checkpoint_file) if args.resume else {}
    results = cp.get("results", {})

    TOTAL_STAGES = 8
    stage = 0

    # ══════════════════════════════════════════════════════════════
    # STAGE 1: Генерация скрипта
    # ══════════════════════════════════════════════════════════════
    stage += 1
    print_stage(stage, TOTAL_STAGES, "Script Generation")

    if "script" in results and not args.force:
        logger.info("✓ Script loaded from checkpoint")
        script_text = results["script"]["full_script"]
        keywords = results["script"]["keywords"]
        seo_title = results["script"]["seo_title"]
        seo_description = results["script"]["seo_description"]
        seo_tags = results["script"]["seo_tags"]
        thumbnail_title = results["script"]["thumbnail_title"]
        sections = results["script"]["sections"]
    else:
        if not args.skip_script:
            from modules.script_gen import generate_script

            logger.info(f"Generating script for: '{topic}'")
            t0 = time.time()
            script_result = generate_script(topic)
            elapsed = time.time() - t0

            script_text = script_result.script
            keywords = script_result.keywords
            seo_title = script_result.seo_title
            seo_description = script_result.seo_description
            seo_tags = script_result.seo_tags
            thumbnail_title = script_result.thumbnail_title
            sections = script_result.sections

            logger.info(f"Script generated in {elapsed:.1f}s | {len(script_text.split())} words")

            # Сохраняем скрипт в файл
            script_file = str(output_dir / f"{safe_topic}_script.txt")
            with open(script_file, "w", encoding="utf-8") as f:
                f.write(f"TOPIC: {topic}\n")
                f.write(f"Generated: {datetime.now().isoformat()}\n")
                f.write("=" * 60 + "\n\n")
                f.write(script_text)
            logger.info(f"Script saved: {script_file}")

            results["script"] = {
                "full_script": script_text,
                "keywords": keywords,
                "seo_title": seo_title,
                "seo_description": seo_description,
                "seo_tags": seo_tags,
                "thumbnail_title": thumbnail_title,
                "sections": sections,
            }
            save_checkpoint(checkpoint_file, {"results": results})
        else:
            # Используем переданный скрипт или пустышку
            script_text = f"The true story of {topic}. [Script generation skipped]"
            keywords = ["crime scene", "detective", "investigation", "police"]
            seo_title = f"The True Story of {topic} | True Crime Documentary"
            seo_description = f"Documentary about {topic}."
            seo_tags = ["true crime", "documentary", topic]
            thumbnail_title = topic.upper()
            sections = {}

    logger.info(f"SEO Title: {seo_title}")
    logger.info(f"Keywords ({len(keywords)}): {', '.join(keywords[:5])}...")

    # ══════════════════════════════════════════════════════════════
    # STAGE 2: TTS — синтез речи
    # ══════════════════════════════════════════════════════════════
    stage += 1
    print_stage(stage, TOTAL_STAGES, "Text-to-Speech (Kokoro)")

    voice_wav = str(temp_dir / "voice.wav")

    if "tts" in results and os.path.exists(results["tts"]["path"]) and not args.force:
        logger.info("✓ TTS loaded from checkpoint")
        voice_wav = results["tts"]["path"]
        audio_duration = results["tts"]["duration"]
    elif not args.skip_tts:
        from modules.tts import synthesize_speech, get_audio_duration

        logger.info(f"Synthesizing speech | voice={config.TTS_VOICE} | device={config.TTS_DEVICE}")
        t0 = time.time()
        synthesize_speech(script_text, voice_wav)
        elapsed = time.time() - t0

        audio_duration = get_audio_duration(voice_wav)
        logger.info(f"TTS complete in {elapsed:.1f}s | Audio: {audio_duration:.1f}s ({audio_duration/60:.1f} min)")

        results["tts"] = {"path": voice_wav, "duration": audio_duration}
        save_checkpoint(checkpoint_file, {"results": results})
    else:
        logger.warning("TTS skipped. Using silence placeholder.")
        audio_duration = 600.0
        # Создаём тишину как placeholder
        import subprocess
        subprocess.run([
            "ffmpeg", "-y", "-f", "lavfi", "-i",
            f"anullsrc=channel_layout=mono:sample_rate=24000",
            "-t", str(audio_duration),
            "-c:a", "pcm_s16le", voice_wav,
        ], capture_output=True)
        results["tts"] = {"path": voice_wav, "duration": audio_duration}

    # ══════════════════════════════════════════════════════════════
    # STAGE 3: Скачивание видеоклипов
    # ══════════════════════════════════════════════════════════════
    stage += 1
    print_stage(stage, TOTAL_STAGES, "Downloading Stock Footage (Pexels)")

    clips_dir = str(temp_dir / "clips")

    if "clips" in results and results["clips"] and not args.force:
        clip_paths = results["clips"]
        # Проверяем что файлы ещё существуют
        clip_paths = [c for c in clip_paths if os.path.exists(c)]
        if clip_paths:
            logger.info(f"✓ {len(clip_paths)} clips loaded from checkpoint")
        else:
            results.pop("clips", None)

    if "clips" not in results or not results.get("clips") or args.force:
        if not args.skip_video:
            from modules.video_fetcher import fetch_video_clips

            logger.info(f"Downloading {config.PEXELS_TOTAL_CLIPS} clips from Pexels...")
            t0 = time.time()
            clip_paths = fetch_video_clips(
                keywords=keywords,
                output_dir=clips_dir,
                total_clips=config.PEXELS_TOTAL_CLIPS,
            )
            elapsed = time.time() - t0
            logger.info(f"Downloaded {len(clip_paths)} clips in {elapsed:.1f}s")

            results["clips"] = clip_paths
            save_checkpoint(checkpoint_file, {"results": results})
        else:
            logger.warning("Video download skipped. Pipeline cannot assemble video without clips.")
            clip_paths = []

    # ══════════════════════════════════════════════════════════════
    # STAGE 4: Субтитры
    # ══════════════════════════════════════════════════════════════
    stage += 1
    print_stage(stage, TOTAL_STAGES, "Subtitle Generation (Whisper)")

    srt_path = str(temp_dir / "subtitles.srt")

    if "subtitles" in results and os.path.exists(results["subtitles"]) and not args.force:
        logger.info("✓ Subtitles loaded from checkpoint")
        srt_path = results["subtitles"]
    elif not args.skip_subtitles and not args.skip_tts:
        try:
            from modules.subtitles import transcribe_audio

            logger.info(f"Transcribing audio with Whisper ({config.WHISPER_MODEL})...")
            t0 = time.time()
            transcribe_audio(
                audio_path=voice_wav,
                output_srt=srt_path,
                model_name=config.WHISPER_MODEL,
                device=config.WHISPER_DEVICE,
            )
            elapsed = time.time() - t0
            logger.info(f"Subtitles generated in {elapsed:.1f}s")

            results["subtitles"] = srt_path
            save_checkpoint(checkpoint_file, {"results": results})

        except Exception as e:
            logger.error(f"Whisper transcription failed: {e}")
            logger.info("Falling back to approximate subtitle generation...")

            from modules.subtitles import generate_srt_from_text
            generate_srt_from_text(script_text, audio_duration, srt_path)
            results["subtitles"] = srt_path
            save_checkpoint(checkpoint_file, {"results": results})
    else:
        logger.warning("Subtitles skipped")
        srt_path = None

    # ══════════════════════════════════════════════════════════════
    # STAGE 5: Thumbnail
    # ══════════════════════════════════════════════════════════════
    stage += 1
    print_stage(stage, TOTAL_STAGES, "Thumbnail Generation (Pillow)")

    thumbnail_path = str(output_dir / f"{safe_topic}_thumbnail.jpg")

    if "thumbnail" in results and os.path.exists(results["thumbnail"]) and not args.force:
        logger.info("✓ Thumbnail loaded from checkpoint")
        thumbnail_path = results["thumbnail"]
    else:
        try:
            # Скачиваем стоковое фото для thumbnail
            from modules.video_fetcher import fetch_thumbnail_photo
            from modules.thumbnail import create_thumbnail

            logger.info("Downloading thumbnail photo from Pexels...")
            photo_path = fetch_thumbnail_photo(
                keywords=keywords[:5],
                output_dir=str(temp_dir / "thumb_photos"),
            )

            logger.info(f"Creating thumbnail: '{thumbnail_title}'")
            create_thumbnail(
                title=thumbnail_title,
                output_path=thumbnail_path,
                photo_path=photo_path,
                subtitle=f"True Crime Documentary",
                topic=topic,
            )
            logger.info(f"Thumbnail saved: {thumbnail_path}")

            results["thumbnail"] = thumbnail_path
            save_checkpoint(checkpoint_file, {"results": results})

        except Exception as e:
            logger.error(f"Thumbnail generation failed: {e}")
            thumbnail_path = None

    # ══════════════════════════════════════════════════════════════
    # STAGE 6: Видеомонтаж
    # ══════════════════════════════════════════════════════════════
    stage += 1
    print_stage(stage, TOTAL_STAGES, "Video Assembly (FFmpeg)")

    final_video = str(output_dir / f"{safe_topic}_{timestamp}.mp4")

    if "final_video" in results and os.path.exists(results["final_video"]) and not args.force:
        logger.info("✓ Video loaded from checkpoint")
        final_video = results["final_video"]
    elif clip_paths and not args.skip_video:
        from modules.editor import assemble_video

        logger.info(f"Assembling video from {len(clip_paths)} clips...")
        logger.info(f"Audio duration: {audio_duration:.1f}s")
        t0 = time.time()

        try:
            assemble_video(
                clip_paths=clip_paths,
                voice_audio=voice_wav,
                output_path=final_video,
                temp_dir=str(temp_dir / "edit_temp"),
                subtitle_path=srt_path,
                bg_music_dir=str(config.BG_MUSIC_DIR),
                resolution=config.VIDEO_RESOLUTION,
                fps=config.VIDEO_FPS,
            )
            elapsed = time.time() - t0
            file_size = os.path.getsize(final_video) / 1024 / 1024
            logger.info(f"Video assembled in {elapsed:.1f}s | Size: {file_size:.1f}MB")
            logger.info(f"Output: {final_video}")

            results["final_video"] = final_video
            save_checkpoint(checkpoint_file, {"results": results})

        except Exception as e:
            logger.error(f"Video assembly failed: {e}")
            raise
    else:
        logger.warning("Video assembly skipped (no clips or --skip-video)")
        final_video = None

    # ══════════════════════════════════════════════════════════════
    # STAGE 7: SEO метаданные
    # ══════════════════════════════════════════════════════════════
    stage += 1
    print_stage(stage, TOTAL_STAGES, "SEO Metadata")

    # Проверяем что SEO данные полные, если нет — регенерируем
    if not seo_description or len(seo_description) < 100:
        logger.info("SEO description too short, regenerating...")
        try:
            from modules.script_gen import generate_seo_metadata
            seo_data = generate_seo_metadata(topic, script_text)
            seo_title = seo_data.get("title", seo_title)
            seo_description = seo_data.get("description", seo_description)
            seo_tags = seo_data.get("tags", seo_tags)
        except Exception as e:
            logger.warning(f"SEO regeneration failed: {e}")

    # Сохраняем метаданные
    meta_file = str(output_dir / f"{safe_topic}_metadata.json")
    metadata = {
        "topic": topic,
        "run_id": run_id,
        "generated_at": datetime.now().isoformat(),
        "seo_title": seo_title,
        "seo_description": seo_description + config.YOUTUBE_AI_DISCLOSURE,
        "seo_tags": seo_tags,
        "thumbnail_title": thumbnail_title,
        "keywords": keywords,
        "video_path": final_video,
        "thumbnail_path": thumbnail_path,
    }
    with open(meta_file, "w", encoding="utf-8") as f:
        json.dump(metadata, f, ensure_ascii=False, indent=2)
    logger.info(f"Metadata saved: {meta_file}")

    logger.info(f"\n{'='*60}")
    logger.info(f"YouTube Title:  {seo_title}")
    logger.info(f"Tags count:     {len(seo_tags)}")
    logger.info(f"Description:    {len(seo_description)} chars")

    # ══════════════════════════════════════════════════════════════
    # STAGE 8: Загрузка на YouTube
    # ══════════════════════════════════════════════════════════════
    stage += 1
    print_stage(stage, TOTAL_STAGES, "YouTube Upload")

    upload_result = None

    if args.upload and final_video and os.path.exists(final_video):
        if args.privacy:
            privacy = args.privacy
        else:
            privacy = config.YOUTUBE_PRIVACY_STATUS

        logger.info(f"Uploading to YouTube (privacy={privacy})...")

        try:
            from modules.uploader import upload_video

            upload_result = upload_video(
                video_path=final_video,
                title=seo_title,
                description=seo_description,
                tags=seo_tags,
                thumbnail_path=thumbnail_path,
                privacy_status=privacy,
            )

            logger.info(f"✓ Upload complete!")
            logger.info(f"  Video ID: {upload_result['video_id']}")
            logger.info(f"  URL: {upload_result['url']}")

            results["upload"] = upload_result
            save_checkpoint(checkpoint_file, {"results": results})

        except Exception as e:
            logger.error(f"YouTube upload failed: {e}")
            logger.info("Video is ready locally. You can upload manually.")
    elif args.upload:
        logger.warning("Upload requested but no video available")
    else:
        logger.info("Upload skipped (use --upload flag to upload)")

    # ── Финальный отчёт ──────────────────────────────────────────
    print(f"\n{'═'*65}")
    print("  PIPELINE COMPLETE!")
    print(f"{'═'*65}")
    print(f"  Topic:      {topic}")
    print(f"  Script:     {len(script_text.split())} words")
    if "tts" in results:
        dur = results["tts"]["duration"]
        print(f"  Duration:   {dur:.0f}s ({dur/60:.1f} min)")
    if final_video:
        print(f"  Video:      {final_video}")
    if thumbnail_path:
        print(f"  Thumbnail:  {thumbnail_path}")
    if upload_result:
        print(f"  YouTube:    {upload_result['url']}")
    print(f"{'═'*65}\n")

    # Очищаем temp если не debug
    if not args.keep_temp and temp_dir.exists():
        try:
            shutil.rmtree(str(temp_dir))
            logger.debug(f"Cleaned temp: {temp_dir}")
        except Exception as e:
            logger.warning(f"Could not clean temp dir: {e}")

    return {
        "topic": topic,
        "script": script_text,
        "keywords": keywords,
        "metadata": metadata,
        "video_path": final_video,
        "thumbnail_path": thumbnail_path,
        "upload": upload_result,
    }


def main():
    global logger

    parser = argparse.ArgumentParser(
        description="TrueCrime YouTube Automation — generates and optionally uploads True Crime videos",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  python main.py --topic "The Zodiac Killer"
  python main.py --topic "Ted Bundy" --upload --privacy private
  python main.py --topic "Al Capone" --upload --privacy public
  python main.py --topic "Jack the Ripper" --skip-subtitles --verbose
  python main.py --topic "BTK Killer" --resume   # возобновить прерванный запуск
        """,
    )

    parser.add_argument(
        "--topic", "-t",
        required=True,
        help='Тема видео, например: "The Zodiac Killer"',
    )
    parser.add_argument(
        "--upload", "-u",
        action="store_true",
        help="Загрузить видео на YouTube после создания",
    )
    parser.add_argument(
        "--privacy",
        choices=["private", "unlisted", "public"],
        default=None,
        help="Приватность YouTube видео (default: из config)",
    )
    parser.add_argument(
        "--skip-script",
        action="store_true",
        help="Пропустить генерацию скрипта",
    )
    parser.add_argument(
        "--skip-tts",
        action="store_true",
        help="Пропустить синтез речи",
    )
    parser.add_argument(
        "--skip-video",
        action="store_true",
        help="Пропустить скачивание клипов и монтаж",
    )
    parser.add_argument(
        "--skip-subtitles",
        action="store_true",
        help="Пропустить генерацию субтитров",
    )
    parser.add_argument(
        "--force", "-f",
        action="store_true",
        help="Игнорировать checkpoint, запустить всё заново",
    )
    parser.add_argument(
        "--resume", "-r",
        action="store_true",
        help="Возобновить с последнего checkpoint",
    )
    parser.add_argument(
        "--keep-temp",
        action="store_true",
        help="Не удалять временные файлы после завершения",
    )
    parser.add_argument(
        "--verbose", "-v",
        action="store_true",
        help="Подробный вывод (DEBUG уровень)",
    )

    args = parser.parse_args()

    # Инициализация логирования
    logger, log_file = setup_logging(args.verbose)

    print_banner()
    logger.info(f"Log file: {log_file}")
    logger.info(f"Topic: '{args.topic}'")

    # Проверка зависимостей
    logger.info("Checking dependencies...")
    if not check_dependencies():
        logger.error("Some dependencies are missing. Please install them and retry.")
        sys.exit(1)

    # Запускаем пайплайн
    try:
        t_start = time.time()
        result = run_pipeline(args)
        elapsed = time.time() - t_start
        logger.info(f"Total pipeline time: {elapsed:.0f}s ({elapsed/60:.1f} min)")

    except KeyboardInterrupt:
        logger.warning("\nPipeline interrupted by user. Progress saved in temp/.")
        sys.exit(130)
    except Exception as e:
        logger.exception(f"Pipeline failed: {e}")
        sys.exit(1)


if __name__ == "__main__":
    main()
