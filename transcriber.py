import base64
import io
import logging
import re
import threading
import wave
from typing import Any, Dict, List, Optional, Tuple

import httpx
import numpy as np
from groq import Groq

log = logging.getLogger("dikte")

# Thread-safe cache for local OpenAI Whisper model
_LOCAL_MODEL_LOCK = threading.Lock()
_LOCAL_MODEL_CACHE: Dict[str, Any] = {}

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


def parse_dictionary_entries(entries: Optional[List[str]]) -> Tuple[List[str], List[Tuple[str, str]]]:
    """Parse custom dictionary lines into (hint_terms, replacement_pairs).
    Supports both plain terms ('PySide6') and explicit mappings ('grok -> Groq')."""
    terms: List[str] = []
    replacements: List[Tuple[str, str]] = []
    if not entries:
        return terms, replacements

    seen = set()
    for raw in entries:
        if not isinstance(raw, str):
            continue
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if "->" in line or "=>" in line:
            sep = "->" if "->" in line else "=>"
            parts = line.split(sep, 1)
            src = parts[0].strip()
            dst = parts[1].strip()
            if src and dst:
                replacements.append((src, dst))
                if dst.lower() not in seen:
                    seen.add(dst.lower())
                    terms.append(dst)
        else:
            if line.lower() not in seen:
                seen.add(line.lower())
                terms.append(line)
    return terms, replacements


def apply_dictionary_replacements(text: str, replacements: List[Tuple[str, str]]) -> str:
    if not text or not replacements:
        return text
    out = text
    for src, dst in replacements:
        pattern = re.compile(rf"(?<!\w){re.escape(src)}(?!\w)", re.IGNORECASE)
        out = pattern.sub(dst, out)
    return out


def apply_period_only_punctuation(text: str) -> str:
    """Keep only plain text and periods ('.'); strip commas, quotes, colons, dashes,
    parentheses, and convert sentence-ending '?' or '!' into '.'."""
    if not text:
        return ""
    out = text
    # Convert sentence-ending ? and ! to .
    out = re.sub(r"[!?]+", ".", out)
    # Remove quotes, commas, semicolons, colons, dashes, brackets, ellipses
    out = re.sub(r"[\"'`“”‘’«»„,;:\(\)\[\]\{\}—–\-…]", "", out)
    # Collapse repeated dots and tidy spacing around periods
    out = re.sub(r"\.{2,}", ".", out)
    out = re.sub(r"\s+\.", ".", out)
    out = re.sub(r"\s{2,}", " ", out).strip()
    return out


def _clean_whisper_text(text: str, prompt_terms: Optional[List[str]] = None) -> str:
    if not text:
        return ""

    cleaned = ACOUSTIC_TAG_RE.sub(" ", text)
    cleaned = re.sub(r"<think>.*?</think>", "", cleaned, flags=re.DOTALL)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()

    # Guard against Whisper echoing the dictionary prompt on near-empty audio
    if prompt_terms:
        joined_prompt = ", ".join(prompt_terms)
        if _tr_lower(cleaned).strip(" .") == _tr_lower(joined_prompt).strip(" ."):
            return ""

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


def _audio_prompt_for_llm(
    language: str,
    smart_cleanup: bool,
    terms: List[str],
    self_correction: bool = True,
    period_only_punctuation: bool = False,
) -> str:
    lang_hint = (
        "Türkçe" if language == "tr" else ("İngilizce" if language == "en" else "konuşulan dilde")
    )
    dict_note = ""
    if terms:
        dict_note = f" Özel terimler (geçerse aynen bu yazımla kullan): {', '.join(terms[:40])}."

    corr_note = ""
    if self_correction:
        corr_note = (
            " Konuşmacı cümle içinde fikir değiştirip kendini düzeltirse "
            "('pardon 4'te', 'hayır pazartesi olsun', 'vazgeçtim', 'onu sil', 'sorry I mean') "
            "eski kısmı çıkarıp SADECE son kararını yaz."
        )

    punct_note = ""
    if period_only_punctuation:
        punct_note = (
            " Virgül, tırnak işareti, kesme işareti, soru işareti, ünlem, iki nokta veya parantez KULLANMA; "
            "SADECE cümle sonlarında nokta (.) kullan."
        )

    if smart_cleanup:
        return (
            f"Bu ses kaydını {lang_hint} olarak eksiksiz yazıya dök. "
            "Gereksiz dolgu seslerini (ııı, eee, hım) ve kekelemeleri temizle, noktalama işaretlerini düzelt."
            f"{corr_note}{punct_note}{dict_note} Konuşma yoksa boş döndür. ASLA yorum, açıklama veya cevap ekleme; SADECE konuşma metnini yaz."
        )
    return (
        f"Bu ses kaydını {lang_hint} olarak kelimesi kelimesine yazıya dök.{corr_note}{punct_note}{dict_note} "
        "Konuşma yoksa boş döndür. ASLA yorum veya cevap ekleme; SADECE metni yaz."
    )


