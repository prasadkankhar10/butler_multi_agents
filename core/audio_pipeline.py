import os
import time
import queue
import threading
import wave
import logging
import asyncio
import numpy as np
import sounddevice as sd
import requests

logger = logging.getLogger("AudioPipeline")

# Try importing winsound (Windows only) and pyttsx3 (for offline fallback)
try:
    import winsound
except ImportError:
    winsound = None
    logger.warning("winsound not available. Speech playback might be limited on non-Windows platforms.")

try:
    import pyttsx3
except ImportError:
    pyttsx3 = None
    logger.warning("pyttsx3 not installed. Offline SAPI5 TTS fallback disabled.")

class SileroVADLocal:
    """Helper to run Silero VAD locally via ONNXRuntime."""
    def __init__(self, model_path="silero_vad.onnx"):
        self.model_path = model_path
        self.session = None
        self.state = np.zeros((2, 1, 128), dtype=np.float32)
        self.download_model_if_needed()
        self.init_onnx()

    def download_model_if_needed(self):
        if not os.path.exists(self.model_path):
            logger.info("Downloading Silero VAD ONNX model (approx 1.8MB)...")
            url = "https://github.com/snakers4/silero-vad/raw/master/src/silero_vad/data/silero_vad.onnx"
            try:
                r = requests.get(url, timeout=15)
                r.raise_for_status()
                with open(self.model_path, "wb") as f:
                    f.write(r.content)
                logger.info("VAD model downloaded successfully.")
            except Exception as e:
                logger.error(f"Failed to download Silero VAD model: {e}. Falling back to Energy VAD.")

    def init_onnx(self):
        if not os.path.exists(self.model_path):
            return
        try:
            import onnxruntime as ort
            # Run on CPU, disable telemetry to save startup speed
            opts = ort.SessionOptions()
            opts.log_severity_level = 3
            self.session = ort.InferenceSession(self.model_path, sess_options=opts, providers=["CPUExecutionProvider"])
            logger.info("Silero VAD ONNX Session initialized.")
        except Exception as e:
            logger.error(f"Failed to initialize ONNXRuntime for VAD: {e}. Falling back to Energy VAD.")

    def reset_states(self):
        self.state = np.zeros((2, 1, 128), dtype=np.float32)

    def is_speech(self, frame_np):
        """
        frame_np must be float32 1D array of 512 samples at 16kHz.
        Returns speech probability between 0 and 1.
        """
        if self.session is None:
            return 0.0
            
        try:
            # Ensure shape is (1, 512)
            input_data = np.expand_dims(frame_np, axis=0).astype(np.float32)
            sr = np.array([16000], dtype=np.int64)
            
            inputs = {
                "input": input_data,
                "sr": sr,
                "state": self.state
            }
            
            out, new_state = self.session.run(None, inputs)
            self.state = new_state
            return out[0][0]
        except Exception as e:
            logger.error(f"VAD model run error: {e}")
            return 0.0



