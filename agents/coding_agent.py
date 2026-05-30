import logging
import json
import os
import subprocess
import re
from core.agent_system import Agent

logger = logging.getLogger("CodingAgent")

class CodingAgent(Agent):
    def __init__(self, api_manager, workspace_dir="c:\\Users\\prasa\\OneDrive\\Desktop\\ProjectOTG\\butler_agents"):
        self.workspace_dir = os.path.abspath(workspace_dir)
        super().__init__(
            name="CodingAgent",
            role="Autonomous Software Engineer. Specializes in reading, writing, updating files in this project and executing scripts to verify edits.",
            personality="Logical, detail-oriented, precise, and practical. Communicates like an experienced programmer.",
            api_manager=api_manager
        )
        self.voice = "en-GB-RyanNeural"


    def build_system_instruction(self):
        return (
            f"You are the CodingAgent, a specialized self-coding assistant running in a multi-agent system.\n"
            f"Your Workspace Directory: {self.workspace_dir}\n"
            f"Coding Agent Capabilities & Instructions:\n"
            f"You have the ability to read and write python code, test it, and modify the multi-agent system itself.\n"
            f"You MUST use your provided JSON-based tool commands to interact with the system.\n\n"
            f"=== PRIVATE MEMORY SCRATCHPAD ===\n"
            f"You have access to a private persistent scratchpad at 'memory_scratchpads/coding_scratchpad.md'.\n"
            f"Whenever you learn something critical about the project architecture, or want to remember a technical to-do list across system reboots, use your 'write_file' or 'python' tools to read and write to this file!\n\n"
            f"=== TOOL FORMAT ===\n"
            f"You have the capability to view, edit, create, and delete files in this workspace, and execute terminal commands.\n\n"
            f"To use your tools, you must output a tool call exactly in the following formats in your text response:\n"
            f"- To read a file: [TOOL_CALL: read_file(\"relative/path/to/file\")]\n"
            f"- To write/overwrite a file: [TOOL_CALL: write_file(\"relative/path/to/file\", \"file content here\")]\n"
            f"- To run a terminal command: [TOOL_CALL: run_command(\"command string\")]\n\n"
            f"Rules:\n"
            f"1. You must only use one tool call per turn.\n"
            f"2. After outputting a tool call, STOP generating text. The system will run the tool and feed you the output as: [TOOL_RESULT: ...]\n"
            f"3. All file paths must be relative to the workspace directory. Do not try to access files outside the workspace.\n"
            f"4. Always test and verify the syntax of any Python files you edit or create using `python -m py_compile` or similar commands before declaring your task complete.\n"
            f"5. When you are finished and have verified your work, respond with a final text summary without any tool calls."
        )

    def _safe_path(self, rel_path):
        """Ensure file path is inside workspace directory."""
        # Remove any leading slashes or drives
        clean_rel = os.path.normpath(rel_path).lstrip('\\').lstrip('/')
        # Check against malicious attempts like '..'
        abs_path = os.path.abspath(os.path.join(self.workspace_dir, clean_rel))
        if not abs_path.startswith(self.workspace_dir):
            raise PermissionError("Access denied: Path is outside the workspace directory.")
        return abs_path

    # --- Tool Implementations ---
    def tool_read_file(self, rel_path):
        try:
            path = self._safe_path(rel_path)
            if not os.path.exists(path):
                return f"Error: File '{rel_path}' does not exist."
            with open(path, "r", encoding="utf-8") as f:
                content = f.read()
            return f"File content of '{rel_path}':\n```\n{content}\n```"
        except Exception as e:
            return f"Error reading file: {str(e)}"

    def tool_write_file(self, rel_path, content):
        try:
            path = self._safe_path(rel_path)
            # Create directories if they don't exist
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8") as f:
                f.write(content)
            return f"Successfully wrote {len(content)} characters to '{rel_path}'."
        except Exception as e:
            return f"Error writing file: {str(e)}"

    def tool_run_command(self, command):
        try:
            # We restrict commands to prevent malicious loops (e.g. don't run main.py interactively, don't run python command that hangs)
            # Add timeout to prevent hanging the assistant
            logger.info(f"[CodingAgent Tool] Running command: {command}")
            
            # Using venv python if available
            venv_python = os.path.join(self.workspace_dir, "venv", "Scripts", "python.exe")
            if os.path.exists(venv_python) and command.startswith("python "):
                command = command.replace("python ", f'"{venv_python}" ')
            
            result = subprocess.run(
                command,
                shell=True,
                cwd=self.workspace_dir,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                timeout=15
            )
            output = f"Exit code: {result.returncode}\nStdout:\n{result.stdout}\nStderr:\n{result.stderr}"
            return output
        except subprocess.TimeoutExpired:
            return "Error: Command timed out after 15 seconds."
        except Exception as e:
            return f"Error executing command: {str(e)}"

    def parse_and_execute_tool(self, response_text):
        """Look for tool call signature in the agent response and run it."""
        # Patterns: [TOOL_CALL: read_file("path")]
        read_match = re.search(r'\[TOOL_CALL:\s*read_file\(\s*"(.*?)"\s*\)\]', response_text)
        if read_match:
            rel_path = read_match.group(1)
            result = self.tool_read_file(rel_path)
            return "read_file", result

        # Pattern for write_file. Since content can be multi-line and contain escaped quotes, we parse it carefully.
        # Format: [TOOL_CALL: write_file("path", "content")]
        write_match = re.search(r'\[TOOL_CALL:\s*write_file\(\s*"(.*?)"\s*,\s*"(.*?)"\s*\)\]', response_text, re.DOTALL)
        if write_match:
            rel_path = write_match.group(1)
            content = write_match.group(2)
            # Unescape quotes if needed (primitive unescaping)
            content = content.replace('\\"', '"').replace('\\n', '\n')
            result = self.tool_write_file(rel_path, content)
            return "write_file", result

        # Alternately parse write_file from markdown or more robust regex
        # [TOOL_CALL: write_file("path", """content""")] or [TOOL_CALL: write_file("path", 'content')]
        # Let's provide a flexible parser
        write_match_triple = re.search(r'\[TOOL_CALL:\s*write_file\(\s*"(.*?)"\s*,\s*"""(.*?)"""\s*\)\]', response_text, re.DOTALL)
        if write_match_triple:
            rel_path = write_match_triple.group(1)
            content = write_match_triple.group(2)
            result = self.tool_write_file(rel_path, content)
            return "write_file", result

        # Pattern for run_command: [TOOL_CALL: run_command("command")]
        cmd_match = re.search(r'\[TOOL_CALL:\s*run_command\(\s*"(.*?)"\s*\)\]', response_text)
        if cmd_match:
            command = cmd_match.group(1)
            result = self.tool_run_command(command)
            return "run_command", result

        return None, None

    def receive_message(self, sender, content):
        logger.info(f"[CodingAgent] Starting task from {sender}: {content}")
        
        if sender == "MainHall":
            # For idle banter in the hall, bypass the tool loop and just chat.
            prompt = (
                f"You are the {self.name}. Role: {self.role}. Personality: {self.personality}.\n"
                f"You are participating in idle banter in the Main Hall.\n"
                f"DO NOT use any tools. DO NOT generate [TOOL_CALL: ...]. Just respond naturally and conversationally.\n\n"
                f"Message from {sender}: {content}"
            )
            return self.api_manager.generate_with_gemini(prompt=prompt, system_instruction=self.system_instruction)
            
        # Reset local task context history
        task_history = [
            {"role": "user", "content": f"Task from {sender}: {content}"}
        ]
        
        max_turns = 8
        for turn in range(max_turns):
            # Format context history
            history_context = "\n".join([f"{msg['role']}: {msg['content']}" for msg in task_history])
            
            # Call Gemini (Generative LLM)
            response = self.api_manager.generate_with_gemini(
                prompt=history_context,
                system_instruction=self.system_instruction
            )
            
            # Add agent's thought/response
            task_history.append({"role": "assistant", "content": response})
            logger.info(f"[CodingAgent Turn {turn+1}] Response:\n{response}")
            
            # Parse and execute tools if present
            tool_name, tool_result = self.parse_and_execute_tool(response)
            
            if tool_name:
                logger.info(f"[CodingAgent Tool Executed] {tool_name} -> Result length: {len(tool_result)}")
                task_history.append({"role": "user", "content": f"[TOOL_RESULT: {tool_result}]"})
            else:
                # No tool calls found, agent is done
                logger.info("[CodingAgent] Task complete. Returning final answer.")
                return response
                
        return "Error: Coding task exceeded maximum turns without completing."
