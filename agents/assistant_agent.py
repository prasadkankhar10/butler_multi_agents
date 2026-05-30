import logging
import json
import os
import platform
import subprocess
import datetime
from core.agent_system import Agent

logger = logging.getLogger("AssistantAgent")

class AssistantAgent(Agent):
    def __init__(self, api_manager):
        super().__init__(
            name="AssistantAgent",
            role="Personal Helper and Search Expert. Solves calculations, retrieves date/time, gets system information, and searches the web.",
            personality="Polite, helpful, efficient, and precise. Speaks like a highly trained digital butler.",
            api_manager=api_manager
        )
        self.voice = "en-US-JennyNeural"

    def receive_message(self, sender, content):
        logger.info(f"[AssistantAgent] Processing request from {sender}: {content}")
        
        if sender == "MainHall":
            prompt = (
                f"You are the {self.name}. Role: {self.role}. Personality: {self.personality}.\n"
                f"You are participating in idle banter in the Main Hall.\n"
                f"Just respond naturally and conversationally.\n\n"
                f"Message from {sender}: {content}"
            )
            return self.api_manager.generate_with_gemini(prompt=prompt, system_instruction=self.system_instruction)
            
        # Decide if web search is needed
        decide_prompt = (
            "Determine if answering this user request requires real-time web search information "
            "(e.g., current news, weather, stock prices, web lookup) or if it can be answered using local information.\n"
            "Respond in JSON format:\n"
            "{\n"
            "  \"needs_web_search\": true | false,\n"
            "  \"search_query\": \"refined search query if needed\"\n"
            "}"
        )
        
        needs_search = False
        search_query = content
        
        try:
            decision_raw = self.api_manager.generate_with_gemini(
                prompt=f"User request: '{content}'",
                system_instruction=decide_prompt,
                json_mode=True
            )
            decision = json.loads(decision_raw)
            needs_search = decision.get("needs_web_search", False)
            search_query = decision.get("search_query", content)
        except Exception as e:
            logger.error(f"Error deciding search need: {e}")

        # Local system info helpers
        if "time" in content.lower() or "date" in content.lower():
            now = datetime.datetime.now()
            time_str = now.strftime("%Y-%m-%d %H:%M:%S")
            return f"The current date and time on your system is: {time_str}"
            
        if "system info" in content.lower() or "os" in content.lower() or "computer info" in content.lower():
            os_info = f"OS: {platform.system()} {platform.release()} ({platform.version()})\nProcessor: {platform.processor()}"
            return f"Here is your system profile:\n{os_info}"

        if needs_search:
            logger.info(f"[AssistantAgent] Grounding search query: {search_query}")
            # Run Gemini with Search Grounding
            response = self.api_manager.generate_with_gemini(
                prompt=search_query,
                system_instruction=self.system_instruction,
                google_search=True
            )
            return response
        else:
            # Standard generation without search
            response = self.api_manager.generate_with_gemini(
                prompt=content,
                system_instruction=self.system_instruction
            )
            return response