class AudioPipeline:
    def __init__(self, api_manager, wake_word="jarvis", voice="en-US-GuyNeural"):
        self.api_manager = api_manager
        self.wake_word = wake_word.strip().lower()
        self.voice = voice
        
        self.audio_queue = queue.Queue()
        self.is_listening = True
        self.is_speaking = False
        self.recording_thread = None
        self.processing_thread = None
        self.stream = None
        
        # Audio configuration
        self.sample_rate = 16000
        self.frame_size = 512  # VAD requires 512, 1024, or 1536 for 16kHz
        
        # VAD status
        self.vad_local = SileroVADLocal()
        
        self.tts_queue = queue.Queue()
        self.tts_thread = threading.Thread(target=self._tts_worker, daemon=True)
        self.tts_thread.start()
        
        # Callback for final processed texts
        self.text_callback = None
        
        # Callback for raw transcription feedback
        self.transcript_callback = None
        
        # Callback for VAD recording state notifications
        self.vad_callback = None
        
        # Waveform listener callback for UI rendering
        self.waveform_callback = None
        
        # SAPI5 TTS engine initialization
        self.sapi_engine = None
        if pyttsx3:
            try:
                self.sapi_engine = pyttsx3.init()
                self.sapi_engine.setProperty('rate', 170)
            except Exception as e:
                logger.error(f"SAPI5 init error: {e}")

        # Paths for speech models
        self.models_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "models"))
        self.whisper_model = None
        self.kokoro = None

        # Start loading speech models in the background to boot server instantly
        threading.Thread(target=self._initialize_speech_models, daemon=True).start()

        # Dedicated STT worker to avoid CTranslate2 OpenMP crashes from dynamic threads
        self.stt_queue = queue.Queue()
        self.stt_worker = threading.Thread(target=self._stt_worker_loop, daemon=True)
        self.stt_worker.start()
        
        # Run global file cleaner to delete leftover files from previous sessions
        self._cleanup_temp_files()
        
        # Start listening immediately (leverages Cloud APIs before local models are ready)
        self.start_listening()
        
    def _cleanup_temp_files(self):
        """Delete any leftover temporary audio files."""
        import glob
        for pattern in ["temp_tts_*.wav", "temp_tts_*.mp3", "temp_edge_*.mp3", "temp_input*.wav"]:
            for f in glob.glob(pattern):
                try:
                    os.remove(f)
                except: pass

    def _stt_worker_loop(self):
        """Dedicated thread to process STT sequentially, preventing CTranslate2 crashes."""
        while True:
            try:
                buffer_frames = self.stt_queue.get()
                if buffer_frames is None:
                    break
                self._handle_speech_segment(buffer_frames)
            except Exception as e:
                logger.error(f"Error in STT worker loop: {e}")

    def _initialize_speech_models(self):
        try:
            logger.info("Initializing Local Speech Models (Faster-Whisper, Kokoro, Piper)...")
            os.makedirs(self.models_dir, exist_ok=True)
            
            # 1. Faster-Whisper
            from faster_whisper import WhisperModel
            logger.info("Loading Faster-Whisper small model...")
            self.whisper_model = WhisperModel("small", device="cpu", compute_type="int8")
            logger.info("Faster-Whisper initialized.")
            
            # 2. Kokoro-ONNX
            kokoro_model_path = os.path.join(self.models_dir, "kokoro-v1.0.int8.onnx")
            kokoro_voices_path = os.path.join(self.models_dir, "voices-v1.0.bin")
            
            self._download_if_needed(
                "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/kokoro-v1.0.int8.onnx",
                kokoro_model_path
            )
            self._download_if_needed(
                "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/voices-v1.0.bin",
                kokoro_voices_path
            )
            
            from kokoro_onnx import Kokoro
            self.kokoro = Kokoro(kokoro_model_path, kokoro_voices_path)
            logger.info("Kokoro-ONNX initialized.")
            
            # 3. Piper Setup
            piper_dir = os.path.join(self.models_dir, "piper")
            os.makedirs(piper_dir, exist_ok=True)
            piper_zip = os.path.join(self.models_dir, "piper_windows_amd64.zip")
            piper_exe = os.path.join(piper_dir, "piper", "piper.exe")
            
            self._download_if_needed(
                "https://github.com/rhasspy/piper/releases/download/2023.11.14-2/piper_windows_amd64.zip",
                piper_zip
            )
            if not os.path.exists(piper_exe):
                import zipfile
                logger.info(f"Extracting Piper zip to {piper_dir}...")
                with zipfile.ZipFile(piper_zip, 'r') as zip_ref:
                    zip_ref.extractall(piper_dir)
                    
            piper_voice = os.path.join(piper_dir, "en_US-lessac-medium.onnx")
            piper_voice_json = os.path.join(piper_dir, "en_US-lessac-medium.onnx.json")
            
            self._download_if_needed(
                "https://huggingface.co/rhasspy/piper-voices/resolve/v1.0.0/en/en_US/lessac/medium/en_US-lessac-medium.onnx",
                piper_voice
            )
            self._download_if_needed(
                "https://huggingface.co/rhasspy/piper-voices/resolve/v1.0.0/en/en_US/lessac/medium/en_US-lessac-medium.onnx.json",
                piper_voice_json
            )
            
            logger.info("Local Speech models initialization complete.")
        except Exception as e:
            logger.error(f"Error initializing local speech models: {e}")

    def _download_if_needed(self, url, local_path):
        if os.path.exists(local_path):
            return
        logger.info(f"Downloading {url} to {local_path}...")
        os.makedirs(os.path.dirname(local_path), exist_ok=True)
        response = requests.get(url, stream=True)
        response.raise_for_status()
        with open(local_path, 'wb') as f:
            for chunk in response.iter_content(chunk_size=8192):
                if chunk:
                    f.write(chunk)
        logger.info(f"Finished downloading {local_path}.")

    def register_text_callback(self, callback):
        self.text_callback = callback

    def register_transcript_callback(self, callback):
        self.transcript_callback = callback

    def register_vad_callback(self, callback):
        self.vad_callback = callback

    def register_waveform_callback(self, callback):
        self.waveform_callback = callback

    def start_listening(self):
        self.is_listening = True
        self.is_speaking = False
        
        if self.stream is None:
            # Load input device from config
            device_index = self.api_manager.config.get("voice", {}).get("input_device_index", None)
            if device_index is not None:
                try:
                    device_index = int(device_index)
                except (ValueError, TypeError):
                    device_index = None

            # Find WASAPI default device as one of the fallback options
            wasapi_default_device = None
            try:
                for idx, api in enumerate(sd.query_hostapis()):
                    if "WASAPI" in api["name"].upper():
                        wasapi_default_device = api["default_input_device"]
                        logger.info(f"WASAPI host API found, default input: device {wasapi_default_device}")
                        break
            except Exception as e:
                logger.warning(f"Could not enumerate host APIs: {e}")

            # Build the fallback chain:
            # 1. User-configured device (highest priority)
            # 2. WASAPI default input (modern API, works on Windows 11)
            # 3. System default (last resort)
            attempt_list = []
            if device_index is not None:
                attempt_list.append(device_index)
            if wasapi_default_device is not None and wasapi_default_device not in attempt_list:
                attempt_list.append(wasapi_default_device)
            attempt_list.append(None)  # system default

            stream_opened = False
            for attempt_device in attempt_list:
                if stream_opened:
                    break
                try:
                    if attempt_device is not None:
                        dev_info = sd.query_devices(attempt_device)
                        sr = int(dev_info["default_samplerate"])
                        ch = min(2, int(dev_info.get("max_input_channels", 1)))
                        bs = max(512, int(sr * 0.032))
                        dev_name = str(dev_info["name"])[:50]
                    else:
                        sr, ch, bs = 16000, 1, 512
                        dev_name = "system default"

                    self.stream = sd.InputStream(
                        samplerate=sr,
                        channels=ch,
                        dtype="float32",
                        callback=self._audio_input_callback,
                        blocksize=bs,
                        device=attempt_device,
                    )
                    self.stream.start()
                    self.device_samplerate = sr
                    self.device_channels = ch
                    self.blocksize = bs
                    logger.info(f"Microphone stream STARTED on device {attempt_device} '{dev_name}' ({sr}Hz, {ch}ch, block={bs})")
                    stream_opened = True
                except Exception as e:
                    logger.warning(f"Stream open failed for device {attempt_device}: {e}")
                    self.stream = None

            if not stream_opened:
                logger.error("All microphone open attempts failed. Voice input is disabled.")

        if self.processing_thread is None or not self.processing_thread.is_alive():
            self.processing_thread = threading.Thread(target=self._process_audio_loop, daemon=True)
            self.processing_thread.start()
            logger.info("Audio processing thread started.")




    def stop_listening(self):
        self.is_listening = False
        if self.stream:
            try:
                self.stream.stop()
                self.stream.close()
            except Exception as e:
                logger.error(f"Error closing audio stream: {e}")
            self.stream = None
            
        if self.processing_thread and self.processing_thread.is_alive():
            try:
                self.processing_thread.join(timeout=1.5)
            except Exception as e:
                logger.error(f"Error joining processing thread: {e}")
        # CRITICAL: Reset to None so start_listening() will spawn a new thread
        self.processing_thread = None
        logger.info("Audio capture stopped.")

    def get_diagnostic_info(self):
        """Returns current audio pipeline diagnostic state for API inspection."""
        return {
            "is_listening": self.is_listening,
            "is_speaking": self.is_speaking,
            "stream_active": self.stream is not None and self.stream.active,
            "processing_thread_alive": self.processing_thread is not None and self.processing_thread.is_alive(),
            "whisper_loaded": self.whisper_model is not None,
            "kokoro_loaded": self.kokoro is not None,
            "vad_loaded": self.vad_local.session is not None,
            "last_rms": getattr(self, '_last_rms', 0.0),
            "last_vad_prob": getattr(self, '_last_vad_prob', 0.0),
        }

    def _audio_input_callback(self, indata, frames, time_info, status):
        """This is called for each audio block from sounddevice."""
        if status:
            logger.warning(f"Sounddevice input status warning: {status}")
        if self.is_listening:
            # Downmix to mono if multi-channel
            if indata.ndim > 1 and indata.shape[1] > 1:
                mono_data = np.mean(indata, axis=1).astype(np.float32)
            else:
                mono_data = indata.flatten().astype(np.float32)

            # Always resample to exactly 16000Hz, 512-sample chunks for VAD.
            # Silero VAD requires EXACTLY 512 samples at 16kHz.
            native_sr = getattr(self, "device_samplerate", 16000)
            target_sr = 16000
            target_block = 512

            if native_sr != target_sr:
                # Calculate how many 512-sample blocks fit in this input block
                n_output_samples = int(len(mono_data) * target_sr / native_sr)
                if n_output_samples >= target_block:
                    indices = np.linspace(0, len(mono_data) - 1, n_output_samples)
                    resampled = np.interp(indices, np.arange(len(mono_data)), mono_data).astype(np.float32)
                else:
                    resampled = mono_data  # too short, use as-is
            else:
                resampled = mono_data

            # Split into 512-sample chunks (VAD requirement)
            for start in range(0, len(resampled) - target_block + 1, target_block):
                chunk = resampled[start:start + target_block]
                self.audio_queue.put(chunk)

            # Apply gain and send amplitude to waveform callback (for visual UI only)
            if self.waveform_callback:
                gain = self.api_manager.config.get("voice", {}).get("mic_gain", 1.0)
                amplitude = float(np.max(np.abs(resampled))) * gain
                self.waveform_callback(min(amplitude, 1.0))


    def _process_audio_loop(self):
        """Monitors incoming audio queue, runs VAD, and aggregates speech segments."""
        logger.info("Running VAD monitoring loop...")
        
        speaking_state = False
        speech_buffer = []
        import collections
        pre_speech_buffer = collections.deque(maxlen=15) # Keep last ~0.48s of audio to catch first syllables
        silence_frames = 0
        silence_warning_counter = 0
        diag_log_counter = 0  # For periodic RMS/VAD diagnostics
        
        # Parameters for timing
        # 16000 samples/sec. Frame size is 512 samples.
        # So 1 frame = 512 / 16000 = 0.032 seconds = 32ms.
        max_silence_frames = 45  # approx 1.44 seconds of silence to trigger end-of-speech
        speech_min_frames = 6    # ignore sounds shorter than 190ms
        
        # Energy threshold VAD parameters (as fallback)
        energy_threshold = 0.03 # RMS value
        
        while self.is_listening:
            try:
                # Retrieve audio block (wait 100ms max)
                try:
                    frame = self.audio_queue.get(timeout=0.1)
                except queue.Empty:
                    continue
                
                frame_1d = frame.flatten()
                
                # Compute RMS for diagnostics
                rms = float(np.sqrt(np.mean(frame_1d**2)))
                self._last_rms = rms
                
                # Check for absolute silence warning
                if rms < 0.0001:
                    silence_warning_counter += 1
                    if silence_warning_counter >= 150:  # ~5 seconds of silence
                        logger.warning("AUDIO WARNING: Microphone is capturing absolute silence. Check mic mute or Windows Privacy Settings > Microphone > Desktop app access.")
                        silence_warning_counter = 0
                else:
                    silence_warning_counter = 0
                
                # 1. Determine speech presence
                is_speech_frame = False
                vad_prob = 0.0
                if self.vad_local.session:
                    vad_prob = float(self.vad_local.is_speech(frame_1d))
                    self._last_vad_prob = vad_prob
                    threshold = self.api_manager.config.get("voice", {}).get("vad_threshold", 0.5)
                    energy_threshold = 0.012
                    
                    if getattr(self, "is_speaking", False):
                        # Strict threshold during TTS playback to ignore speaker echo
                        threshold = 0.90
                        energy_threshold = 0.15
                        
                    is_speech_frame = (vad_prob > threshold)
                    
                    # Energy-based fallback: if Silero consistently gives near-zero prob 
                    # but RMS indicates real audio, fall back to energy detection.
                    # This handles mic types not well-modeled by Silero.
                    if not is_speech_frame and rms > energy_threshold:
                        is_speech_frame = True
                        if vad_prob < 0.01:  # Silero seems non-functional for this mic
                            vad_prob = rms   # Use RMS as surrogate probability for logging
                else:
                    # Pure energy fallback when VAD not loaded
                    energy_threshold = 0.012
                    if getattr(self, "is_speaking", False):
                        energy_threshold = 0.15
                    is_speech_frame = (rms > energy_threshold)
                    self._last_vad_prob = rms


                
                # Periodic diagnostic logging every ~3 seconds (100 frames)
                diag_log_counter += 1
                if diag_log_counter >= 100:
                    diag_log_counter = 0
                    threshold = self.api_manager.config.get("voice", {}).get("vad_threshold", 0.5)
                    logger.info(f"[AUDIO DIAG] RMS={rms:.5f} VAD_prob={vad_prob:.3f} threshold={threshold:.2f} speaking_state={speaking_state} queue_size={self.audio_queue.qsize()}")

                if not speaking_state:
                    pre_speech_buffer.append(frame_1d)

                if is_speech_frame:
                    if getattr(self, "is_speaking", False):
                        logger.warning("VAD: Voice Barge-in detected! Interrupting AI speech...")
                        self.interrupt_speech()
                        while not self.tts_queue.empty():
                            try: self.tts_queue.get_nowait()
                            except queue.Empty: break

                    if not speaking_state:
                        # User started speaking
                        logger.info(f"VAD: Voice detected! (RMS={rms:.4f} prob={vad_prob:.3f}) Recording speech...")
                        speaking_state = True
                        speech_buffer = list(pre_speech_buffer)
                        self.vad_local.reset_states()
                        if self.vad_callback:
                            try:
                                self.vad_callback("recording")
                            except Exception:
                                pass
                    
                    speech_buffer.append(frame_1d)
                    silence_frames = 0
                else:
                    if speaking_state:
                        # User is speaking but frame is silent
                        speech_buffer.append(frame_1d)
                        silence_frames += 1
                        
                        if silence_frames >= max_silence_frames:
                            # Silence timeout: User finished speaking
                            logger.info("VAD: Silence detected. Speech segment ended.")
                            speaking_state = False
                            if self.vad_callback:
                                try:
                                    self.vad_callback("processing")
                                except Exception:
                                    pass
                            
                            # Process the speech buffer if it meets minimum length
                            if len(speech_buffer) >= speech_min_frames:
                                self.stt_queue.put(speech_buffer.copy())
                            else:
                                logger.info("VAD: Ignored audio snippet (too short).")
                                if self.vad_callback:
                                    try:
                                        self.vad_callback("listening")
                                    except Exception:
                                        pass
                            
                            speech_buffer = []
                            silence_frames = 0
                            self.vad_local.reset_states()
            except Exception as e:
                logger.error(f"Error in audio processing loop: {e}")

    def _handle_speech_segment(self, buffer_frames):
        """Saves speech segment to temp wav, sends to STT, check wake-word."""
        try:
            # Convert frames to float32 numpy array
            audio_data = np.concatenate(buffer_frames)
            
            # Apply mic gain for better STT quality
            # Use dynamic peak normalization instead of hard clipping to preserve speech fidelity
            gain = self.api_manager.config.get("voice", {}).get("mic_gain", 1.0)
            audio_data = audio_data * gain
            max_amp = np.max(np.abs(audio_data))
            if max_amp > 1.0:
                audio_data = audio_data / max_amp
            audio_data = audio_data.astype(np.float32)
            
            # Convert to 16-bit PCM integer WAV format for Whisper
            pcm_data = (audio_data * 32767).astype(np.int16)

            import time
            temp_wav = f"temp_input_{int(time.time()*1000)}.wav"
            try:
                import wave
                with wave.open(temp_wav, "wb") as wf:
                    wf.setnchannels(1)
                    wf.setsampwidth(2) # 2 bytes = 16-bit
                    wf.setframerate(self.sample_rate)
                    wf.writeframes(pcm_data.tobytes())
                    
                transcription = None
                
                # 1. Try Groq STT (Online Primary)
                try:
                    logger.info("Transcribing audio using Groq Whisper API (Primary)...")
                    transcription = self.api_manager.transcribe_audio_groq(temp_wav)
                except Exception as e:
                    logger.warning(f"Groq STT failed: {e}. Falling back to Gemini STT...")
                    
                # 2. Try Gemini Native Audio (Online Secondary)
                if not transcription:
                    try:
                        logger.info("Transcribing audio using Gemini Native Audio (Secondary)...")
                        transcription = self.api_manager.transcribe_audio_gemini(temp_wav)
                    except Exception as e:
                        logger.warning(f"Gemini STT failed: {e}. Falling back to Local Offline Whisper...")
                        
                # 3. Try Local Faster-Whisper (Offline Fallback)
                if not transcription:
                    if self.whisper_model:
                        logger.info("Transcribing audio using Local Faster-Whisper (Fallback)...")
                        segments, info = self.whisper_model.transcribe(temp_wav, beam_size=5)
                        transcription = "".join([segment.text for segment in segments])
                    else:
                        logger.error("No STT engine available!")
                        transcription = ""
                        
                logger.info(f"Final Transcription: '{transcription}'")
                
                # Clean up temp file
                if os.path.exists(temp_wav):
                    os.remove(temp_wav)
                    
                # Filter empty results
                if not transcription.strip():
                    return
                    
                # Invoke transcript callback so the UI/system shows what was heard
                if self.transcript_callback:
                    try:
                        self.transcript_callback(transcription.strip())
                    except Exception as e:
                        logger.error(f"Error calling transcript callback: {e}")

                # Process text command
                text_lower = transcription.lower()
                
                # Check if we should execute the command (enforces wake word if configured)
                should_execute = False
                if not self.wake_word:
                    should_execute = True
                elif self.wake_word in text_lower:
                    should_execute = True
                    
                if should_execute and self.text_callback:
                    # Strip wake word for cleaner prompt processing
                    clean_text = transcription
                    if self.wake_word and self.wake_word in text_lower:
                        import re
                        match = re.search(rf'\b{self.wake_word}\b', text_lower)
                        if match:
                            start_idx = match.end()
                            # Re-slice original string preserving case
                            clean_text = transcription[start_idx:].strip().lstrip(',.?! ')
                            if not clean_text:
                                clean_text = "Yes?" # Default response to just wake word
                    
                    # Fire callback in a separate thread to not block recording loop
                    threading.Thread(target=self.text_callback, args=(clean_text,), daemon=True).start()
            except Exception as e:
                logger.error(f"Error processing speech segment: {e}")
        finally:
            # Always reset VAD state back to listening
            if hasattr(self, "vad_callback") and self.vad_callback:
                try:
                    self.vad_callback("listening")
                except Exception:
                    pass

    def interrupt_speech(self):
        """Immediately stop any current speech playback and clear pending queues."""
        self.is_speaking = False
        self.interrupted = True
        
        # Clear all pending messages from the main TTS queue so older responses are abandoned
        while not self.tts_queue.empty():
            try:
                self.tts_queue.get_nowait()
            except queue.Empty:
                break
        
        
        # Stop winsound
        if winsound:
            try:
                winsound.PlaySound(None, winsound.SND_PURGE)
            except: pass
            
        # Stop MP3 via MCI
        if hasattr(self, "active_player_alias") and self.active_player_alias:
            try:
                import ctypes
                ctypes.windll.winmm.mciSendStringW(f'stop {self.active_player_alias}', None, 0, 0)
            except: pass

    # --- Text To Speech (TTS) ---
    def speak(self, text, voice=None):
        """Enqueue text to be spoken by the TTS worker."""
        if not text:
            return
        logger.info(f"Speaking request enqueued: {text}")
        self.tts_queue.put((text, voice))

    def _tts_worker(self):
        """Background thread that pulls from tts_queue and speaks sequentially."""
        while True:
            item = self.tts_queue.get()
            if item is None:
                break
            text, voice = item
            
            self.interrupted = False
            self.is_speaking = True
            self.active_player = None
            
            logger.info(f"TTS Worker playing: {text}")
            self.is_speaking = True
            self.interrupted = False
            self.active_player_alias = None
            
            voice_str = voice or self.voice
            
            import re
            # Clean text for TTS: convert smart quotes, remove markdown, and strip emojis
            clean_text = text.replace('\u2018', "'").replace('\u2019', "'").replace('\u201c', '"').replace('\u201d', '"')
            clean_text = re.sub(r'[*_#~`|\[\]()]', '', clean_text)
            clean_text = clean_text.encode('ascii', 'ignore').decode('ascii')
            
            is_local = voice_str.startswith("kokoro:") or voice_str.startswith("piper:")
            
            # If using Edge-TTS (cloud), ALWAYS synthesize in a single shot because it guarantees zero gaps and downloads instantly!
            # If using local Kokoro/Piper, only do single-shot if the text is short.
            if not is_local or len(clean_text) < 60:
                try:
                    if voice_str.startswith("kokoro:"):
                        voice_profile = voice_str.split(":", 1)[1]
                        self._speak_kokoro(clean_text, voice_profile)
                    elif voice_str.startswith("piper:"):
                        voice_profile = voice_str.split(":", 1)[1] if ":" in voice_str else "en_US-lessac-medium"
                        self._speak_piper(clean_text, voice_profile)
                    else:
                        import asyncio
                        loop = asyncio.new_event_loop()
                        loop.run_until_complete(self._speak_edge_tts(clean_text, voice_str))
                        loop.close()
                    self.is_speaking = False
                    continue
                except Exception as e:
                    logger.error(f"Single-shot speech failed: {e}. Falling back to prefetch streamer...")

            # For longer text or fallback: prefetch sentence-by-sentence in a background thread to eliminate any gap!
            # Split on punctuation or newlines so bulleted lists and long paragraphs are properly streamed
            sentences = re.split(r'(?<=[.!?:\n])\s+', clean_text)
            sentences = [s.strip() for s in sentences if s.strip() and len(s.strip()) > 1]
            
            audio_queue = queue.Queue()
            
            def prefetch_worker():
                for idx, sentence in enumerate(sentences):
                    if not getattr(self, "is_speaking", False):
                        break
                    try:
                        thread_id = threading.get_ident()
                        
                        if voice_str.startswith("kokoro:"):
                            voice_profile = voice_str.split(":", 1)[1]
                            import soundfile as sf
                            temp_wav = f"temp_tts_stream_{thread_id}_{idx}.wav"
                            samples, sample_rate = self.kokoro.create(sentence, voice=voice_profile, speed=1.0, lang="en-us")
                            sf.write(temp_wav, samples, sample_rate)
                            audio_queue.put((temp_wav, "wav", idx))
                            
                        elif voice_str.startswith("piper:") or voice_str == "piper":
                            voice_profile = voice_str.split(":", 1)[1] if ":" in voice_str else "en_US-lessac-medium"
                            piper_exe = os.path.join(self.models_dir, "piper", "piper", "piper.exe")
                            voice_path = os.path.join(self.models_dir, "piper", f"{voice_profile}.onnx")
                            temp_wav = f"temp_tts_stream_{thread_id}_{idx}.wav"
                            
                            import subprocess
                            p = subprocess.Popen(
                                [piper_exe, "--model", voice_path, "--output_file", temp_wav],
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True
                            )
                            p.communicate(input=sentence)
                            audio_queue.put((temp_wav, "wav", idx))
                            
                        else:
                            # Edge-TTS (Save to MP3)
                            import edge_tts
                            temp_mp3 = f"temp_tts_stream_{thread_id}_{idx}.mp3"
                            selected_voice = voice_str
                            if selected_voice.startswith("kokoro:") or selected_voice.startswith("piper:"):
                                selected_voice = "en-US-GuyNeural"
                                
                            # Edge TTS async communicator
                            async def run_edge_save():
                                communicate = edge_tts.Communicate(sentence, selected_voice)
                                await communicate.save(temp_mp3)
                                
                            loop = asyncio.new_event_loop()
                            loop.run_until_complete(run_edge_save())
                            loop.close()
                            audio_queue.put((temp_mp3, "mp3", idx))
                            
                    except Exception as e:
                        logger.error(f"Prefetch failed for '{sentence}': {e}")
                        audio_queue.put((sentence, "sapi", idx))
                        
                # Put None to signal end of stream
                audio_queue.put((None, None, -1))

            # Start prefetching in a background thread
            threading.Thread(target=prefetch_worker, daemon=True).start()

            # Playback loop (consumes from queue and plays sequentially)
            mp3_player = None
            last_spoken_idx = -1
            
            while self.is_speaking and not getattr(self, "interrupted", False):
                try:
                    queue_item = audio_queue.get(timeout=30.0)
                    audio_file, media_type, s_idx = queue_item
                    
                    if audio_file is None:
                        break # Finished all sentences
                    
                    if getattr(self, "interrupted", False):
                        break
                    
                    last_spoken_idx = s_idx
                    
                    if media_type == "wav":
                        if winsound and os.path.exists(audio_file):
                            winsound.PlaySound(audio_file, winsound.SND_FILENAME)
                            
                        if os.path.exists(audio_file):
                            try:
                                os.remove(audio_file)
                            except Exception:
                                pass
                    elif media_type == "mp3":
                        if os.path.exists(audio_file):
                            import ctypes
                            mci = ctypes.windll.winmm.mciSendStringW
                            alias = f"mp3_{id(self)}_{int(time.time()*1000)}"
                            self.active_player_alias = alias
                            
                            mci(f'open "{os.path.abspath(audio_file)}" alias {alias}', None, 0, 0)
                            mci(f'play {alias}', None, 0, 0)
                            
                            buf = ctypes.create_unicode_buffer(256)
                            while not getattr(self, "interrupted", False):
                                mci(f'status {alias} mode', buf, 255, 0)
                                if buf.value == "stopped" or buf.value == "":
                                    break
                                time.sleep(0.05)
                                
                            mci(f'close {alias}', None, 0, 0)
                            self.active_player_alias = None
                            
                            try:
                                os.remove(audio_file)
                            except Exception:
                                pass
                    elif media_type == "sapi":
                        self._speak_sapi(audio_file)
                        
                except queue.Empty:
                    logger.warning("Speech playback timed out waiting for synthesized sentence.")
                    break
                except Exception as e:
                    logger.error(f"Playback loop exception: {e}")
                    break
                    
            # Cleanup: If interrupted, drain the prefetch queue and delete unplayed temp files
            while not audio_queue.empty():
                try:
                    queue_item = audio_queue.get_nowait()
                    if queue_item[0] and os.path.exists(queue_item[0]):
                        try:
                            os.remove(queue_item[0])
                        except: pass
                except queue.Empty:
                    break
                    
            if getattr(self, "interrupted", False) and last_spoken_idx >= 0:
                unspoken = " ".join(sentences[last_spoken_idx:])
                self.unspoken_text = unspoken
                logger.info(f"Captured unspoken text due to interrupt: {self.unspoken_text}")
                
            self.is_speaking = False

    def _speak_kokoro(self, text, voice_profile):
        if not self.kokoro:
            logger.warning("Kokoro-ONNX model not loaded. Falling back to SAPI5.")
            self._speak_sapi(text)
            return
            
        import soundfile as sf
        thread_id = threading.get_ident()
        temp_wav = f"temp_tts_{thread_id}.wav"
        
        try:
            # Generate speech
            samples, sample_rate = self.kokoro.create(text, voice=voice_profile, speed=1.0, lang="en-us")
            sf.write(temp_wav, samples, sample_rate)
            
            # Play WAV natively using winsound
            if winsound and os.path.exists(temp_wav):
                winsound.PlaySound(temp_wav, winsound.SND_FILENAME)
        finally:
            if os.path.exists(temp_wav):
                try:
                    os.remove(temp_wav)
                except Exception:
                    pass

    def _speak_piper(self, text, voice_profile):
        piper_exe = os.path.join(self.models_dir, "piper", "piper", "piper.exe")
        voice_path = os.path.join(self.models_dir, "piper", f"{voice_profile}.onnx")
        
        if not os.path.exists(piper_exe) or not os.path.exists(voice_path):
            logger.warning("Piper files not fully loaded. Falling back to SAPI5.")
            self._speak_sapi(text)
            return
            
        thread_id = threading.get_ident()
        temp_wav = f"temp_tts_{thread_id}.wav"
        
        try:
            import subprocess
            p = subprocess.Popen(
                [piper_exe, "--model", voice_path, "--output_file", temp_wav],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True
            )
            stdout, stderr = p.communicate(input=text)
            
            if winsound and os.path.exists(temp_wav) and os.path.getsize(temp_wav) > 0:
                winsound.PlaySound(temp_wav, winsound.SND_FILENAME)
            else:
                logger.error(f"Piper execution error: {stderr}")
                self._speak_sapi(text)
        finally:
            if os.path.exists(temp_wav):
                try:
                    os.remove(temp_wav)
                except Exception:
                    pass

    async def _speak_edge_tts(self, text, voice=None):
        import edge_tts
        thread_id = threading.get_ident()
        temp_tts_mp3 = f"temp_tts_{thread_id}.mp3"
        
        selected_voice = voice or self.voice
        if selected_voice.startswith("kokoro:") or selected_voice.startswith("piper:"):
            selected_voice = "en-US-GuyNeural" # reset if invalid
            
        # Omit 'format' parameter to avoid Communiciate constructor error
        communicate = edge_tts.Communicate(text, selected_voice)
        await communicate.save(temp_tts_mp3)
        
        # Play the MP3 using MCI
        if os.path.exists(temp_tts_mp3):
            import ctypes
            mci = ctypes.windll.winmm.mciSendStringW
            alias = f"edge_mp3_{id(self)}_{int(time.time()*1000)}"
            self.active_player_alias = alias
            
            mci(f'open "{os.path.abspath(temp_tts_mp3)}" alias {alias}', None, 0, 0)
            mci(f'play {alias}', None, 0, 0)
            
            buf = ctypes.create_unicode_buffer(256)
            while not getattr(self, "interrupted", False):
                mci(f'status {alias} mode', buf, 255, 0)
                if buf.value == "stopped" or buf.value == "":
                    break
                time.sleep(0.05)
                
            mci(f'close {alias}', None, 0, 0)
            self.active_player_alias = None
        
        # Clean up
        if os.path.exists(temp_tts_mp3):
            try:
                os.remove(temp_tts_mp3)
            except Exception:
                pass

    def _speak_sapi(self, text):
        if self.sapi_engine:
            try:
                self.sapi_engine.say(text)
                self.sapi_engine.runAndWait()
            except Exception as e:
                logger.error(f"SAPI5 execution failed: {e}")
        else:
            logger.error("No TTS system initialized.")

            
import re # Make sure regex is imported for wake-word slicing
