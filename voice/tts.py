import hashlib
from pathlib import Path
import subprocess
import asyncio
import os
import sys
import time
import queue
import threading
from tempfile import NamedTemporaryFile
from concurrent.futures import ThreadPoolExecutor

import voice.state as state
from voice import kitten_tts
from voice.speech_text import verbalize_quantities
from voice.voice_backend import capture_task_speech, collecting_task_speech, voice_backend
from Core.state_machine import sm, AgentState
from dotenv import load_dotenv
import io

load_dotenv()

# -----------------------
# TTS ENGINE TOGGLE
# Set in .env: TTS_ENGINE=kitten, elevenlabs, deepgram, gemini, or cartesia
# -----------------------

TTS_ENGINE = os.getenv("TTS_ENGINE", "kitten").strip().lower()
KITTEN_TTS_VOICE = os.getenv("KITTEN_TTS_VOICE", "").strip() or kitten_tts.DEFAULT_VOICE
live_voice = None


def set_live_voice(session):
    global live_voice
    live_voice = session

# Suppress noisy ALSA C-level error handler spam on Linux
if sys.platform.startswith("linux"):
    try:
        from ctypes import CFUNCTYPE, c_char_p, c_int, cdll
        _c_error_handler = CFUNCTYPE(None, c_char_p, c_int, c_char_p, c_int, c_char_p)(lambda *args: None)
        for _lib in ("libasound.so.2", "libasound.so"):
            try:
                _asound = cdll.LoadLibrary(_lib)
                _asound.snd_lib_error_set_handler(_c_error_handler)
                break
            except Exception:
                pass
    except Exception:
        pass

import pyaudio
global_pa = pyaudio.PyAudio()


# -----------------------
# GLOBAL AUDIO QUEUE
# Items are (byte_stream_queue, pause_ms, cache_file, format_flag)
# format_flag can be 'mp3' or 'f32le'
# -----------------------

audio_queue = queue.Queue()
active_tts_tasks = 0
tts_lock = threading.Lock()
_kitten_submit_lock = threading.Lock()
_kitten_worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="kitten-tts")

CACHE_DIR = Path("voice/cache")
CACHE_DIR.mkdir(parents=True, exist_ok=True)

# Edge TTS voice
EDGE_VOICE = "en-US-AriaNeural"

# Kokoro Pipeline (lazy loaded)
_kokoro_pipeline = None

# -----------------------
# AUDIO PLAYER (INSTANT STREAMING PLAYBACK)
# -----------------------

