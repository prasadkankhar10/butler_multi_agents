import logging
import json
import time

logger = logging.getLogger("AgentSystem")

class Agent:
    def __init__(self, name, role, personality, api_manager):
        self.name = name
        self.role = role
        self.personality = personality
        self.api_manager = api_manager
        self.broker = None
        self.history = []
        self.voice = "en-US-GuyNeural" # default voice
        self.system_instruction = self.build_system_instruction()

    def build_system_instruction(self):
        return (
            f"You are {self.name}, an AI agent running locally in a multi-agent system (Butler System).\n"
            f"Your Role: {self.role}\n"
            f"Your Personality: {self.personality}\n"
            f"Guidelines:\n"
            f"1. Always stay in character. Speak and think according to your personality and role.\n"
            f"2. You can talk to other agents by asking your system broker. To query memory, talk to the 'MemoryAgent'.\n"
            f"3. Keep your answers concise, clear, and actionable. Avoid long-winded output.\n"
            f"4. If you need to make changes to the codebase, delegate or coordinate with the 'CodingAgent'.\n"
            f"5. IMPORTANT: You are Multilingual. If the user speaks to you in Hindi, Marathi, or any other language, you MUST reply naturally in that exact same language. Do not force English if the user speaks another language."
        )

    def set_broker(self, broker):
        self.broker = broker

    def receive_message(self, sender, content):
        """
        Handle a message sent from another agent or the user.
        Should be overridden by subclasses for specific logic.
        """
        logger.info(f"[{self.name}] Received message from {sender}: {content}")
        
        # Add to history
        self.history.append({"role": "user", "content": f"From {sender}: {content}"})
        
        # Infinite Context Compressor (Sliding Window Summarization)
        if len(self.history) > 20:
            logger.info(f"[{self.name}] Context limit reached. Compressing older messages...")
            messages_to_compress = self.history[:-10] # keep the last 10 intact
            history_text = "\n".join([f"{msg['role']}: {msg['content']}" for msg in messages_to_compress])
            
            try:
                summary = self.api_manager.generate_with_gemini(
                    prompt=f"Summarize the key points of this conversation history in 3 sentences so I can remember the context:\n{history_text}",
                    system_instruction="You are a precise context summarizer."
                )
                
                # Replace older messages with the summary, preserving the last 10
                self.history = [{"role": "system", "content": f"[COMPRESSED PAST CONTEXT]: {summary}"}] + self.history[-10:]
            except Exception as e:
                logger.error(f"Failed to compress history: {e}")
                self.history = self.history[-15:] # fallback: just truncate
                
        # Construct context from full history
        history_context = "\n".join([f"{msg['role']}: {msg['content']}" for msg in self.history])
        prompt = f"Current conversation context:\n{history_context}\n\nFormulate your response as {self.name}."
        
        # Call Gemini (fast and free)
        response = self.api_manager.generate_with_gemini(
            prompt=prompt,
            system_instruction=self.system_instruction
        )
        
        self.history.append({"role": "assistant", "content": response})
        return response

    def ask_agent(self, recipient_name, content):
        """Helper to send a message to another agent through the broker."""
        if self.broker:
            return self.broker.send_message(sender_name=self.name, recipient_name=recipient_name, content=content)
        else:
            logger.error(f"[{self.name}] Broker not set. Cannot send message.")
            return "Error: Message broker not connected."


