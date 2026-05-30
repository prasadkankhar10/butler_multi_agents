import logging
import json
import time
from core.agent_system import Agent
from core.memory_store import MemoryStore

logger = logging.getLogger("MemoryAgent")

class MemoryAgent(Agent):
    def __init__(self, api_manager, db_path="butler_memory.db"):
        super().__init__(
            name="MemoryAgent",
            role="Shared Memory Manager. Handles saving, retrieving, and organizing long-term facts, user preferences, and profiles.",
            personality="Methodical, precise, analytical, and highly structured. Talks like a librarian or archivist.",
            api_manager=api_manager
        )
        self.voice = "en-GB-SoniaNeural"
        self.store = MemoryStore(db_path=db_path)

    def receive_message(self, sender, content):
        logger.info(f"[MemoryAgent] Processing memory request from {sender}: {content}")
        
        # System prompt to parse natural language requests into structured DB actions
        parser_instruction = (
            "You are the memory parsing subsystem. Your job is to translate a natural language request "
            "regarding system or user memory into a structured JSON database command.\n"
            "Supported actions:\n"
            "1. 'save': For saving a long-term fact, preference, or conversation fragment. Requires 'content' (fact to save) and 'category' (e.g., 'user_preference', 'user_profile', 'conversation_fact').\n"
            "2. 'query': For searching semantic memories using vector similarity. Requires 'content' (the semantic query term or sentence) and optional 'category' to filter.\n"
            "3. 'set_profile': For setting a structured key-value setting in the profile (e.g., user name, assistant voice). Requires 'profile_key' and 'profile_value'.\n"
            "4. 'get_profile': For retrieving a specific key-value setting. Requires 'profile_key'.\n"
            "5. 'get_all_profile': For retrieving all key-value settings. Requires no other fields.\n"
            "6. 'clear_persona': For resetting an agent's evolved personality traits back to default. Requires 'agent_name'.\n"
            "7. 'clear_all_memory': For completely wiping all databases (semantic memory, user profile, knowledge graph). Requires no other fields.\n\n"
            "Return JSON format:\n"
            "{\n"
            "  \"action\": \"save | query | set_profile | get_profile | get_all_profile | clear_persona | clear_all_memory\",\n"
            "  \"category\": \"user_preference | user_profile | conversation_fact | other\",\n"
            "  \"content\": \"text to save or search\",\n"
            "  \"profile_key\": \"key_name\",\n"
            "  \"profile_value\": \"value_to_save\",\n"
            "  \"agent_name\": \"CodingAgent | SocialAgent | etc\"\n"
            "}"
        )
        
        try:
            parsed_raw = self.api_manager.generate_with_gemini(
                prompt=f"Memory Request: '{content}'",
                system_instruction=parser_instruction,
                json_mode=True
            )
            logger.info(f"[MemoryAgent Parsed JSON]: {parsed_raw}")
            action_data = json.loads(parsed_raw)
            action = action_data.get("action")
        except Exception as e:
            logger.error(f"Error parsing memory request: {e}. Defaulting to query.")
            action = "query"
            action_data = {"action": "query", "content": content}

        if action == "save":
            category = action_data.get("category", "conversation_fact")
            content_to_save = action_data.get("content", "")
            if content_to_save:
                # Generate embedding vector
                embedding = self.api_manager.generate_embedding(content_to_save)
                if embedding:
                    self.store.save_memory(category, content_to_save, embedding)
                    return f"Stored fact: '{content_to_save}' in category '{category}'."
                else:
                    return "Error: Failed to generate embedding vector."
            return "Error: Empty content for save action."

        elif action == "query":
            query_term = action_data.get("content", content)
            category = action_data.get("category")
            # Generate query embedding
            embedding = self.api_manager.generate_embedding(query_term)
            if embedding:
                matches = self.store.search_memories(embedding, category=category, top_n=5)
                if not matches:
                    return "No relevant memories found."
                # Format match output for the querying agent
                formatted_matches = []
                for idx, match in enumerate(matches):
                    # Only include matches with similarity score > 0.4
                    if match['similarity'] > 0.4:
                        formatted_matches.append(f"- [{match['category']}] '{match['content']}' (relevance: {match['similarity']:.2f})")
                
                if not formatted_matches:
                    return "No highly relevant memories found."
                return "Here are the relevant memories I retrieved:\n" + "\n".join(formatted_matches)
            else:
                return "Error: Failed to generate embedding vector for query."

        elif action == "set_profile":
            key = action_data.get("profile_key")
            val = action_data.get("profile_value")
            if key and val is not None:
                self.store.set_profile_value(key, val)
                return f"Set profile setting '{key}' to '{val}'."
            return "Error: Missing key or value for set_profile action."

        elif action == "get_profile":
            key = action_data.get("profile_key")
            if key:
                val = self.store.get_profile_value(key)
                if val is not None:
                    return f"Profile key '{key}' is: '{val}'."
                return f"Profile key '{key}' is not set."
            return "Error: Missing key for get_profile action."

        elif action == "get_all_profile":
            profile = self.store.get_all_profile()
            if not profile:
                return "The user profile is currently empty."
            formatted_profile = [f"- {k}: {v}" for k, v in profile.items()]
            return "Here is the entire user profile:\n" + "\n".join(formatted_profile)
            
        elif action == "clear_persona":
            agent_name = action_data.get("agent_name")
            if agent_name:
                self.store.clear_agent_persona(agent_name)
                return f"Successfully cleared all evolved personality traits for {agent_name}. They have been reset to their base personality."
            return "Error: Missing agent_name for clear_persona action."

        elif action == "clear_all_memory":
            self.store.clear_all_memory()
            return "Successfully wiped all semantic memories, user profiles, and the entire Knowledge Graph database. The system's memory is now completely blank."

        return f"Unknown action '{action}' processed by MemoryAgent."