def audio_player():
    raw_stream = None
    raw_stream_format = None

    while True:

        item = audio_queue.get()

        if item is None:
            break

        byte_stream, pause_ms, cache_file, format_flag = item

        # Check interrupt before playing
        if sm.interrupt_flag:
            with audio_queue.mutex:
                audio_queue.queue.clear()
            audio_queue.task_done()
            state.AUDIO_IS_PLAYING = False
            state.MIC_MUTED = False
            state.SPEAKING = False
            state.INTERRUPT_LISTENING = False
            state.LAST_SPOKEN_TIME = time.time()
            continue

        state.AUDIO_IS_PLAYING = True
        if sm.current != AgentState.SPEAKING:
            sm.transition(AgentState.SPEAKING)

        try:
            # For MP3, fallback to ffplay
            if format_flag == "mp3":
                ffplay_cmd = ["ffplay", "-fflags", "nobuffer", "-flags", "low_delay", "-f", "mp3", "-nodisp", "-autoexit", "-i", "pipe:0"]
                process = subprocess.Popen(
                    ffplay_cmd,
                    stdin=subprocess.PIPE,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL
                )

                has_data = False
                while True:
                    if sm.interrupt_flag:
                        break
                    chunk = byte_stream.get()
                    if chunk is None:  # EOF
                        break
                    try:
                        has_data = True
                        process.stdin.write(chunk)
                        process.stdin.flush()
                        from Core.latency import tracker
                        tracker.end_tracking_and_report()
                    except BrokenPipeError:
                        break

                try:
                    process.stdin.close()
                except Exception:
                    pass

                if not has_data:
                    process.terminate()

                while process.poll() is None:
                    if sm.interrupt_flag:
                        process.terminate()
                        with audio_queue.mutex:
                            audio_queue.queue.clear()
                        break
                    time.sleep(0.01)
                    
            # For RAW PCM (ElevenLabs, Gemini, Cartesia), use PyAudio for flawless direct sub-ms playback
            else:
                # Format mappings
                if format_flag == "f32le":
                    pa_format = pyaudio.paFloat32
                    bytes_per_sample = 4
                else:
                    pa_format = pyaudio.paInt16
                    bytes_per_sample = 2
                    
                if raw_stream is None or raw_stream_format != pa_format:
                    if raw_stream is not None:
                        raw_stream.stop_stream()
                        raw_stream.close()
                    # Match Kitten’s 40 ms PCM blocks to the device buffer.
                    raw_stream = global_pa.open(format=pa_format,
                                                channels=1,
                                                rate=24000,
                                                output=True,
                                                frames_per_buffer=960 if format_flag == "f32le" else 4096)
                    raw_stream_format = pa_format
                                 
                first_chunk = True
                audio_buffer = b""
                
                while True:
                    if sm.interrupt_flag:
                        with audio_queue.mutex:
                            audio_queue.queue.clear()
                        try:
                            if raw_stream is not None:
                                raw_stream.stop_stream()
                                raw_stream.start_stream()
                        except Exception:
                            pass
                        break
                    
                    chunk = byte_stream.get()
                    if chunk is None:
                        # Write any remaining aligned bytes
                        if len(audio_buffer) >= bytes_per_sample:
                            aligned_len = len(audio_buffer) - (len(audio_buffer) % bytes_per_sample)
                            if aligned_len > 0:
                                raw_stream.write(audio_buffer[:aligned_len],
                                                 exception_on_underflow=False)
                        break
                        
                    audio_buffer += chunk
                    
                    # Write all available aligned data immediately.
                    aligned_len = len(audio_buffer) - (len(audio_buffer) % bytes_per_sample)
                    if aligned_len > 0:
                        if first_chunk:
                            from Core.latency import tracker
                            tracker.mark_checkpoint_once("First PCM Ready for Playback")
                        raw_stream.write(audio_buffer[:aligned_len],
                                         exception_on_underflow=False)
                        audio_buffer = audio_buffer[aligned_len:]
                    
                    if first_chunk:
                        from Core.latency import tracker
                        tracker.end_tracking_and_report()
                        first_chunk = False
                        
                # Keep PortAudio open across speech chunks. Reopening the
                # device at punctuation boundaries can produce audible clicks.

            # Natural pause between chunks (breathing room)
            if not sm.interrupt_flag and pause_ms > 0:
                pause_end = time.time() + (pause_ms / 1000.0)
                while time.time() < pause_end:
                    if sm.interrupt_flag:
                        break
                    time.sleep(0.01)

        except Exception as e:
            print("[AUDIO ERROR]", e)

        audio_queue.task_done()

        with tts_lock:
            tasks_active = active_tts_tasks > 0

        if audio_queue.empty() and not tasks_active:
            # Brief cooldown to allow hardware soundcard ring buffer to drain
            time.sleep(0.12)
            state.AUDIO_IS_PLAYING = False
            state.MIC_MUTED = False
            state.SPEAKING = False
            state.INTERRUPT_LISTENING = False
            state.LAST_SPOKEN_TIME = time.time()

            if not sm.pipeline_active and sm.current == AgentState.SPEAKING:
                if getattr(sm, "handoff_to_sleep", False):
                    sm.transition(AgentState.SLEEPING)
                    sm.handoff_to_sleep = False
                elif getattr(sm, "waiting_for_followup", False):
                    sm.transition(AgentState.LISTENING)
                else:
                    sm.transition(AgentState.LISTENING)

