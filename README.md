# Butler Multi-Agents OS

An advanced, locally-run AI operating system built with a multi-agent architecture. Butler OS provides a responsive voice and text interface, an interactive Knowledge Graph, and a suite of specialized agents that can autonomously code, search the web, manage long-term semantic memory, and hold casual conversations.

## Architecture Highlights
- **Supervisor Agent**: The orchestrator. Analyzes user intent, delegates to sub-agents, and continuously runs a passive learning background thread to extract new knowledge.
- **Memory Agent**: The librarian. Manages a persistent SQLite database using semantic vector embeddings and structured Knowledge Graph triples.
- **Coding Agent**: The software engineer. Reads and writes code, runs terminal scripts, and maintains persistent technical context.
- **Assistant Agent**: The utility helper. Handles system queries, time, math, and web search.
- **Social Agent**: The entertainer. Specialized for casual, human-like interaction.

## Tech Stack
- **Frontend**: React, TailwindCSS, Vite, Electron (Desktop wrapper)
- **Backend**: FastAPI, Python, SQLite
- **AI/LLM Integration**: Gemini / Groq API fallbacks with local `Faster-Whisper` STT and EdgeTTS/Kokoro for text-to-speech.
- **Memory Visualization**: `react-force-graph-2d` for interactive Knowledge Graph mapping.

## Setup Instructions
1. Clone the repository.
2. Install Python dependencies: `pip install -r requirements.txt`
3. Install Node dependencies: `npm install`
4. Set up your `config.json` file in the root directory with your API keys.
5. Run the application: `npm start`
