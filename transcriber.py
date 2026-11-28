import re
from typing import Optional, Tuple

from groq import Groq

# Known Whisper phantom hallucinations when audio is mostly noise/silence
HALLUCINATION_EXACT = {
    "altyazı",
    "altyazı m.k.",
    "altyazı mk",
    "altyazı m.k",
    "altyazi m.k.",
    "izlediğiniz için teşekkürler",
    "izlediğiniz için teşekkürler.",
    "izlediğiniz için teşekkür ederim",
    "izlediğiniz için teşekkür ederim.",
    "abone olmayı unutmayın",
    "abone olmayı unutmayın.",
    "kanalıma abone olun",
    "kanalıma abone olun.",
    "kanala abone olmayı unutmayın",
    "beğenmeyi ve abone olmayı unutmayın",
    "bir sonraki videoda görüşmek üzere",
    "thank you for watching",
    "thank you for watching.",
    "thanks for watching",
    "thanks for watching.",
    "please subscribe",
    "subtitles by",
    "amara.org",
    "mbc",
    "...",
    ".",
    ",",
    "?",
    "!",
}

# Bracketed non-speech acoustic tags Whisper sometimes emits
ACOUSTIC_TAG_RE = re.compile(
    r"(\[[^\]]*(müzik|alkış|gülüş|sessiz|music|applause|laughter|silence|noise|inaudible)[^\]]*\]"
    r"|\([^)]*(müzik|alkış|gülüş|sessiz|music|applause|laughter|silence|noise)[^)]*\)"
    r"|♪[^♪]*♪|♪+)",
    re.IGNORECASE,
)

# Standalone filler interjections (Turkish & English) removed even without LLM cleanup
# Require 2+ repeated vowels (ıı, eee, aaa, ööö) or explicit fillers (hmm, uhh, umm)
# so real single-letter words like English "a" or "A sınıfı" are never touched.
STANDALONE_FILLER_RE = re.compile(
    r"(?:^|(?<=\s))(?:ı{2,}h*|e{2,}h*|a{2,}h*|ü{2,}h*|ö{2,}h*|hm{2,}|hım+|uh{2,}|um{2,}|ıh+)(?:[,\.\s]+|$)",
    re.IGNORECASE,
)


def _tr_lower(s: str) -> str:
    """Turkish-aware lowercase (avoids Python's 'İ'.lower() -> 'i\\u0307' mismatch)."""
    return s.replace("İ", "i").replace("I", "ı").lower()


def _clean_whisper_text(text: str) -> str:
    if not text:
        return ""

    # Remove acoustic tags like [Müzik], (Alkış), ♪
    cleaned = ACOUSTIC_TAG_RE.sub(" ", text)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()

    # Check exact hallucination match (Turkish-aware lowercase)
    lowered = _tr_lower(cleaned)
    normalized = lowered.strip(" .!?,;:\"'`-–—")
    if not normalized or normalized in HALLUCINATION_EXACT or lowered in HALLUCINATION_EXACT:
        return ""

    # Remove obvious trailing subtitle artifacts
    for phantom in (
        "altyazı m.k.",
        "altyazı mk",
        "izlediğiniz için teşekkürler.",
        "izlediğiniz için teşekkür ederim.",
        "abone olmayı unutmayın.",
        "thank you for watching.",
    ):
        if _tr_lower(cleaned).endswith(phantom) and len(cleaned) > len(phantom) + 4:
            cleaned = cleaned[: -len(phantom)].strip()

    # Remove obvious standalone hesitation noises ("ııı,", "eee,")
    cleaned = STANDALONE_FILLER_RE.sub(" ", cleaned)
    cleaned = re.sub(r"\s+([,\.\!\?\;\:])", r"\1", cleaned)
    cleaned = re.sub(r"\s{2,}", " ", cleaned).strip()

    # Ensure first alphabetical char is capitalized if original started cleanly
    if cleaned and cleaned[0].islower():
        first = "İ" if cleaned[0] == "i" else ("I" if cleaned[0] == "ı" else cleaned[0].upper())
        cleaned = first + cleaned[1:]

    return cleaned