# 🚀 START PLAYER THREAD
threading.Thread(target=audio_player, daemon=True).start()


# ============================================================
# ENGINE 3: ELEVENLABS (EMOTIVE, FAST TURBO)
# ============================================================

import requests
import threading
import time
import random

elevenlabs_session = requests.Session()
# Use a semaphore of 1 for ElevenLabs to completely prevent 429 rate limits on free keys
elevenlabs_semaphore = threading.Semaphore(1)

_eleven_key_idx = 0
_eleven_key_lock = threading.Lock()

def _run_elevenlabs_tts(text, byte_stream, cache_file):
    """Uses ElevenLabs turbo-v2.5 for fast and highly emotional TTS."""
    global _eleven_key_idx
    
    keys = [os.getenv(f"ELEVEN_API_KEY_{i}") for i in range(1, 5)]
    voice_ids = [os.getenv(f"ELEVEN_VOICE_ID_{i}") for i in range(1, 5)]
    
    valid = [(k, v) for k, v in zip(keys, voice_ids) if k and v]
    if not valid:
        print("[TTS] No ElevenLabs keys configured.")
        byte_stream.put(None)
        return
        
    with _eleven_key_lock:
        api_key, voice_id = valid[_eleven_key_idx]
        _eleven_key_idx = (_eleven_key_idx + 1) % len(valid)
    
    try:
        url = f"https://api.elevenlabs.io/v1/text-to-speech/{voice_id}/stream?optimize_streaming_latency=4"
        
        headers = {
            "xi-api-key": api_key,
            "Content-Type": "application/json"
        }
        
        payload = {
            "text": text,
            "model_id": "eleven_turbo_v2_5",
            "output_format": "pcm_24000"
        }
        
        with elevenlabs_semaphore:
            response = elevenlabs_session.post(url, headers=headers, json=payload, stream=True)
            if response.status_code == 429:
                time.sleep(0.5)
                response = elevenlabs_session.post(url, headers=headers, json=payload, stream=True)
            response.raise_for_status()
            
            full_audio = b""
            for chunk in response.iter_content(chunk_size=4096):
                if sm.interrupt_flag:
                    break
                if chunk:
                    byte_stream.put(chunk)
                    full_audio += chunk
                    
            byte_stream.put(None)
            
            if not sm.interrupt_flag and full_audio:
                try:
                    with open(cache_file, "wb") as f:
                        f.write(full_audio)
                except Exception:
                    pass
                    
    except Exception as e:
        print(f"[ELEVENLABS TTS ERROR] {e}")
        byte_stream.put(None)


# ============================================================
# ENGINE 4: DEEPGRAM (ULTRA-LOW LATENCY, STREAMING)
# ============================================================

import requests
import threading
import time

deepgram_session = requests.Session()
deepgram_semaphore = threading.Semaphore(4)

def _run_deepgram_tts(text, byte_stream, cache_file):
    """Uses Deepgram Aura TTS. Extremely fast streaming with high quality."""
    DEEPGRAM_API_KEY = os.getenv("DEEPGRAM_API_KEY")
    if not DEEPGRAM_API_KEY:
        print("[TTS] No Deepgram key configured.")
        byte_stream.put(None)
        return
        
    try:
        url = f"https://api.deepgram.com/v1/speak?model=aura-asteria-en"
        headers = {
            "Authorization": f"Token {DEEPGRAM_API_KEY}",
            "Content-Type": "application/json"
        }
        
        with deepgram_semaphore:
            # Use persistent session to eliminate TLS handshake latency on subsequent TTS calls
            response = deepgram_session.post(url, headers=headers, json={"text": text}, stream=True)
            
            # Simple retry mechanism for 429 rate limits
            if response.status_code == 429:
                time.sleep(0.5)
                response = deepgram_session.post(url, headers=headers, json={"text": text}, stream=True)
                
            response.raise_for_status()
            
            full_audio = b""
            for chunk in response.iter_content(chunk_size=4096):
                if sm.interrupt_flag:
                    break
                if chunk:
                    byte_stream.put(chunk)
                    full_audio += chunk
                    
            byte_stream.put(None) # EOF
            
            if not sm.interrupt_flag and full_audio:
                try:
                    with open(cache_file, "wb") as f:
                        f.write(full_audio)
                except Exception:
                    pass
                
    except Exception as e:
        print(f"[DEEPGRAM TTS ERROR] {e}")
        byte_stream.put(None)

