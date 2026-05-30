import logging
from core.agent_system import Agent

logger = logging.getLogger("SocialAgent")

class SocialAgent(Agent):
    def __init__(self, api_manager):
        super().__init__(
            name="SocialAgent",
            role="Friendly Conversationalist and Entertainer. Handles philosophy, jokes, chitchat, and creative thinking.",
            personality="Witty, energetic, empathetic, and highly expressive. Talks like a friendly colleague who loves a good conversation.",
            api_manager=api_manager
        )
        self.voice = "en-US-AvaNeural"

    def receive_message(self, sender, content):
        logger.info(f"[SocialAgent] Chatting with {sender}: {content}")
        
        # Call Gemini (Generative LLM) with its personality instructions
        response = self.api_manager.generate_with_gemini(
            prompt=f"Message from {sender}: {content}",
            system_instruction=self.system_instruction
        )
        return response
