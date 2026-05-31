import os
import json
import logging
import asyncio
import uvicorn
import threading

from fastapi import FastAPI, WebSocket, WebSocketDisconnect, Request
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from core.api_manager import APIManager
from core.agent_system import AgentSystem, SupervisorAgent
from agents.memory_agent import MemoryAgent
from agents.coding_agent import CodingAgent
from agents.assistant_agent import AssistantAgent
from agents.social_agent import SocialAgent
from core.audio_pipeline import AudioPipeline
from core.telegram_bot import TelegramBot
from core.main_hall import MainHall

from contextlib import asynccontextmanager

# Configure logging
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(name)s - %(levelname)s - %(message)s')
logger = logging.getLogger("ButlerMain")

# Also write logs to a local file for diagnostics
try:
    file_handler = logging.FileHandler("app.log", mode="w", encoding="utf-8")
    file_handler.setFormatter(logging.Formatter('%(asctime)s - %(name)s - %(levelname)s - %(message)s'))
    logging.getLogger().addHandler(file_handler)
    logger.info("Local app.log file handler initialized.")
except Exception as e:
    logger.error(f"Failed to initialize file logger: {e}")

# Suppress noisy warnings from espeak/phonemizer libraries
logging.getLogger("phonemizer").setLevel(logging.ERROR)

@asynccontextmanager
async def lifespan(app: FastAPI):
    global main_loop
    main_loop = asyncio.get_event_loop()
    
    # Start Telegram Bot
    telegram_bot.start()
    # Start Main Hall idle monitor
    main_hall.start()
    
    logger.info("Butler OS Lifespan initialized. Background services active.")
    yield
    
    # Clean up on shutdown
    audio_pipeline.stop_listening()
    telegram_bot.stop()
    main_hall.stop()
    logger.info("Butler OS Lifespan completed. Background services terminated.")

app = FastAPI(title="Butler Agents Backend", lifespan=lifespan)

# Enable CORS for Electron app access
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Shared State
api_manager = APIManager()
agent_system = AgentSystem()

def apply_agent_voices():
    agent_voices = api_manager.config.get("agent_voices", {})
    for name, agent in agent_system.agents.items():
        if name in agent_voices:
            agent.voice = agent_voices[name]
            logger.info(f"Assigned voice '{agent.voice}' to agent {name}")

supervisor = SupervisorAgent(api_manager)
memory_agent = MemoryAgent(api_manager)
coding_agent = CodingAgent(api_manager)
assistant_agent = AssistantAgent(api_manager)
social_agent = SocialAgent(api_manager)

# Register agents to the broker
agent_system.register_agent(supervisor)
agent_system.register_agent(memory_agent)
agent_system.register_agent(coding_agent)
agent_system.register_agent(assistant_agent)
agent_system.register_agent(social_agent)

# Apply custom agent voices
apply_agent_voices()

# Initialize Audio Pipeline
# Read voice settings from config
config = api_manager.config
wake_word = config.get("voice", {}).get("wake_word", "jarvis")
voice_tts = config.get("voice", {}).get("tts_voice", "en-US-GuyNeural")
audio_pipeline = AudioPipeline(api_manager, wake_word=wake_word, voice=voice_tts)

# Register audio pipeline to agent system broker
agent_system.audio_pipeline = audio_pipeline

# Initialize Main Hall
main_hall = MainHall(agent_system, audio_pipeline)

# Active WebSocket connections
active_connections = set()
main_loop = None

async def broadcast_ws_message(message_dict):
    """Utility to broadcast JSON updates to all connected frontends."""
    if not active_connections:
        return
    
    dead_connections = set()
    for websocket in active_connections:
        try:
            await websocket.send_json(message_dict)
        except Exception:
            dead_connections.add(websocket)
            
    for dead in dead_connections:
        active_connections.remove(dead)

# Waveform callback
def on_waveform_amplitude(amplitude):
    """Pushes audio mic volume to frontend over WebSockets."""
    if main_loop and main_loop.is_running():
        asyncio.run_coroutine_threadsafe(
            broadcast_ws_message({"type": "waveform", "amplitude": amplitude}),
            main_loop
        )

# Agent message log listener
def on_agent_message(log_entry):
    """Pushes agent communication logs to frontend over WebSockets."""
    if main_loop and main_loop.is_running():
        asyncio.run_coroutine_threadsafe(
            broadcast_ws_message({"type": "chat_log", "data": log_entry}),
            main_loop
        )

# Register events
audio_pipeline.register_waveform_callback(on_waveform_amplitude)
agent_system.register_listener(on_agent_message)