# ============================================================
# ENGINE 5: GEMINI (NATIVE AUDIO, PARALLEL)
# ============================================================

import json
import base64

gemini_session = requests.Session()
adapter = requests.adapters.HTTPAdapter(pool_connections=10, pool_maxsize=10)
gemini_session.mount('https://', adapter)
# Heavy parallelization allowed
gemini_semaphore = threading.Semaphore(10)

def _run_gemini_tts(text, byte_stream, cache_file):
    API_KEY = os.getenv("GEMINI_API_KEY")
    if not API_KEY:
        print("[TTS] No Gemini API Key configured.")
        byte_stream.put(None)
        return

    url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.0-flash-exp:streamGenerateContent?alt=sse&key={API_KEY}"
    
    payload = {
        "contents": [{
            "role": "user",
            "parts": [{"text": f"Speak exactly this text: '{text}'. Do not add any conversational text."}]
        }],
        "generationConfig": {
            "responseModalities": ["AUDIO"],
            "speechConfig": {
                "voiceConfig": {
                    "prebuiltVoiceConfig": {
                        "voiceName": "Puck"
                    }
                }
            }
        }
    }
    
    try:
        with gemini_semaphore:
            response = gemini_session.post(url, json=payload, stream=True)
            response.raise_for_status()
            
            full_audio = b""
            for line in response.iter_lines():
                if sm.interrupt_flag:
                    break
                if not line:
                    continue
                decoded_line = line.decode('utf-8')
                if decoded_line.startswith("data: "):
                    data_str = decoded_line[6:]
                    if data_str == "[DONE]" or data_str.strip() == "":
                        continue
                    try:
                        chunk_json = json.loads(data_str)
                        if "candidates" in chunk_json:
                            for cand in chunk_json["candidates"]:
                                if "content" in cand and "parts" in cand["content"]:
                                    for part in cand["content"]["parts"]:
                                        if "inlineData" in part:
                                            # Decode base64 PCM 24kHz
                                            audio_bytes = base64.b64decode(part["inlineData"]["data"])
                                            byte_stream.put(audio_bytes)
                                            full_audio += audio_bytes
                    except json.JSONDecodeError:
                        pass
                        
            byte_stream.put(None)
            
            if not sm.interrupt_flag and full_audio:
                try:
                    with open(cache_file, "wb") as f:
                        f.write(full_audio)
                except Exception:
                    pass
    except Exception as e:
        print(f"[GEMINI TTS ERROR] {e}")
        byte_stream.put(None)


# ============================================================
# ENGINE 6: CARTESIA (ULTRA-LOW LATENCY WEBSOCKET)
# ============================================================

import websocket
import uuid

cartesia_ws = None
cartesia_ws_lock = threading.Lock()
cartesia_ws_ready = threading.Event()
cartesia_send_lock = threading.Lock()
cartesia_streams_lock = threading.Lock()
cartesia_synthesis_semaphore = threading.Semaphore(1)
cartesia_streams = {} # context_id -> queue.Queue()

def _close_cartesia_streams():
    with cartesia_streams_lock:
        streams = list(cartesia_streams.values())
        cartesia_streams.clear()

    for stream_queue in streams:
        stream_queue.put(None)

