import json
import time
import os
import random
import logging
from google import genai
from google.genai import types
from google.genai.errors import APIError
from groq import Groq

# Configure logging
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(name)s - %(levelname)s - %(message)s')
logger = logging.getLogger("APIManager")

class APIManager:
    def __init__(self, config_path="config.json"):
        self.config_path = config_path
        self.load_config()
        self.gemini_key_index = 0
        self.groq_key_index = 0
        
    def load_config(self):
        try:
            with open(self.config_path, "r") as f:
                self.config = json.load(f)
            self.gemini_keys = self.config.get("api_keys", {}).get("gemini", [])
            self.groq_keys = self.config.get("api_keys", {}).get("groq", [])
            logger.info(f"Loaded {len(self.gemini_keys)} Gemini keys and {len(self.groq_keys)} Groq keys.")
        except Exception as e:
            logger.error(f"Failed to load config: {e}")
            self.gemini_keys = []
            self.groq_keys = []
            self.config = {}

    def get_gemini_client(self):
        if not self.gemini_keys:
            raise ValueError("No Gemini API keys configured.")
        # Get active key
        key = self.gemini_keys[self.gemini_key_index]
        return genai.Client(api_key=key)

    def rotate_gemini_key(self):
        if len(self.gemini_keys) > 1:
            self.gemini_key_index = (self.gemini_key_index + 1) % len(self.gemini_keys)
            logger.warning(f"Gemini API key rotated. New index: {self.gemini_key_index}")
        else:
            logger.warning("Only one Gemini API key configured. Cannot rotate, waiting 5 seconds.")
            time.sleep(5)

    def get_groq_client(self):
        if not self.groq_keys:
            raise ValueError("No Groq API keys configured.")
        key = self.groq_keys[self.groq_key_index]
        return Groq(api_key=key)

    def rotate_groq_key(self):
        if len(self.groq_keys) > 1:
            self.groq_key_index = (self.groq_key_index + 1) % len(self.groq_keys)
            logger.warning(f"Groq API key rotated. New index: {self.groq_key_index}")
        else:
            logger.warning("Only one Groq API key configured. Cannot rotate, waiting 5 seconds.")
            time.sleep(5)

    def generate_with_gemini(self, prompt, system_instruction=None, model="gemini-2.5-flash", json_mode=False, google_search=False, retries=5):
        for attempt in range(retries):
            try:
                client = self.get_gemini_client()
                config = {}
                if json_mode:
                    config["response_mime_type"] = "application/json"
                if system_instruction:
                    config["system_instruction"] = system_instruction
                if google_search:
                    config["tools"] = [{"google_search": {}}]
                
                # google-genai SDK usage: client.models.generate_content
                response = client.models.generate_content(
                    model=model,
                    contents=prompt,
                    config=types.GenerateContentConfig(**config) if config else None
                )
                return response.text
            except Exception as e:
                error_msg = str(e)
                logger.error(f"Gemini generation error (Attempt {attempt+1}/{retries}): {error_msg}")
                # Check for rate limit or auth issues
                if "429" in error_msg and "Quota exceeded" in error_msg:
                    logger.error("Gemini Quota Exceeded. Failing fast to Groq immediately.")
                    break  # Break out of retries to immediately fall back to Groq
                
                self.rotate_gemini_key()
                time.sleep(1)

        
        # If all Gemini retries fail, try Groq as fallback
        logger.error("All Gemini keys failed. Falling back to Groq.")
        return self.generate_with_groq(prompt, system_instruction, model="llama-3.3-70b-versatile", json_mode=json_mode, retries=retries)

    def generate_with_groq(self, prompt, system_instruction=None, model="llama-3.3-70b-versatile", json_mode=False, retries=5):

        for attempt in range(retries):
            try:
                client = self.get_groq_client()
                messages = []
                if system_instruction:
                    messages.append({"role": "system", "content": system_instruction})
                messages.append({"role": "user", "content": prompt})
                
                response_format = {"type": "json_object"} if json_mode else None
                
                completion = client.chat.completions.create(
                    model=model,
                    messages=messages,
                    response_format=response_format
                )
                return completion.choices[0].message.content
            except Exception as e:
                logger.error(f"Groq generation error (Attempt {attempt+1}/{retries}): {e}")
                self.rotate_groq_key()
                time.sleep(1)
                
        # If all Groq retries fail, try Gemini as fallback
        logger.error("All Groq keys failed. Falling back to Gemini.")
        return self.generate_with_gemini(prompt, system_instruction, model="gemini-2.5-flash", json_mode=json_mode, retries=retries)

    def transcribe_audio_groq(self, audio_file_path, retries=3):
        """Transcribe audio using Groq's Whisper API."""
        for attempt in range(retries):
            try:
                client = self.get_groq_client()
                with open(audio_file_path, "rb") as file:
                    translation = client.audio.transcriptions.create(
                        file=(os.path.basename(audio_file_path), file.read()),
                        model="whisper-large-v3",
                        response_format="text"
                    )
                    return translation
            except Exception as e:
                logger.error(f"Groq STT error (Attempt {attempt+1}/{retries}): {e}")
                self.rotate_groq_key()
                time.sleep(1)
        raise Exception("All Groq keys failed for STT.")

    def transcribe_audio_gemini(self, audio_file_path, retries=3):
        """Transcribe audio using Gemini's native audio multimodal API."""
        for attempt in range(retries):
            try:
                client = self.get_gemini_client()
                audio_file = client.files.upload(file=audio_file_path)
                
                response = client.models.generate_content(
                    model='gemini-2.5-flash',
                    contents=[audio_file, "Please transcribe this audio accurately. Output ONLY the raw transcription in its original language, with absolutely no conversational filler or markdown tags."]
                )
                
                # Cleanup the uploaded file
                try:
                    client.files.delete(name=audio_file.name)
                except: pass
                
                if response and response.text:
                    return response.text.strip()
            except Exception as e:
                logger.error(f"Gemini STT error (Attempt {attempt+1}/{retries}): {e}")
                self.rotate_gemini_key()
                time.sleep(1)
        raise Exception("All Gemini keys failed for STT.")

    def generate_embedding(self, text, retries=5):
        """Generate text embedding using Gemini's gemini-embedding-2 model."""
        for attempt in range(retries):
            try:
                client = self.get_gemini_client()
                response = client.models.embed_content(
                    model="gemini-embedding-2",
                    contents=text
                )

                # Google GenAI SDK returns embeddings list, select first element values
                if hasattr(response, 'embeddings') and len(response.embeddings) > 0:
                    return response.embeddings[0].values
                elif hasattr(response, 'embedding') and hasattr(response.embedding, 'values'):
                    return response.embedding.values
                else:
                    logger.error(f"Unknown embedding response format: {response}")
            except Exception as e:
                logger.error(f"Gemini embedding error (Attempt {attempt+1}/{retries}): {e}")
                self.rotate_gemini_key()
                time.sleep(1)
        return []