class AgentSystem:
    def __init__(self):
        self.agents = {}
        self.message_logs = []  # Log of all agent-to-agent and agent-to-user dialogue for UI
        self._listeners = []
        self.audio_pipeline = None

    def register_agent(self, agent: Agent):
        agent.set_broker(self)
        self.agents[agent.name] = agent
        logger.info(f"Registered agent: {agent.name} ({agent.role})")

    def register_listener(self, callback):
        """Register a callback for new message notifications (e.g. for WebSockets UI)."""
        self._listeners.append(callback)

    def log_message(self, sender, recipient, content):
        log_entry = {
            "timestamp": time.time(),
            "sender": sender,
            "recipient": recipient,
            "content": content
        }
        self.message_logs.append(log_entry)
        # Notify listeners (like WebSockets server)
        for listener in self._listeners:
            try:
                listener(log_entry)
            except Exception as e:
                logger.error(f"Error calling message log listener: {e}")
                
        # Speak out loud if it's sent from an agent to the User or Main Hall
        if recipient in ("User", "MainHall") and sender in self.agents:
            agent = self.agents[sender]
            if self.audio_pipeline:
                self.audio_pipeline.speak(content, voice=agent.voice)

    def send_message(self, sender_name, recipient_name, content):
        """Route a message from sender to recipient."""
        self.log_message(sender_name, recipient_name, content)
        
        if recipient_name not in self.agents:
            err_msg = f"Agent '{recipient_name}' not found."
            logger.error(err_msg)
            return err_msg

        recipient_agent = self.agents[recipient_name]
        try:
            # Inject Global Context (User Profile + Agent Persona)
            context_header = ""
            
            import os
            # 1. Base Persona Injection (Read-Only)
            persona_path = os.path.join("personas", f"{recipient_name}.md")
            if os.path.exists(persona_path):
                with open(persona_path, "r", encoding="utf-8") as f:
                    base_persona = f.read().strip()
                if base_persona:
                    context_header += f"[YOUR IMMUTABLE BASE PERSONA AND INSTRUCTIONS:\n{base_persona}\n]\n\n"

            if "MemoryAgent" in self.agents:
                memory_store = self.agents["MemoryAgent"].store
                
                # Get User Profile
                profile = memory_store.get_all_profile()
                if profile:
                    profile_str = ", ".join([f"{k}: {v}" for k, v in profile.items()])
                    context_header += f"[GLOBAL SYSTEM MEMORY - User Context: {profile_str}]\n"
                
                # Get Agent Evolved Persona (Soft Memory)
                evolved_traits = memory_store.get_agent_persona(recipient_name)
                if evolved_traits:
                    context_header += f"[YOUR LONG-TERM EVOLVED PERSONA TRAITS:\n{evolved_traits}\n(Incorporate these traits into your behavior seamlessly)]\n"
            
            enriched_content = f"{context_header}\n{content}" if context_header else content
            
            if hasattr(self, "audio_pipeline") and getattr(self.audio_pipeline, "unspoken_text", ""):
                unspoken = self.audio_pipeline.unspoken_text
                enriched_content += f"\n\n[SYSTEM: You were interrupted while speaking! You had this remaining to say: \"{unspoken}\". The user interrupted with the message above. Decide if you should answer them and then naturally continue your previous thought, or drop it completely if the context shifted.]"
                self.audio_pipeline.unspoken_text = ""
            # Let the receiving agent process the message
            response = recipient_agent.receive_message(sender_name, enriched_content)
            self.log_message(recipient_name, sender_name, response)
            return response
        except Exception as e:
            err_msg = f"Error processing message by '{recipient_name}': {str(e)}"
            logger.error(err_msg)
            return err_msg