def is_local_whisper_installed() -> bool:
    import offline_whisper
    if offline_whisper.is_engine_ready():
        return True
    try:
        import whisper  # noqa: F401
        return True
    except Exception:
        return False


def _wav_bytes_to_float32(wav_bytes: bytes) -> np.ndarray:
    """Decode 16kHz PCM WAV bytes directly to float32 numpy array (no ffmpeg needed!)."""
    with wave.open(io.BytesIO(wav_bytes), "rb") as wf:
        raw = wf.readframes(wf.getnframes())
    pcm16 = np.frombuffer(raw, dtype=np.int16)
    return (pcm16.astype(np.float32) / 32768.0).copy()


def _transcribe_local_openai_whisper(
    wav_bytes: bytes,
    model_name: str = "small",
    language: str = "tr",
    terms: Optional[List[str]] = None,
    on_status=None,
) -> str:
    """Run local offline Whisper using fast auto-downloading whisper.cpp engine
    (works inside compiled Dikte.exe with zero PyTorch/ffmpeg), falling back to Python openai-whisper if needed."""
    import offline_whisper

    mname = (model_name or "small").strip().lower()
    try:
        if on_status:
            if not offline_whisper.is_engine_ready():
                offline_whisper.ensure_engine(on_progress=lambda lbl, pct: on_status(f"{lbl}... %{pct}"))
            if not offline_whisper.is_model_ready(mname):
                offline_whisper.ensure_model(mname, on_progress=lambda lbl, pct: on_status(f"{lbl}... %{pct}"))
            on_status("Çevriliyor...")
        raw = offline_whisper.transcribe_wav_bytes(
            wav_bytes=wav_bytes,
            model_name=mname,
            language=language,
            terms=terms,
        )
        return _clean_whisper_text(raw, prompt_terms=terms)
    except Exception as cpp_err:
        log.warning("whisper.cpp local transcription failed (%s), checking Python openai-whisper...", cpp_err)
        try:
            import torch
            import whisper
        except ImportError:
            raise cpp_err

    with _LOCAL_MODEL_LOCK:
        model = _LOCAL_MODEL_CACHE.get(mname)
        if model is None:
            device = "cuda" if torch.cuda.is_available() else "cpu"
            _LOCAL_MODEL_CACHE.clear()
            model = whisper.load_model(mname, device=device)
            _LOCAL_MODEL_CACHE[mname] = model

    audio_np = _wav_bytes_to_float32(wav_bytes)
    use_fp16 = bool(getattr(model, "device", None) and str(model.device).startswith("cuda"))
    kwargs: Dict[str, Any] = {
        "temperature": 0.0,
        "fp16": use_fp16,
        "condition_on_previous_text": False,
    }
    if language and language != "auto":
        kwargs["language"] = language
    if terms:
        kwargs["initial_prompt"] = ", ".join(terms[:30])

    result = model.transcribe(audio_np, **kwargs)
    raw = (result.get("text") or "").strip() if isinstance(result, dict) else ""
    return _clean_whisper_text(raw, prompt_terms=terms)


