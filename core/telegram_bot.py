import logging
import asyncio
import threading
from telegram import Bot

logger = logging.getLogger("TelegramBot")

class TelegramBot:
    def __init__(self, token, supervisor_callback, memory_agent=None):
        self.token = token.strip() if token else ""
        self.supervisor_callback = supervisor_callback
        self.memory_agent = memory_agent
        self.is_running = False
        self.bot = None
        self.loop = None
        
        if self.token:
            try:
                self.bot = Bot(token=self.token)
                logger.info("Telegram Bot client initialized.")
            except Exception as e:
                logger.error(f"Failed to initialize Telegram Bot: {e}")

    def start(self):
        """Starts the telegram bot polling in a background thread."""
        if not self.bot:
            logger.warning("No Telegram Token found. Telegram service is disabled.")
            return

        threading.Thread(target=self._run_event_loop, daemon=True, name="TelegramBotThread").start()

    def stop(self):
        self.is_running = False
        if self.loop:
            self.loop.call_soon_threadsafe(self.loop.stop)

    def _run_event_loop(self):
        """Helper to run the asyncio loop inside the background thread."""
        self.loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self.loop)
        self.is_running = True
        
        try:
            self.loop.run_until_complete(self._polling_loop())
        except Exception as e:
            logger.error(f"Telegram polling thread crashed: {e}")
        finally:
            self.loop.close()

    async def _polling_loop(self):
        # Retrieve last update id from SQLite to skip processed messages
        last_update_id = -1
        if self.memory_agent:
            try:
                # Direct store access since MemoryAgent might be in another thread/async context
                res = self.memory_agent.store.get_profile_value("telegram_last_update_id")
                if res is not None:
                    last_update_id = int(res)
            except Exception as e:
                logger.error(f"Failed to load last Telegram update id from memory: {e}")

        logger.info(f"Telegram polling loop active. Catching up from update_id offset = {last_update_id + 1}...")
        
        while self.is_running:
            try:
                # Pull updates (timeout of 10s to block nicely)
                updates = await self.bot.get_updates(offset=last_update_id + 1, timeout=10)
                
                for update in updates:
                    last_update_id = update.update_id
                    
                    # Update SQLite database immediately
                    if self.memory_agent:
                        try:
                            self.memory_agent.store.set_profile_value("telegram_last_update_id", last_update_id)
                        except Exception as e:
                            logger.error(f"Failed to save last update id: {e}")
                    
                    # Process message
                    if update.message and update.message.text:
                        chat_id = update.message.chat_id
                        user_text = update.message.text
                        username = update.message.from_user.username or update.message.from_user.first_name
                        
                        logger.info(f"[Telegram] Processing message from @{username}: '{user_text}'")
                        
                        # Send text to Supervisor
                        response = self.supervisor_callback(user_text)
                        
                        # Reply back
                        logger.info(f"[Telegram] Replying to @{username}: '{response}'")
                        await self.bot.send_message(chat_id=chat_id, text=response)
                        
                await asyncio.sleep(1.0)
            except Exception as e:
                logger.error(f"Error in Telegram updates poll: {e}")
                await asyncio.sleep(5.0)
