import base64
import logging
import re
from typing import Any, Dict, List, Optional, Tuple

import httpx
from groq import Groq

log = logging.getLogger("dikte")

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

ACOUSTIC_TAG_RE = re.compile(
    r"(\[[^\]]*(müzik|alkış|gülüş|sessiz|music|applause|laughter|silence|noise|inaudible)[^\]]*\]"
    r"|\([^)]*(müzik|alkış|gülüş|sessiz|music|applause|laughter|silence|noise)[^)]*\)"
    r"|♪[^♪]*♪|♪+)",
    re.IGNORECASE,
)

STANDALONE_FILLER_RE = re.compile(
    r"(?:^|(?<=\s))(?:ı{2,}h*|e{2,}h*|a{2,}h*|ü{2,}h*|ö{2,}h*|hm{2,}|hım+|uh{2,}|um{2,}|ıh+)(?:[,\.\s]+|$)",
    re.IGNORECASE,
)


def _tr_lower(s: str) -> str:
    return s.replace("İ", "i").replace("I", "ı").lower()


def _clean_whisper_text(text: str) -> str:
    if not text:
        return ""

    cleaned = ACOUSTIC_TAG_RE.sub(" ", text)
    cleaned = re.sub(r"<think>.*?</think>", "", cleaned, flags=re.DOTALL)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()

    lowered = _tr_lower(cleaned)
    normalized = lowered.strip(" .!?,;:\"'`-–—")
    if not normalized or normalized in HALLUCINATION_EXACT or lowered in HALLUCINATION_EXACT:
        return ""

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

    cleaned = STANDALONE_FILLER_RE.sub(" ", cleaned)
    cleaned = re.sub(r"\s+([,\.\!\?\;\:])", r"\1", cleaned)
    cleaned = re.sub(r"\s{2,}", " ", cleaned).strip()

    if cleaned and cleaned[0].islower():
        first = "İ" if cleaned[0] == "i" else ("I" if cleaned[0] == "ı" else cleaned[0].upper())
        cleaned = first + cleaned[1:]

    return cleaned


def _extract_reliable_text(transcription) -> str:
    segments = getattr(transcription, "segments", None)
    if not segments:
        return (getattr(transcription, "text", "") or "").strip()

    kept_parts = []
    for seg in segments:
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
        if no_speech > 0.80 and avg_logprob < -0.85:
            continue
        if no_speech > 0.92:
            continue
        if comp_ratio > 2.65:
            continue
        kept_parts.append(seg_text)

    if not kept_parts:
        return ""
    return " ".join(kept_parts).strip()


def _audio_prompt_for_llm(language: str, smart_cleanup: bool) -> str:
    lang_hint = (
        "Türkçe" if language == "tr" else ("İngilizce" if language == "en" else "konuşulan dilde")
    )
    if smart_cleanup:
        return (
            f"Bu ses kaydını {lang_hint} olarak eksiksiz yazıya dök. "
            "Gereksiz dolgu seslerini (ııı, eee, hım) ve kekelemeleri temizle, noktalama işaretlerini düzelt. "
            "Konuşma yoksa boş döndür. ASLA yorum, açıklama veya cevap ekleme; SADECE konuşma metnini yaz."
        )
    return (
        f"Bu ses kaydını {lang_hint} olarak kelimesi kelimesine yazıya dök. "
        "Konuşma yoksa boş döndür. ASLA yorum veya cevap ekleme; SADECE metni yaz."
    )