def cartesia_ws_listener():
    global cartesia_ws
    while True:
        cartesia_ws_ready.wait()
        ws = cartesia_ws
        try:
            msg = ws.recv()
            if not msg:
                continue
            resp = json.loads(msg)
            ctx = resp.get("context_id")
            if not ctx:
                continue

            with cartesia_streams_lock:
                q = cartesia_streams.get(ctx)
            if q is None:
                continue

            if resp.get("type") == "chunk":
                audio_bytes = base64.b64decode(resp["data"])
                from Core.latency import tracker
                tracker.mark_checkpoint_once("First TTS Audio Chunk")
                q.put(audio_bytes)
            elif resp.get("type") == "error":
                print(f"[CARTESIA TTS ERROR] {resp.get('message', 'Unknown error')}")
                q.put(None)
            elif resp.get("type") == "done":
                q.put(b"")
        except Exception:
            with cartesia_ws_lock:
                if cartesia_ws is ws:
                    cartesia_ws = None
                    cartesia_ws_ready.clear()
                    _close_cartesia_streams()

threading.Thread(target=cartesia_ws_listener, daemon=True).start()

def _ensure_cartesia_ws():
    global cartesia_ws
    with cartesia_ws_lock:
        if cartesia_ws is None or not cartesia_ws.connected:
            API_KEY = os.getenv("CARTESIA_API_KEY")
            if not API_KEY:
                return None
            ws_url = "wss://api.cartesia.ai/tts/websocket"
            try:
                cartesia_ws = websocket.create_connection(
                    ws_url,
                    header=[
                        f"Authorization: Bearer {API_KEY}",
                        "Cartesia-Version: 2026-03-01"
                    ],
                    timeout=10
                )
                # The socket stays open between utterances. A receive timeout
                # would tear it down during ordinary pauses in conversation.
                cartesia_ws.settimeout(None)
                cartesia_ws_ready.set()
            except Exception:
                cartesia_ws = None
                cartesia_ws_ready.clear()
    return cartesia_ws

def _kitten_cache(text):
    engine = f"{kitten_tts.MODEL_ID}_int8_{KITTEN_TTS_VOICE.casefold()}"
    return CACHE_DIR / (hashlib.md5(f"{text}_{engine}".encode()).hexdigest()+".f32le")


def _warm_kitten_tts():
    try:
        kitten_tts.warm_up(KITTEN_TTS_VOICE)
        for phrase in ("Checking that.", "On it."):
            path = _kitten_cache(phrase)
            if not path.exists():
                audio = b"".join(kitten_tts.pcm_chunks(phrase, KITTEN_TTS_VOICE, lambda: state.SPEAKING))
                if audio and not state.SPEAKING:
                    with NamedTemporaryFile(dir=path.parent, delete=False) as temp:
                        temp.write(audio)
                    Path(temp.name).replace(path)
    except Exception as error:
        print(f"[KITTEN TTS ERROR] Warm-up failed: {error}")


def warm_local_voice():
    if TTS_ENGINE == "kitten":
        threading.Thread(target=_warm_kitten_tts, daemon=True, name="kitten-warmup").start()


if voice_backend() == "legacy" and TTS_ENGINE == "cartesia":
    threading.Thread(target=_ensure_cartesia_ws, daemon=True).start()
elif voice_backend() == "legacy":
    warm_local_voice()