# Direct command executor
def execute_user_command(text_command):
    """Core function to route user query to Supervisor, speak result, and refresh main hall activity."""
    # Send message to supervisor (this will automatically speak the response using the answering agent's voice)
    response = agent_system.send_message(sender_name="User", recipient_name="Supervisor", content=text_command)
    
    main_hall.update_activity(user_text=text_command, supervisor_response=response)
    
    return response

# Handle voice commands in pipeline
def on_voice_command(text_command):
    logger.info(f"[Voice Command Heard]: {text_command}")
    execute_user_command(text_command)

audio_pipeline.register_text_callback(on_voice_command)

# Handle raw transcription feedback in pipeline
def on_transcript_heard(transcription):
    logger.info(f"[Raw Transcript Heard]: {transcription}")
    if main_loop and main_loop.is_running():
        asyncio.run_coroutine_threadsafe(
            broadcast_ws_message({"type": "hearing", "text": transcription}),
            main_loop
        )

# Handle VAD state changes in pipeline
def on_vad_state_change(state):
    if main_loop and main_loop.is_running():
        asyncio.run_coroutine_threadsafe(
            broadcast_ws_message({"type": "vad_state", "state": state}),
            main_loop
        )

audio_pipeline.register_transcript_callback(on_transcript_heard)
audio_pipeline.register_vad_callback(on_vad_state_change)

# Initialize Telegram Bot
telegram_token = config.get("telegram", {}).get("bot_token", "")
telegram_bot = TelegramBot(telegram_token, execute_user_command, memory_agent)

# FastAPI WebSocket Endpoint
@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    await websocket.accept()
    active_connections.add(websocket)
    logger.info("Frontend WebSocket connected.")
    try:
        while True:
            # Keep socket alive and receive any UI triggers
            data = await websocket.receive_text()
            # If UI wants to trigger something (like push-to-talk release)
            data_dict = json.loads(data)
            if data_dict.get("type") == "user_message":
                text = data_dict.get("text", "")
                threading.Thread(target=execute_user_command, args=(text,), daemon=True).start()
    except WebSocketDisconnect:
        active_connections.discard(websocket)
        logger.info("Frontend WebSocket disconnected.")
    except Exception as e:
        logger.error(f"WebSocket error: {e}")
        active_connections.discard(websocket)

# FastAPI REST Endpoints
class ChatMessage(BaseModel):
    message: str

@app.post("/api/chat")
def post_chat(msg: ChatMessage):
    # Process chat in background thread so HTTP response is returned immediately if talking takes time,
    # or run it synchronously to return output. Let's run it in a thread and return the response.
    # To return the response to the UI, we can execute it directly.
    response = execute_user_command(msg.message)
    return {"response": response}

@app.post("/api/trigger_hall")
def trigger_hall():
    success = main_hall.trigger_hall_manually()
    return {"triggered": success}

@app.get("/api/status")
def get_status():
    return {
        "is_listening": audio_pipeline.is_listening,
        "is_speaking": audio_pipeline.is_speaking,
        "wake_word": audio_pipeline.wake_word,
        "active_agents": {name: {"role": a.role, "personality": a.personality} for name, a in agent_system.agents.items()}
    }

@app.post("/api/toggle_mic")
def toggle_mic():
    if audio_pipeline.is_listening:
        audio_pipeline.stop_listening()
        return {"is_listening": False}
    else:
        audio_pipeline.start_listening()
        return {"is_listening": True}

@app.get("/api/knowledge-graph")
def get_knowledge_graph():
    return memory_agent.store.get_full_graph()

@app.delete("/api/knowledge-graph/edge")
async def delete_kg_edge(request: Request):
    data = await request.json()
    memory_agent.store.delete_kg_edge(data.get("source"), data.get("target"), data.get("relation"))
    return {"status": "success"}

@app.get("/api/memories/semantic")
def get_semantic_memories():
    return memory_agent.store.get_all_semantic_memories()

@app.delete("/api/memories/semantic/{mem_id}")
def delete_semantic_memory(mem_id: int):
    memory_agent.store.delete_semantic_memory(mem_id)
    return {"status": "success"}

@app.put("/api/memories/semantic/{mem_id}")
async def update_semantic_memory(mem_id: int, request: Request):
    data = await request.json()
    new_content = data.get("content")
    if not new_content:
        return {"error": "Content is required"}
        
    embedding = api_manager.generate_embedding(new_content)
    if embedding:
        memory_agent.store.update_semantic_memory(mem_id, new_content, embedding)
        # Push through passive learning to potentially extract new KG nodes
        import threading
        threading.Thread(target=agent_system.agents["Supervisor"].extract_kg_triples, args=(f"[MANUAL UI EDIT]: {new_content}", "Acknowledged. Fact updated."), daemon=True).start()
        return {"status": "success"}
    return {"error": "Failed to generate embedding"}