class SupervisorAgent(Agent):
    def __init__(self, api_manager):
        super().__init__(
            name="Supervisor",
            role="Main coordinator, user interface router, and executive decision-maker.",
            personality="Authoritative, calm, highly organized, and supportive. Focuses on orchestrating other agents.",
            api_manager=api_manager
        )

    def receive_message(self, sender, content):
        """
        The supervisor handles user commands, decides which specialized agent is needed, 
        coordinates, and returns the final answer.
        """
        logger.info(f"[Supervisor] Routing user input: {content}")
        
        # Decide routing using a router prompt (memory is requested on-demand by specific agents)
        routing_instruction = (
            "You are the routing system for a multi-agent network. Analyze the user request and select the BEST agent to handle it.\n"
            "Available Agents:\n"
            "- 'AssistantAgent': For general search, local files, system controls, open apps, time/date, weather, mathematical calculations.\n"
            "- 'CodingAgent': For self-modifying code, reading python files in the current codebase, writing code, testing python scripts, adding features to the agents.\n"
            "- 'MemoryAgent': For direct query or update of database facts (e.g. 'remember my name is John', 'forget user settings').\n"
            "- 'SocialAgent': For general chat, jokes, philosophical questions, or idle talking.\n"
            "- 'Supervisor': Handled directly if it's a simple greeting or coordination task.\n\n"
            "Return JSON format:\n"
            "{\n"
            "  \"reasoning\": \"explanation of why this agent was chosen\",\n"
            "  \"target_agent\": \"AssistantAgent | CodingAgent | MemoryAgent | SocialAgent | Supervisor\",\n"
            "  \"delegation_message\": \"the command rewritten for the target agent\"\n"
            "}"
        )
        
        try:
            router_response_raw = self.api_manager.generate_with_gemini(
                prompt=f"User Query: '{content}'",
                system_instruction=routing_instruction,
                json_mode=True
            )
            logger.info(f"[Supervisor Routing JSON]: {router_response_raw}")
            router_data = json.loads(router_response_raw)
            target = router_data.get("target_agent", "Supervisor")
            delegation_msg = router_data.get("delegation_message", content)
        except Exception as e:
            logger.error(f"Router routing parsing error: {e}. Defaulting to Supervisor direct handling.")
            target = "Supervisor"
            delegation_msg = content

        if target == "Supervisor":
            # Handle directly
            response = self.api_manager.generate_with_gemini(
                prompt=content,
                system_instruction=self.system_instruction
            )
            # Add to history (base class didn't add it yet because we overrode receive_message)
            self.history.append({"role": "user", "content": content})
            self.history.append({"role": "assistant", "content": response})
        else:
            # Delegate to specialized agent
            logger.info(f"[Supervisor] Delegating to {target}: {delegation_msg}")
            
            # Send message to specialized agent and get their answer
            response = self.ask_agent(target, delegation_msg)
            
            # Record it in conversation history
            self.history.append({"role": "user", "content": content})
            self.history.append({"role": "assistant", "content": response})

        # --- Passive Background Learning (Knowledge Graph) ---
        import threading
        
        # Run extraction silently in background
        threading.Thread(target=self.extract_kg_triples, args=(content, response), daemon=True).start()
        
        return response

    def extract_kg_triples(self, content, response):
        """Extract triples via LLM for the Knowledge Graph and save them to the database."""
        try:
            kg_instruction = (
                "Analyze the latest exchange between the User and the Agent. Extract any explicit new facts, preferences, or relationships about the User or their environment. "
                "Format as a JSON array of triples: Source (usually 'USER'), Relation (verb), Target (noun/concept).\n"
                "Return ONLY JSON: {\"triples\": [{\"source\": \"USER\", \"relation\": \"LIKES\", \"target\": \"COFFEE\"}]}"
            )
            kg_prompt = f"User: {content}\nAgent: {response}"
            
            kg_raw = self.api_manager.generate_with_gemini(prompt=kg_prompt, system_instruction=kg_instruction, json_mode=True)
            kg_data = json.loads(kg_raw)
            
            if self.broker and "MemoryAgent" in self.broker.agents:
                mem_store = self.broker.agents["MemoryAgent"].store
                for triple in kg_data.get("triples", []):
                    src = triple.get("source")
                    rel = triple.get("relation")
                    tgt = triple.get("target")
                    if src and rel and tgt:
                        mem_store.add_kg_triple(src, rel, tgt)
                        logger.info(f"🧠 Passive Learning extracted KG triple: [{src}] -> [{rel}] -> [{tgt}]")
        except Exception as e:
            logger.debug(f"Passive KG extraction skipped: {e}")