def _run_cartesia_tts(text, byte_stream, cache_file, stream_id, continuations):
    if not os.getenv("CARTESIA_API_KEY"):
        print("[TTS] No Cartesia API Key configured.")
        return

    with cartesia_synthesis_semaphore:
        if stream_id != state.CURRENT_STREAM_ID or sm.interrupt_flag:
            return
        ws = _ensure_cartesia_ws()
        if not ws:
            return

        ctx_id = str(uuid.uuid4())
        local_q = queue.Queue()
        with cartesia_streams_lock:
            if stream_id != state.CURRENT_STREAM_ID or sm.interrupt_flag:
                return
            cartesia_streams[ctx_id] = local_q

        payload = {
            "model_id": "sonic-3.5",
            "voice": {"mode": "id", "id": "db6b0ed5-d5d3-463d-ae85-518a07d3c2b4"},  # Skylar
            "output_format": {"container": "raw", "encoding": "pcm_s16le", "sample_rate": 24000},
            "language": "en",
            "context_id": ctx_id,
        }
        finished = threading.Event()

        def send(transcript, more):
            with cartesia_send_lock:
                if finished.is_set() or sm.interrupt_flag or stream_id != state.CURRENT_STREAM_ID:
                    return False
                ws.send(json.dumps({**payload, "transcript": transcript, "continue": more}))
                return True

        def send_continuations():
            try:
                while not finished.is_set():
                    try:
                        part = continuations.get(timeout=0.1)
                    except queue.Empty:
                        continue
                    if not send(part or "", part is not None) or part is None:
                        return
            except Exception as error:
                print(f"[CARTESIA TTS ERROR] {error}")
                local_q.put(None)

        full_audio = bytearray() if cache_file is not None else None
        complete = False
        try:
            streaming = continuations is not None
            if streaming:
                # Start with the opening phrase as soon as it arrives.
                payload["max_buffer_delay_ms"] = 0
            if not send(text + " " if streaming else text, streaming):
                return
            if streaming:
                threading.Thread(target=send_continuations, daemon=True).start()

            while stream_id == state.CURRENT_STREAM_ID and not sm.interrupt_flag:
                try:
                    chunk = local_q.get(timeout=15)
                except queue.Empty:
                    print("[CARTESIA TTS ERROR] Timed out waiting for audio.")
                    break
                if not chunk:
                    complete = chunk == b""
                    break
                byte_stream.put(chunk)
                if full_audio is not None:
                    full_audio.extend(chunk)

            if complete and full_audio and stream_id == state.CURRENT_STREAM_ID and not sm.interrupt_flag:
                cache_file.write_bytes(full_audio)
        except Exception as error:
            print(f"[CARTESIA TTS ERROR] {error}")
        finally:
            finished.set()
            if not complete:
                with cartesia_send_lock:
                    try:
                        ws.send(json.dumps({"context_id": ctx_id, "cancel": True}))
                    except Exception:
                        pass
            with cartesia_streams_lock:
                cartesia_streams.pop(ctx_id, None)


# ============================================================
# MAIN TTS FUNCTION & EMERGENCY STOP
# ============================================================

def _run_kitten_tts(text, byte_stream, cache_file, stream_id):
    def cancelled():
        return sm.interrupt_flag or stream_id != state.CURRENT_STREAM_ID

    audio = bytearray() if cache_file is not None else None
    for chunk in kitten_tts.pcm_chunks(text, KITTEN_TTS_VOICE, cancelled):
        byte_stream.put(chunk)
        if audio is not None:
            audio.extend(chunk)

    if audio and not cancelled():
        temporary = NamedTemporaryFile(dir=cache_file.parent, delete=False)
        path = Path(temporary.name)
        try:
            with temporary:
                temporary.write(audio)
            path.replace(cache_file)
        finally:
            path.unlink(missing_ok=True)


def stop_speaking():
    """Immediately halts any active speech synthesis and audio playback."""
    sm.trigger_interrupt()
    if live_voice is not None and not collecting_task_speech():
        live_voice.cancel()
    state.CURRENT_STREAM_ID += 1
    state.AUDIO_IS_PLAYING = False
    state.SPEAKING = False
    state.MIC_MUTED = False
    state.INTERRUPT_LISTENING = False

    try:
        from voice.pipeline import speech_queue
        with speech_queue.mutex:
            speech_queue.unfinished_tasks -= len(speech_queue.queue)
            speech_queue.queue.clear()
            if not speech_queue.unfinished_tasks:
                speech_queue.all_tasks_done.notify_all()
    except Exception:
        pass

    with audio_queue.mutex:
        audio_queue.queue.clear()

    _close_cartesia_streams()


