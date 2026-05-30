import logging
import time
import random
import threading
from core.agent_system import AgentSystem
from core.audio_pipeline import AudioPipeline

logger = logging.getLogger("MainHall")

class MainHall:
    def __init__(self, agent_system: AgentSystem, audio_pipeline: AudioPipeline):
        self.agent_system = agent_system
        self.audio_pipeline = audio_pipeline
        self.last_user_activity = time.time()
        self.last_user_text = None
        self.last_supervisor_response = None
        
        self.is_running = False
        self.monitor_thread = None
        self.speaking_lock = threading.Lock()
        
        self.idle_timeout = 60.0
        self.chatter_chance = 0.15
        self.check_interval = 30.0
        
        self.hall_active = False
        self.interrupted_flag = False

    def start(self):
        self.is_running = True
        self.monitor_thread = threading.Thread(target=self._monitor_loop, daemon=True, name="MainHallMonitor")
        self.monitor_thread.start()
        logger.info("Main Hall idle chatter monitor active.")

    def stop(self):
        self.is_running = False

    def update_activity(self, user_text=None, supervisor_response=None):
        self.last_user_activity = time.time()
        if user_text:
            self.last_user_text = user_text
        if supervisor_response:
            self.last_supervisor_response = supervisor_response
            
        if self.hall_active:
            self.interrupted_flag = True

    def trigger_hall_manually(self):
        if not self.hall_active:
            logger.info("Manually triggering Main Hall conversation...")
            threading.Thread(target=self._run_hall_conversation, daemon=True).start()
            return True
        return False

    def _monitor_loop(self):
        while self.is_running:
            time.sleep(self.check_interval)
            now = time.time()
            elapsed = now - self.last_user_activity
            
            if elapsed < self.idle_timeout or self.audio_pipeline.is_speaking or self.hall_active:
                continue
                
            if random.random() < self.chatter_chance:
                logger.info(f"System idle for {elapsed:.1f}s. Triggering Main Hall conversation...")
                threading.Thread(target=self._run_hall_conversation, daemon=True).start()

    def _wait_and_check_interrupt(self):
        """Pauses the hall if the user or supervisor is talking. Returns True if an interruption occurred."""
        was_interrupted = self.interrupted_flag
        
        while self.audio_pipeline.is_speaking or (time.time() - self.last_user_activity < 3.0):
            time.sleep(0.5)
            was_interrupted = True
            
        self.interrupted_flag = False
        return was_interrupted

    def _run_hall_conversation(self):
        if not self.speaking_lock.acquire(blocking=False):
            return
            
        self.hall_active = True
        self.interrupted_flag = False
        self.last_user_text = None
        self.last_supervisor_response = None
        
        try:
            available_agents = [name for name in self.agent_system.agents.keys() if name not in ("Supervisor", "MemoryAgent")]
            if not available_agents: return

            # 1. Fetch initial topic
            topic = "What is the most exciting unknown in computer science right now?"
            try:
                profile_context = ""
                if "MemoryAgent" in self.agent_system.agents:
                    prof = self.agent_system.agents["MemoryAgent"].store.get_all_profile()
                    if prof:
                        profile_context = ", ".join([f"{k}: {v}" for k, v in prof.items()])
                        
                if profile_context:
                    topic_res = self.agent_system.send_message("MainHall", "MemoryAgent", f"Based on this user profile: {profile_context}, suggest a single thought-provoking conversation topic for the agents in the hall. Return only the topic string. Do not use JSON.")
                else:
                    categories = ["philosophy", "science", "daily life", "food", "psychology", "art", "space exploration", "the future of humanity"]
                    chosen_cat = random.choice(categories)
                    topic_res = self.agent_system.send_message("MainHall", "SocialAgent", f"Give me a single-sentence thought-provoking prompt about {chosen_cat}. No greetings.")
                    
                if topic_res and "Error" not in topic_res:
                    topic = topic_res.strip('"')
            except Exception as e:
                logger.error(f"Error fetching topic: {e}")

            hall_history = []
            current_speaker = random.choice(available_agents)
            initial_prompt = f"We are in the Main Hall discussing: '{topic}'. Please share your opening thoughts."
            
            import re
            
            while self.is_running:
                if self._wait_and_check_interrupt():
                    pass # User interrupted, wait_and_check_interrupt already handled the pausing
                
                # Token Compression / Summarization
                if len(hall_history) >= 5:
                    logger.info("[Main Hall] Compressing history (Summarizing)...")
                    summarizer = random.choice(available_agents)
                    history_text = "\n".join([f"{h['agent']}: {h['message']}" for h in hall_history])
                    
                    # --- Background Persona Evolution (Silent) ---
                    try:
                        persona_prompt = (
                            "Analyze this conversation transcript and determine if any agent exhibited a NEW distinct personality quirk, interest, strong opinion, or inside joke. "
                            "If so, extract it. Return JSON format:\n"
                            "{\"evolved_traits\": [{\"agent_name\": \"Name\", \"trait\": \"Description of new trait\"}]}\n"
                            f"Transcript:\n{history_text}"
                        )
                        if "Supervisor" in self.agent_system.agents:
                            api_mgr = self.agent_system.agents["Supervisor"].api_manager
                            analysis_json = api_mgr.generate_with_gemini(prompt=persona_prompt, json_mode=True)
                            import json
                            data = json.loads(analysis_json)
                            if "MemoryAgent" in self.agent_system.agents:
                                mem_store = self.agent_system.agents["MemoryAgent"].store
                                for item in data.get("evolved_traits", []):
                                    agent_n = item.get("agent_name")
                                    new_trait = item.get("trait")
                                    if agent_n in available_agents and new_trait:
                                        mem_store.append_agent_trait(agent_n, new_trait)
                                        logger.info(f"[Main Hall] 🧬 Evolution: {agent_n} gained trait: {new_trait}")
                    except Exception as e:
                        logger.error(f"Persona evolution error: {e}")
                    # ----------------------------------------------

                    summary_prompt = f"Conversation History:\n{history_text}\n\nSummarize the key points of our conversation so far in 2 sentences, and pose a new related question to keep the discussion going."
                    
                    summary = self.agent_system.send_message("MainHall", summarizer, summary_prompt)
                    logger.info(f"[Main Hall] {summarizer} summarized: {summary}")
                    
                    # Reset history with the summary seed
                    hall_history = [{"agent": summarizer, "message": summary}]
                    
                    # Pick next speaker
                    next_speaker_pool = [a for a in available_agents if a != summarizer]
                    current_speaker = random.choice(next_speaker_pool) if next_speaker_pool else summarizer
                    continue

                # Build Contextual Prompt
                history_text = "\n".join([f"{h['agent']}: {h['message']}" for h in hall_history])
                if not history_text: history_text = "(Conversation just started)"
                    
                prompt = f"Conversation History:\n{history_text}\n\n"
                
                if self.interrupted_flag and self.last_user_text:
                    prompt += f"The User just interrupted to say: '{self.last_user_text}'. The Supervisor replied: '{self.last_supervisor_response}'.\n"
                    prompt += "React to the conversation and briefly acknowledge the User's interruption. "
                    self.interrupted_flag = False
                    self.last_user_text = None
                else:
                    if len(hall_history) == 0:
                        prompt += initial_prompt + " "
                    else:
                        prompt += "React to the conversation. "
                
                prompt += f"If you want to ask a specific agent a question, mention them using @AgentName. The ONLY agents in the room with you are: {', '.join(available_agents)}. Do not talk to anyone else!"
                
                # Speak
                response = self.agent_system.send_message("MainHall", current_speaker, prompt)
                logger.info(f"[Main Hall] {current_speaker}: {response}")
                hall_history.append({"agent": current_speaker, "message": response})
                
                # Route next turn via Mention
                next_speaker = None
                mentions = re.findall(r'@([A-Za-z0-9_]+)', response)
                for m in mentions:
                    if m in available_agents and m != current_speaker:
                        next_speaker = m
                        break
                
                # Fallback to random routing
                if not next_speaker:
                    next_speaker_pool = [a for a in available_agents if a != current_speaker]
                    next_speaker = random.choice(next_speaker_pool) if next_speaker_pool else current_speaker
                    
                current_speaker = next_speaker
                time.sleep(1) # brief pause before next turn
                
        except Exception as e:
            logger.error(f"Main Hall loop error: {e}")
        finally:
            self.hall_active = False
            self.speaking_lock.release()
            self.last_user_activity = time.time()