@app.get("/api/personas/{agent_name}")
def get_persona(agent_name: str):
    file_path = os.path.join("personas", f"{agent_name}.md")
    if os.path.exists(file_path):
        with open(file_path, "r", encoding="utf-8") as f:
            return {"content": f.read()}
    return {"content": ""}

@app.post("/api/personas/{agent_name}")
async def save_persona(agent_name: str, request: Request):
    data = await request.json()
    content = data.get("content", "")
    file_path = os.path.join("personas", f"{agent_name}.md")
    with open(file_path, "w", encoding="utf-8") as f:
        f.write(content)
    return {"status": "success"}

@app.post("/api/memories/semantic")
async def add_semantic_memory(request: Request):
    data = await request.json()
    content = data.get("content")
    if not content:
        return {"error": "Content is required"}
    
    # Generate Embedding and Save
    embedding = api_manager.generate_embedding(content)
    if embedding:
        memory_agent.store.save_memory("conversation_fact", content, embedding)
        # Push through passive learning to update Knowledge Graph globally
        import threading
        # We spoof a generic User->Agent response to trigger the extractor
        threading.Thread(target=agent_system.agents["Supervisor"].extract_kg_triples, args=(f"[MANUAL UI INJECTION]: {content}", "Acknowledged. Fact integrated."), daemon=True).start()
        return {"status": "success"}
    return {"error": "Failed to generate embedding"}

@app.get("/api/config")
def get_config():
    api_manager.load_config()
    return api_manager.config

@app.get("/api/audio_devices")
def get_audio_devices():
    try:
        import sounddevice as sd
        devices = sd.query_devices()
        host_apis = sd.query_hostapis()
        
        # Find WASAPI host API index (modern Windows audio API, works with Python)
        wasapi_idx = None
        for i, api in enumerate(host_apis):
            if "WASAPI" in api["name"].upper():
                wasapi_idx = i
                break

        default_input = sd.default.device[0]
        input_devices = []
        for i, dev in enumerate(devices):
            if dev['max_input_channels'] <= 0:
                continue
            api_name = host_apis[dev['hostapi']]['name'] if dev['hostapi'] < len(host_apis) else "Unknown"
            clean_name = str(dev['name']).encode('utf-8', 'ignore').decode('utf-8')
            # Mark WASAPI devices prominently - these are the only ones that work
            is_wasapi = (dev['hostapi'] == wasapi_idx)
            input_devices.append({
                "index": i,
                "name": clean_name,
                "channels": dev['max_input_channels'],
                "sample_rate": dev['default_samplerate'],
                "is_default": (i == default_input),
                "host_api": api_name,
                "is_wasapi": is_wasapi,
            })
        # Sort: WASAPI devices first, then others
        input_devices.sort(key=lambda d: (0 if d["is_wasapi"] else 1, d["index"]))
        return {"devices": input_devices, "wasapi_hostapi_index": wasapi_idx}
    except Exception as e:
        logger.error(f"Error querying audio devices: {e}")
        return {"devices": [], "error": str(e)}


@app.post("/api/config")
def save_config(new_config: dict):
    with open("config.json", "w") as f:
        json.dump(new_config, f, indent=2)
    api_manager.load_config()
    # Re-initialize telegram if token changed
    global telegram_bot
    telegram_bot.stop()
    new_token = new_config.get("telegram", {}).get("bot_token", "")
    telegram_bot = TelegramBot(new_token, execute_user_command, memory_agent)
    telegram_bot.start()
    
    # Re-initialize voice and microphone stream
    audio_pipeline.stop_listening()
    audio_pipeline.wake_word = new_config.get("voice", {}).get("wake_word", "jarvis").strip().lower()
    audio_pipeline.voice = new_config.get("voice", {}).get("tts_voice", "en-US-GuyNeural")
    audio_pipeline.start_listening()
    
    # Re-apply custom agent voices
    apply_agent_voices()
    
    return {"status": "success", "config": new_config}

@app.get("/api/logs")
def get_logs():
    return {"logs": agent_system.message_logs}

@app.get("/api/audio_diagnostic")
def get_audio_diagnostic():
    """Returns real-time audio pipeline state for debugging voice input issues."""
    try:
        info = audio_pipeline.get_diagnostic_info()
        # Also include current config values for reference
        voice_config = api_manager.config.get("voice", {})
        info["config_vad_threshold"] = voice_config.get("vad_threshold", 0.5)
        info["config_mic_gain"] = voice_config.get("mic_gain", 1.0)
        info["config_input_device"] = voice_config.get("input_device_index", None)
        return info
    except Exception as e:
        return {"error": str(e)}



if __name__ == "__main__":
    # Start backend server on local loopback
    port = api_manager.config.get("system", {}).get("port", 8000)
    logger.info(f"Starting backend FastAPI server on port {port}...")
    uvicorn.run(app, host="127.0.0.1", port=port)