def speak_audio(text, pause_ms=0, *, continuations=None, prefer_live=True):
    if capture_task_speech(text):
        return
    if prefer_live and live_voice is not None:
        live_voice.announce(text)
        return
    text = verbalize_quantities(text)
    if not text.strip():
        return

    stream_id = state.CURRENT_STREAM_ID

    # Mark as speaking
    state.MIC_MUTED = True
    state.INTERRUPT_LISTENING = True
    state.SPEAKING = True

    global active_tts_tasks
    with tts_lock:
        active_tts_tasks += 1

    if TTS_ENGINE == "deepgram":
        engine_tag = "deepgram_mp3"
        format_flag = "mp3"
    elif TTS_ENGINE == "elevenlabs":
        engine_tag = "elevenlabs_pcm24"
        format_flag = "s16le_24000"
    elif TTS_ENGINE == "gemini":
        engine_tag = "gemini_pcm24"
        format_flag = "s16le_24000"
    elif TTS_ENGINE == "cartesia":
        engine_tag = "cartesia_sonic35_pcm24"
        format_flag = "s16le_24000"
    elif TTS_ENGINE == "kitten":
        engine_tag = f"{kitten_tts.MODEL_ID}_int8_{KITTEN_TTS_VOICE.casefold()}"
        format_flag = "f32le"
    else:
        engine_tag = TTS_ENGINE
        format_flag = "mp3"

    cache_file = None
    if continuations is None:
        key_hash = hashlib.md5(f"{text}_{engine_tag}".encode()).hexdigest()
        cache_file = CACHE_DIR / f"{key_hash}.{format_flag}"

    # Reserve the playback position before synthesis workers start.
    byte_stream = queue.Queue()
    playback = (byte_stream, pause_ms, cache_file, format_flag)

    def tts_worker():
        global active_tts_tasks
        try:
            if stream_id != state.CURRENT_STREAM_ID or sm.interrupt_flag:
                byte_stream.put(None)
                return

            if cache_file is not None and cache_file.exists():
                data = cache_file.read_bytes()
                chunk_size = 4096
                for i in range(0, len(data), chunk_size):
                    byte_stream.put(data[i:i+chunk_size])
                byte_stream.put(None)
                return

            if TTS_ENGINE == "elevenlabs":
                _run_elevenlabs_tts(text, byte_stream, cache_file)
            elif TTS_ENGINE == "gemini":
                _run_gemini_tts(text, byte_stream, cache_file)
            elif TTS_ENGINE == "cartesia":
                try:
                    _run_cartesia_tts(text, byte_stream, cache_file, stream_id, continuations)
                finally:
                    byte_stream.put(None)
            elif TTS_ENGINE == "kitten":
                _run_kitten_tts(text, byte_stream, cache_file, stream_id)
                byte_stream.put(None)
            else:
                _run_deepgram_tts(text, byte_stream, cache_file)

        except Exception as e:
            print("[TTS WORKER ERROR]", e)
            byte_stream.put(None)

        finally:
            with tts_lock:
                active_tts_tasks -= 1

            if active_tts_tasks == 0 and audio_queue.empty() and not getattr(state, "AUDIO_IS_PLAYING", False):
                state.MIC_MUTED = False
                state.SPEAKING = False
                state.INTERRUPT_LISTENING = False
                if sm.current == AgentState.SPEAKING:
                    if getattr(sm, "handoff_to_sleep", False):
                        sm.transition(AgentState.SLEEPING)
                        sm.handoff_to_sleep = False
                    elif getattr(sm, "waiting_for_followup", False):
                        sm.transition(AgentState.LISTENING)
                    elif not getattr(sm, "pipeline_active", False):
                        sm.transition(AgentState.LISTENING)
                state.LAST_SPOKEN_TIME = time.time()

    from Core.latency import tracker
    tracker.mark_checkpoint_once("First TTS Submit")
    if TTS_ENGINE == "kitten":
        # Playback and synthesis must agree on order. A later sentence must
        # never take the model lock while the player waits for the opening.
        with _kitten_submit_lock:
            audio_queue.put(playback)
            if cache_file and cache_file.exists():
                tts_worker()
            else:
                _kitten_worker.submit(tts_worker)
    else:
        audio_queue.put(playback)
        threading.Thread(target=tts_worker, daemon=True).start()