def _extract_reliable_text(transcription) -> str:
    """Use verbose_json segment metrics (no_speech_prob, avg_logprob, compression_ratio)
    to drop Whisper hallucination segments before combining."""
    segments = getattr(transcription, "segments", None)
    if not segments:
        return (getattr(transcription, "text", "") or "").strip()

    kept_parts = []
    for seg in segments:
        # Handle both dict and object-style segment representation
        if isinstance(seg, dict):
            seg_text = (seg.get("text") or "").strip()
            no_speech = float(seg.get("no_speech_prob", 0.0) or 0.0)
            avg_logprob = float(seg.get("avg_logprob", 0.0) or 0.0)
            comp_ratio = float(seg.get("compression_ratio", 1.0) or 1.0)
        else:
            seg_text = (getattr(seg, "text", "") or "").strip()
            no_speech = float(getattr(seg, "no_speech_prob", 0.0) or 0.0)
            avg_logprob = float(getattr(seg, "avg_logprob", 0.0) or 0.0)
            comp_ratio = float(getattr(seg, "compression_ratio", 1.0) or 1.0)

        if not seg_text:
            continue

        # Drop clear silence hallucinations
        if no_speech > 0.80 and avg_logprob < -0.85:
            continue
        if no_speech > 0.92:
            continue
        # Drop repetitive loop hallucinations
        if comp_ratio > 2.65:
            continue

        kept_parts.append(seg_text)

    if not kept_parts:
        # Fallback check: only return raw text if it isn't a hallucination
        return ""
    return " ".join(kept_parts).strip()


class GroqTranscriber:
    """Connects to Groq Whisper Large v3 + optional ultra-fast Groq LLM text cleanup."""

    def __init__(self, api_key: str):
        self._api_key = api_key.strip()
        self._client = Groq(api_key=self._api_key) if self._api_key else None

    def update_api_key(self, api_key: str) -> None:
        key = api_key.strip()
        if key != self._api_key:
            self._api_key = key
            self._client = Groq(api_key=self._api_key) if self._api_key else None

    def test_connection(self) -> Tuple[bool, str]:
        if not self._client:
            return False, "API anahtarı boş."
        try:
            models = self._client.models.list()
            ids = [m.id for m in (models.data or [])]
            if "whisper-large-v3" in ids:
                return True, "Bağlantı başarılı! whisper-large-v3 aktif."
            return True, f"Bağlantı başarılı ({len(ids)} model bulundu)."
        except Exception as e:
            return False, f"Bağlantı hatası: {e}"

    def transcribe(
        self,
        wav_bytes: bytes,
        model: str = "whisper-large-v3",
        language: str = "tr",
        smart_cleanup: bool = True,
        cleanup_model: str = "qwen/qwen3.8-27b",
    ) -> str:
        if not self._client:
            raise RuntimeError("Groq API anahtarı ayarlanmamış!")

        kwargs = dict(
            file=("audio.wav", wav_bytes),
            model=model or "whisper-large-v3",
            temperature=0,
            response_format="verbose_json",
        )
        if language and language != "auto":
            kwargs["language"] = language

        transcription = self._client.audio.transcriptions.create(**kwargs)
        raw_text = _extract_reliable_text(transcription)
        cleaned = _clean_whisper_text(raw_text)

        if not cleaned:
            return ""

        if smart_cleanup and len(cleaned) >= 4:
            cleaned = self._smart_cleanup_text(cleaned, language=language, model=cleanup_model)

        return cleaned

    def _smart_cleanup_text(self, text: str, language: str = "tr", model: str = "qwen/qwen3.8-27b") -> str:
        """Ultra-fast Groq LLM pass that removes stutters, filler words, and fixes punctuation
        without changing the user's meaning or answering the text."""
        if not self._client:
            return text

        system_prompt = (
            "Sen bir sesli dikte metin temizleyicisisin. Görevin SADECE verilen konuşma metnini temizlemektir:\n"
            "1. Gereksiz dolgu seslerini ve kekelemeleri kaldır ('ııı', 'eee', 'şey', 'hani' gibi anlamsız tekrarlar, "
            "yarım kalmış yanlış başlangıçlar ve üst üste tekrarlanan kelimeler).\n"
            "2. Noktalama işaretlerini, büyük/küçük harf kullanımını ve imlayı doğal ve akıcı şekilde düzelt.\n"
            "3. Konuşmacının anlamını, tonunu, dilini ve teknik/özel kelimelerini AYNEN koru.\n"
            "4. ASLA metne cevap verme, yorum ekleme, açıklama yapma, tırnak içine alma veya çeviri yapma.\n"
            "5. SADECE temizlenmiş metni döndür."
        )

        try:
            resp = self._client.chat.completions.create(
                model=model or "qwen/qwen3.8-27b",
                temperature=0.0,
                max_tokens=max(256, int(len(text) * 1.5)),
                timeout=8.0,
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": f"Dikte metni:\n{text}"},
                ],
            )
            out = (resp.choices[0].message.content or "").strip()
            # Strip any accidental reasoning tags if emitted
            out = re.sub(r"<think>.*?</think>", "", out, flags=re.DOTALL).strip()
            # Strip accidental wrapping quotes
            if len(out) >= 2 and out[0] == '"' and out[-1] == '"' and not text.startswith('"'):
                out = out[1:-1].strip()
            # Safety guard: if LLM hallucinated a much longer answer or returned empty, fallback
            if not out or len(out) > max(len(text) * 1.65 + 20, 120):
                return text
            return out
        except Exception:
            # Never fail dictation if optional cleanup fails
            return text