class MultiProviderTranscriber:
    """Supports Groq, Google Gemini, OpenRouter, Custom OpenAI-compatible, and Local OpenAI Whisper
    with multi-API-key failover, custom dictionary, and automatic offline fallback."""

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

        if pid == "local_whisper":
            import offline_whisper
            mname = model or self._cfg.get("model", "small")
            ok, msg = offline_whisper.download_and_test_model(mname)
            return ok, msg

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
        self_correction: bool = True,
        period_only_punctuation: bool = False,
        custom_dictionary: Optional[List[str]] = None,
        offline_fallback: bool = False,
        offline_whisper_model: str = "small",
        on_status=None,
    ) -> str:
        terms, replacements = parse_dictionary_entries(custom_dictionary)

        def _finalize(raw_out: str) -> str:
            res = apply_dictionary_replacements(raw_out, replacements)
            if period_only_punctuation:
                res = apply_period_only_punctuation(res)
            return res

        # Direct local OpenAI Whisper provider
        if self._provider_id == "local_whisper":
            local_model = (self._cfg.get("model") or offline_whisper_model or "small").strip()
            text = _transcribe_local_openai_whisper(
                wav_bytes=wav_bytes,
                model_name=local_model,
                language=language,
                terms=terms,
                on_status=on_status,
            )
            return _finalize(text)

        keys = self._get_keys()
        online_err: Optional[Exception] = None

        if keys:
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
                        self_correction=self_correction,
                        period_only_punctuation=period_only_punctuation,
                        terms=terms,
                    )
                    self._key_index = idx
                    return _finalize(text)
                except Exception as exc:
                    online_err = exc
                    log.warning("Provider %s key #%d failed: %s", self._provider_id, idx + 1, exc)
                    if offset + 1 < n:
                        continue
        else:
            online_err = RuntimeError("API anahtarı ayarlanmamış!")

        # Automatic Offline Fallback via local Whisper
        if offline_fallback:
            log.info("Online provider failed (%s) -> falling back to local Whisper (%s)", online_err, offline_whisper_model)
            text = _transcribe_local_openai_whisper(
                wav_bytes=wav_bytes,
                model_name=offline_whisper_model or "small",
                language=language,
                terms=terms,
                on_status=on_status,
            )
            return _finalize(text)

        if online_err:
            raise online_err
        return ""

    def _transcribe_with_key(
        self,
        key: str,
        wav_bytes: bytes,
        language: str,
        smart_cleanup: bool,
        self_correction: bool,
        period_only_punctuation: bool,
        terms: List[str],
    ) -> str:
        pid = self._provider_id
        model = (self._cfg.get("model") or "").strip()
        base_url = (self._cfg.get("base_url") or "").rstrip("/")

        if pid == "groq":
            return self._transcribe_groq(key, wav_bytes, model or "whisper-large-v3", language, smart_cleanup, self_correction, period_only_punctuation, terms)
        if pid == "google":
            return self._transcribe_google(key, wav_bytes, model or "gemini-2.5-flash", base_url, language, smart_cleanup, self_correction, period_only_punctuation, terms)
        if pid == "openrouter":
            return self._transcribe_openrouter(key, wav_bytes, model or "google/gemini-2.5-flash", base_url, language, smart_cleanup, self_correction, period_only_punctuation, terms)
        return self._transcribe_custom(key, wav_bytes, model or "whisper-1", base_url, language, terms)

    def _transcribe_groq(
        self,
        key: str,
        wav_bytes: bytes,
        model: str,
        language: str,
        smart_cleanup: bool,
        self_correction: bool,
        period_only_punctuation: bool,
        terms: List[str],
    ) -> str:
        client = Groq(api_key=key)
        kwargs: Dict[str, Any] = dict(
            file=("audio.wav", wav_bytes),
            model=model,
            temperature=0,
            response_format="verbose_json",
        )
        if language and language != "auto":
            kwargs["language"] = language
        if terms:
            kwargs["prompt"] = ", ".join(terms[:30])

        transcription = client.audio.transcriptions.create(**kwargs)
        raw_text = _extract_reliable_text(transcription)
        cleaned = _clean_whisper_text(raw_text, prompt_terms=terms)
        if not cleaned:
            return ""

        if (smart_cleanup or self_correction) and len(cleaned) >= 4:
            cleanup_model = self._cfg.get("cleanup_model") or "qwen/qwen3.8-27b"
            cleaned = self._groq_smart_cleanup(
                client,
                cleaned,
                cleanup_model,
                terms,
                smart_cleanup=smart_cleanup,
                self_correction=self_correction,
                period_only_punctuation=period_only_punctuation,
            )
        return cleaned

    def _groq_smart_cleanup(
        self,
        client: Groq,
        text: str,
        model: str,
        terms: List[str],
        smart_cleanup: bool = True,
        self_correction: bool = True,
        period_only_punctuation: bool = False,
    ) -> str:
        rules = []
        if smart_cleanup:
            rules.append(
                "- Gereksiz dolgu seslerini ve kekelemeleri kaldır ('ııı', 'eee', 'şey', 'hani' gibi anlamsız tekrarlar, "
                "yarım kalmış yanlış başlangıçlar ve üst üste tekrarlanan kelimeler)."
            )
            if period_only_punctuation:
                rules.append(
                    "- SADE NOKTALAMA: Virgül, tırnak işareti, kesme işareti, soru işareti, ünlem, iki nokta veya parantez KULLANMA; "
                    "SADECE cümle sonlarında nokta (.) kullan ve büyük/küçük harfi düzelt."
                )
            else:
                rules.append("- Noktalama işaretlerini, büyük/küçük harf kullanımını ve imlayı doğal şekilde düzelt.")
        if self_correction:
            rules.append(
                "- FİKİR DEĞİŞTİRME / KENDİNİ DÜZELTME: Konuşmacı cümle içinde kendini düzeltirse "
                "('pardon', 'hayır', 'yok', 'vazgeçtim', 'onu sil', 'değil ... olsun', 'ay pardon', 'sorry', 'actually', 'I mean') "
                "vazgeçilen eski bilgiyi tamamen çıkar ve SADECE son kararını doğal tek bir cümle olarak yaz.\n"
                "  Örnek 1: 'Yarın saat 3'te buluşalım, pardon 4'te' -> 'Yarın saat 4'te buluşalım.'\n"
                "  Örnek 2: 'Raporu Salı günü gönder, onu sil, pazartesi olsun' -> 'Raporu pazartesi günü gönder.'\n"
                "  Örnek 3: 'Selam Ahmet, ay pardon Mehmet nasılsın' -> 'Selam Mehmet, nasılsın?'"
            )
        if terms:
            rules.append(
                f"- Aşağıdaki özel terimler/isimler metinde geçiyorsa yazımlarını aynen böyle kullan: {', '.join(terms[:40])}."
            )
        rules.append("- Konuşmacının anlamını, tonunu ve dilini koru. ASLA metne cevap verme, yorum/açıklama ekleme, tırnak içine alma veya çeviri yapma.")
        rules.append("- SADECE düzeltilmiş final metni döndür.")

        system_prompt = "Sen bir sesli dikte metin düzenleyicisisin. Görevin SADECE verilen konuşma metnini kurallara göre düzenlemektir:\n" + "\n".join(rules)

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
        self_correction: bool,
        period_only_punctuation: bool,
        terms: List[str],
    ) -> str:
        base = base_url or "https://generativelanguage.googleapis.com/v1beta"
        b64 = base64.b64encode(wav_bytes).decode("ascii")
        prompt = _audio_prompt_for_llm(
            language, smart_cleanup, terms,
            self_correction=self_correction,
            period_only_punctuation=period_only_punctuation,
        )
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
        return _clean_whisper_text(raw, prompt_terms=terms)

    def _transcribe_openrouter(
        self,
        key: str,
        wav_bytes: bytes,
        model: str,
        base_url: str,
        language: str,
        smart_cleanup: bool,
        self_correction: bool,
        period_only_punctuation: bool,
        terms: List[str],
    ) -> str:
        base = base_url or "https://openrouter.ai/api/v1"
        b64 = base64.b64encode(wav_bytes).decode("ascii")
        prompt = _audio_prompt_for_llm(
            language, smart_cleanup, terms,
            self_correction=self_correction,
            period_only_punctuation=period_only_punctuation,
        )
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
                "HTTP-Referer": "https://github.com/roiscikk/dikte",
                "X-Title": "Dikte",
            },
            json=payload,
            timeout=25.0,
        )
        r.raise_for_status()
        data = r.json()
        raw = (data.get("choices", [{}])[0].get("message", {}).get("content") or "").strip()
        return _clean_whisper_text(raw, prompt_terms=terms)

    def _transcribe_custom(
        self,
        key: str,
        wav_bytes: bytes,
        model: str,
        base_url: str,
        language: str,
        terms: List[str],
    ) -> str:
        if not base_url:
            raise RuntimeError("Özel sağlayıcı için Base URL ayarlanmamış!")
        form_data: Dict[str, str] = {"model": model, "temperature": "0"}
        if language and language != "auto":
            form_data["language"] = language
        if terms:
            form_data["prompt"] = ", ".join(terms[:30])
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
        return _clean_whisper_text(raw, prompt_terms=terms)


GroqTranscriber = MultiProviderTranscriber
