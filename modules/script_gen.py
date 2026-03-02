"""
modules/script_gen.py
Генерация скрипта True Crime через LLM (Ollama / OpenAI-compatible).
Возвращает: скрипт, ключевые слова для Pexels, SEO-метаданные.
"""

import json
import logging
import re
import time
from dataclasses import dataclass, field
from typing import Optional

from openai import OpenAI

import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
import config

logger = logging.getLogger(__name__)


@dataclass
class ScriptResult:
    topic: str
    script: str                        # полный текст для TTS
    sections: dict                     # секции скрипта
    keywords: list[str]                # ключевые слова для Pexels
    seo_title: str = ""
    seo_description: str = ""
    seo_tags: list[str] = field(default_factory=list)
    thumbnail_title: str = ""          # короткий заголовок для thumbnail


# ─────────────────────────────────────────────────────────────
# Системный промпт для скрипта
# ─────────────────────────────────────────────────────────────
SCRIPT_SYSTEM_PROMPT = """You are an expert True Crime YouTube scriptwriter specializing
in long-form documentary content for American audiences. Your scripts are gripping,
dramatic, and journalistic — similar to channels like Bright Side, Twisted Ones, or
Real Stories.

CRITICAL CONTENT RULES (strictly enforced):
- NEVER describe victims as children, minors, kids, teenagers under 16, or infants
- NEVER include graphic sexual content or detailed torture/gore descriptions
- NEVER use profanity (no f-words, s-words, etc.) — keep it clean for advertiser-friendly content
- Focus on investigation, psychology, FBI methods, court proceedings
- Keep all content factual and cite types of sources (court records, FBI files, journalism)
- Do NOT sensationalize suffering — focus on justice and investigation

SCRIPT STRUCTURE (follow exactly):
1. HOOK (30 seconds / ~75 words): Start mid-action, dramatic present tense, cliff-hanger
2. BACKGROUND (~400 words): Historical context, setting, who the subject is
3. MAIN EVENTS (~800 words): Chronological key events, facts, investigation details
4. INVESTIGATION (~700 words): Law enforcement methods, clues, breakthroughs, FBI involvement
5. RESOLUTION/AFTERMATH (~400 words): Trial, verdict, impact on law enforcement, legacy
6. CONCLUSION + CTA (~125 words): Reflection, what we learned, subscribe/comment CTA

TARGET: ~2500 words total, 10-12 minutes at natural speaking pace.
TONE: Serious, authoritative, measured — like a documentary narrator.
VOICE: Active sentences, short paragraphs, rhetorical questions to maintain engagement.
"""

SCRIPT_USER_PROMPT = """Write a complete True Crime YouTube script about: "{topic}"

Return your response as valid JSON with this exact structure:
{{
  "hook": "...",
  "background": "...",
  "main_events": "...",
  "investigation": "...",
  "resolution": "...",
  "conclusion": "...",
  "full_script": "...",
  "pexels_keywords": ["keyword1", "keyword2", ...],
  "thumbnail_title": "SHORT DRAMATIC TITLE (max 6 words, ALL CAPS)",
  "seo_title": "YouTube title (max 100 chars, include year if relevant)",
  "seo_description": "YouTube description (300-500 words, include timestamps, keywords)",
  "seo_tags": ["tag1", "tag2", ...]
}}

For pexels_keywords: provide 15-20 specific visual keywords like "dark forest night",
"detective crime scene", "courtroom justice", "police investigation", "crime scene tape",
"newspaper headlines", "handcuffs", "prison bars", "map california", etc.

For seo_tags: 30-40 tags mixing: specific names, general true crime terms,
investigation terms, documentary terms.

For full_script: combine all sections with natural transitions,
smooth paragraph breaks. This is what will be read aloud.

IMPORTANT: Return ONLY valid JSON. No markdown, no explanation outside JSON.
"""

# ─────────────────────────────────────────────────────────────
# SEO промпт (если скрипт уже сгенерирован)
# ─────────────────────────────────────────────────────────────
SEO_PROMPT = """Based on this True Crime YouTube script about "{topic}",
generate optimized YouTube metadata.

Script excerpt (first 500 words):
{script_excerpt}

Return valid JSON:
{{
  "title": "...",
  "description": "...",
  "tags": ["...", "..."]
}}

Title: max 100 chars, include topic name, year (2024), emotional hook.
Description: 400-500 words, first 2 lines are hook (shown before "more"),
add timestamps like 0:00 - Introduction, include keywords naturally,
end with subscribe CTA.
Tags: 35+ tags, mix of specific and broad true crime terms.
Return ONLY valid JSON.
"""


def _get_client() -> OpenAI:
    return OpenAI(
        base_url=config.LLM_BASE_URL,
        api_key=config.LLM_API_KEY,
    )


def _clean_json_response(text: str) -> str:
    """Извлекает JSON из ответа LLM (убирает markdown code blocks и мусор)."""
    # Убираем ```json ... ```
    text = re.sub(r"```(?:json)?\s*", "", text)
    text = re.sub(r"```\s*$", "", text, flags=re.MULTILINE)
    # Находим первый { и последний }
    start = text.find("{")
    end = text.rfind("}") + 1
    if start == -1 or end == 0:
        raise ValueError("No JSON object found in LLM response")
    return text[start:end]