class MultiProviderTranscriber:
    """Supports Groq, Google Gemini, OpenRouter, and Custom OpenAI-compatible endpoints
    with automatic multi-API-key failover/rotation."""

    def __init__(self, provider_id: str = "groq", provider_cfg: Optional[Dict[str, Any]] = None):
        self._provider_id = provider_id or "groq"
        self._cfg: Dict[str, Any] = dict(provider_cfg or {})
        self._key_index = 0

    def configure(self, provider_id: str, provider_cfg: Dict[str, Any]) -> None:
        self._provider_id = provider_id or "groq"
        self._cfg = dict(provider_cfg or {})
        self._key_index = 0

    def _get_keys(self) -> List[str]:
        keys = self._cfg.get("api_keys", [])
        return [k.strip() for k in keys if isinstance(k, str) and k.strip()]

    def test_connection(
        self,
        provider_id: Optional[str] = None,
        api_key: Optional[str] = None,
        base_url: Optional[str] = None,
        model: Optional[str] = None,
    ) -> Tuple[bool, str]:
        pid = provider_id or self._provider_id
        keys = [api_key.strip()] if (api_key and api_key.strip()) else self._get_keys()
        if not keys:
            return False, "En az bir API anahtarı ekleyin."

        key = keys[0]
        url = (base_url or self._cfg.get("base_url") or "").rstrip("/")

        try:
            if pid == "groq":
                client = Groq(api_key=key)
                models = client.models.list()
                ids = [m.id for m in (models.data or [])]
                if "whisper-large-v3" in ids:
                    return True, f"Groq bağlantısı başarılı! ({len(keys)} anahtar, whisper-large-v3 aktif)"
                return True, f"Groq bağlantısı başarılı ({len(ids)} model)."

            if pid == "google":
                base = url or "https://generativelanguage.googleapis.com/v1beta"
                r = httpx.get(f"{base}/models", params={"key": key}, timeout=10.0)
                if r.status_code == 200:
                    data = r.json()
                    count = len(data.get("models", []))
                    return True, f"Google Gemini bağlantısı başarılı! ({count} model erişilebilir)"
                return False, f"Google hata ({r.status_code}): {r.text[:120]}"

            if pid == "openrouter":
                base = url or "https://openrouter.ai/api/v1"
                r = httpx.get(
                    f"{base}/auth/key",
                    headers={"Authorization": f"Bearer {key}"},
                    timeout=10.0,
                )
                if r.status_code == 200:
                    return True, "OpenRouter bağlantısı başarılı!"
                return False, f"OpenRouter hata ({r.status_code}): {r.text[:120]}"

            # Custom OpenAI-compatible
            if not url:
                return False, "Özel sağlayıcı için Base URL gerekli."
            r = httpx.get(
                f"{url}/models",
                headers={"Authorization": f"Bearer {key}"},
                timeout=10.0,
            )
            if r.status_code < 400:
                return True, f"Özel sunucu bağlantısı başarılı! ({url})"
            return False, f"Sunucu hata ({r.status_code}): {r.text[:120]}"
        except Exception as e:
            return False, f"Bağlantı hatası: {e}"

    def transcribe(
        self,
        wav_bytes: bytes,
        language: str = "tr",
        smart_cleanup: bool = True,
    ) -> str:
        keys = self._get_keys()
        if not keys:
            raise RuntimeError("API anahtarı ayarlanmamış!")

        last_err: Optional[Exception] = None
        n = len(keys)
        start_idx = self._key_index % n

        for offset in range(n):
            idx = (start_idx + offset) % n
            key = keys[idx]
            try:
                text = self._transcribe_with_key(
                    key=key,
                    wav_bytes=wav_bytes,
                    language=language,
                    smart_cleanup=smart_cleanup,
                )
                self._key_index = idx
                return text
            except Exception as exc:
                last_err = exc
                log.warning("Provider %s key #%d failed: %s", self._provider_id, idx + 1, exc)
                # Try next key if multiple keys exist
                if offset + 1 < n:
                    continue
                raise

        if last_err:
            raise last_err
        return ""

    def _transcribe_with_key(
        self,
        key: str,
        wav_bytes: bytes,
        language: str,
        smart_cleanup: bool,
    ) -> str:
        pid = self._provider_id
        model = (self._cfg.get("model") or "").strip()
        base_url = (self._cfg.get("base_url") or "").rstrip("/")

        if pid == "groq":
            return self._transcribe_groq(key, wav_bytes, model or "whisper-large-v3", language, smart_cleanup)
        if pid == "google":
            return self._transcribe_google(key, wav_bytes, model or "gemini-2.5-flash", base_url, language, smart_cleanup)
        if pid == "openrouter":
            return self._transcribe_openrouter(key, wav_bytes, model or "google/gemini-2.5-flash", base_url, language, smart_cleanup)
        return self._transcribe_custom(key, wav_bytes, model or "whisper-1", base_url, language)

    def _transcribe_groq(
        self,
        key: str,
        wav_bytes: bytes,
        model: str,
        language: str,
        smart_cleanup: bool,
    ) -> str:
        client = Groq(api_key=key)
        kwargs = dict(
            file=("audio.wav", wav_bytes),
            model=model,
            temperature=0,
            response_format="verbose_json",
        )
        if language and language != "auto":
            kwargs["language"] = language

        transcription = client.audio.transcriptions.create(**kwargs)
        raw_text = _extract_reliable_text(transcription)
        cleaned = _clean_whisper_text(raw_text)
        if not cleaned:
            return ""

        if smart_cleanup and len(cleaned) >= 4:
            cleanup_model = self._cfg.get("cleanup_model") or "qwen/qwen3.8-27b"
            cleaned = self._groq_smart_cleanup(client, cleaned, cleanup_model)
        return cleaned

    def _groq_smart_cleanup(self, client: Groq, text: str, model: str) -> str:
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
            resp = client.chat.completions.create(
                model=model,
                temperature=0.0,
                max_tokens=max(256, int(len(text) * 1.5)),
                timeout=8.0,
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": f"Dikte metni:\n{text}"},
                ],
            )
            out = (resp.choices[0].message.content or "").strip()
            out = re.sub(r"<think>.*?</think>", "", out, flags=re.DOTALL).strip()
            if len(out) >= 2 and out[0] == '"' and out[-1] == '"' and not text.startswith('"'):
                out = out[1:-1].strip()
            if not out or len(out) > max(len(text) * 1.65 + 20, 120):
                return text
            return out
        except Exception:
            return text

    def _transcribe_google(
        self,
        key: str,
        wav_bytes: bytes,
        model: str,
        base_url: str,
        language: str,
        smart_cleanup: bool,
    ) -> str:
        base = base_url or "https://generativelanguage.googleapis.com/v1beta"
        b64 = base64.b64encode(wav_bytes).decode("ascii")
        prompt = _audio_prompt_for_llm(language, smart_cleanup)
        payload = {
            "contents": [
                {
                    "parts": [
                        {"text": prompt},
                        {"inlineData": {"mimeType": "audio/wav", "data": b64}},
                    ]
                }
            ],
            "generationConfig": {"temperature": 0.0},
        }
        r = httpx.post(
            f"{base}/models/{model}:generateContent",
            params={"key": key},
            json=payload,
            timeout=25.0,
        )
        r.raise_for_status()
        data = r.json()
        parts = data.get("candidates", [{}])[0].get("content", {}).get("parts", [])
        raw = " ".join(p.get("text", "") for p in parts if isinstance(p, dict)).strip()
        return _clean_whisper_text(raw)

    def _transcribe_openrouter(
        self,
        key: str,
        wav_bytes: bytes,
        model: str,
        base_url: str,
        language: str,
        smart_cleanup: bool,
    ) -> str:
        base = base_url or "https://openrouter.ai/api/v1"
        b64 = base64.b64encode(wav_bytes).decode("ascii")
        prompt = _audio_prompt_for_llm(language, smart_cleanup)
        payload = {
            "model": model,
            "temperature": 0.0,
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": prompt},
                        {"type": "input_audio", "input_audio": {"data": b64, "format": "wav"}},
                    ],
                }
            ],
        }
        r = httpx.post(
            f"{base}/chat/completions",
            headers={
                "Authorization": f"Bearer {key}",
                "HTTP-Referer": "https://github.com/dikte",
                "X-Title": "Dikte",
            },
            json=payload,
            timeout=25.0,
        )
        r.raise_for_status()
        data = r.json()
        raw = (data.get("choices", [{}])[0].get("message", {}).get("content") or "").strip()
        return _clean_whisper_text(raw)

    def _transcribe_custom(
        self,
        key: str,
        wav_bytes: bytes,
        model: str,
        base_url: str,
        language: str,
    ) -> str:
        if not base_url:
            raise RuntimeError("Özel sağlayıcı için Base URL ayarlanmamış!")
        form_data = {"model": model, "temperature": "0"}
        if language and language != "auto":
            form_data["language"] = language
        r = httpx.post(
            f"{base_url}/audio/transcriptions",
            headers={"Authorization": f"Bearer {key}"},
            data=form_data,
            files={"file": ("audio.wav", wav_bytes, "audio/wav")},
            timeout=25.0,
        )
        r.raise_for_status()
        ctype = r.headers.get("content-type", "")
        if "application/json" in ctype:
            raw = (r.json().get("text") or "").strip()
        else:
            raw = r.text.strip()
        return _clean_whisper_text(raw)


# Backward-compatible alias
GroqTranscriber = MultiProviderTranscriber