def _apply_content_filter(script: str) -> str:
    """Убирает/заменяет нежелательные слова из скрипта."""
    bleep_pattern = re.compile(
        r"\b(" + "|".join(re.escape(w) for w in config.BLEEP_WORDS) + r")\b",
        re.IGNORECASE,
    )
    script = bleep_pattern.sub("[BLEEP]", script)
    return script


def generate_script(topic: str, retries: int = 3) -> ScriptResult:
    """
    Генерирует полный скрипт для YouTube видео на тему topic.
    При ошибках парсинга делает повторные попытки.
    """
    logger.info(f"[ScriptGen] Generating script for topic: '{topic}'")
    client = _get_client()

    last_error: Optional[Exception] = None
    for attempt in range(1, retries + 1):
        try:
            logger.info(f"[ScriptGen] LLM call attempt {attempt}/{retries}")
            response = client.chat.completions.create(
                model=config.LLM_MODEL,
                temperature=config.LLM_TEMPERATURE,
                max_tokens=config.LLM_MAX_TOKENS,
                messages=[
                    {"role": "system", "content": SCRIPT_SYSTEM_PROMPT},
                    {
                        "role": "user",
                        "content": SCRIPT_USER_PROMPT.format(topic=topic),
                    },
                ],
            )
            raw = response.choices[0].message.content or ""
            logger.debug(f"[ScriptGen] Raw response length: {len(raw)} chars")

            json_str = _clean_json_response(raw)
            data = json.loads(json_str)

            # Валидация обязательных полей
            required = ["hook", "background", "main_events", "investigation",
                        "resolution", "conclusion", "full_script", "pexels_keywords"]
            for field_name in required:
                if field_name not in data:
                    raise ValueError(f"Missing field in LLM response: {field_name}")

            full_script = _apply_content_filter(data["full_script"])

            # Подсчёт слов
            word_count = len(full_script.split())
            logger.info(f"[ScriptGen] Script generated: {word_count} words")

            if word_count < 1500:
                logger.warning(f"[ScriptGen] Script too short ({word_count} words), retrying...")
                raise ValueError(f"Script too short: {word_count} words")

            result = ScriptResult(
                topic=topic,
                script=full_script,
                sections={
                    "hook": _apply_content_filter(data.get("hook", "")),
                    "background": _apply_content_filter(data.get("background", "")),
                    "main_events": _apply_content_filter(data.get("main_events", "")),
                    "investigation": _apply_content_filter(data.get("investigation", "")),
                    "resolution": _apply_content_filter(data.get("resolution", "")),
                    "conclusion": _apply_content_filter(data.get("conclusion", "")),
                },
                keywords=data.get("pexels_keywords", [])[:20],
                seo_title=data.get("seo_title", f"The True Story of {topic} | True Crime Documentary"),
                seo_description=data.get("seo_description", ""),
                seo_tags=data.get("seo_tags", [])[:50],
                thumbnail_title=data.get("thumbnail_title", topic.upper()),
            )
            logger.info("[ScriptGen] Script generation successful")
            return result

        except (json.JSONDecodeError, ValueError, KeyError) as e:
            last_error = e
            logger.warning(f"[ScriptGen] Attempt {attempt} failed: {e}")
            if attempt < retries:
                wait = 2 ** attempt
                logger.info(f"[ScriptGen] Retrying in {wait}s...")
                time.sleep(wait)

        except Exception as e:
            last_error = e
            logger.error(f"[ScriptGen] Unexpected error: {e}")
            if attempt < retries:
                time.sleep(3)

    raise RuntimeError(f"[ScriptGen] All {retries} attempts failed. Last error: {last_error}")


def generate_seo_metadata(topic: str, script: str) -> dict:
    """
    Генерирует SEO-метаданные отдельно (fallback если не сгенерировано в скрипте).
    """
    logger.info(f"[ScriptGen] Generating SEO metadata for: '{topic}'")
    client = _get_client()

    excerpt = script[:2000]
    prompt = SEO_PROMPT.format(topic=topic, script_excerpt=excerpt)

    try:
        response = client.chat.completions.create(
            model=config.LLM_MODEL,
            temperature=0.5,
            max_tokens=2048,
            messages=[
                {"role": "user", "content": prompt},
            ],
        )
        raw = response.choices[0].message.content or ""
        json_str = _clean_json_response(raw)
        data = json.loads(json_str)
        logger.info("[ScriptGen] SEO metadata generated")
        return data
    except Exception as e:
        logger.error(f"[ScriptGen] SEO generation failed: {e}")
        # Возвращаем базовые метаданные
        return {
            "title": f"The True Story of {topic} | True Crime Documentary 2024",
            "description": (
                f"Discover the chilling true story of {topic}. "
                f"In this documentary, we explore the facts, the investigation, "
                f"and the lasting impact of one of America's most notorious cases.\n\n"
                f"0:00 - Introduction\n"
                f"1:30 - Background\n"
                f"4:00 - Key Events\n"
                f"7:30 - Investigation\n"
                f"11:00 - Resolution\n"
                f"13:30 - Conclusion\n\n"
                f"#TrueCrime #Documentary #CriminalMinds"
            ),
            "tags": [
                topic, "true crime", "documentary", "crime documentary",
                "investigation", "FBI", "criminal", "mystery", "unsolved",
                "american crime", "serial killer", "true story", "crime story",
                "criminal investigation", "law enforcement",
            ],
        }
