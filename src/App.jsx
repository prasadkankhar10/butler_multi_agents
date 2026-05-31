import React, { useState, useEffect, useRef } from 'react';
import ForceGraph2D from 'react-force-graph-2d';
import { 
  Mic, MicOff, Settings, Terminal, Cpu, MessageSquare, 
  Key, Send, RefreshCw, Info, Lock, Volume2, Plus, Trash2, SendHorizontal, AlertTriangle, Edit2, Check, X, User
} from 'lucide-react';

export default function App() {
  const [activeTab, setActiveTab] = useState('terminal');
  const [connected, setConnected] = useState(false);
  const [status, setStatus] = useState({
    is_listening: false,
    is_speaking: false,
    wake_word: 'jarvis',
    active_agents: {}
  });
  const [chatLogs, setChatLogs] = useState([]);
  const [textInput, setTextInput] = useState('');
  const [audioDevices, setAudioDevices] = useState([]);
  const [hearingText, setHearingText] = useState('');
  const [vadState, setVadState] = useState('listening');
  const [audioDiag, setAudioDiag] = useState(null);
  const [diagLoading, setDiagLoading] = useState(false);

  // Configuration State
  const [config, setConfig] = useState({
    api_keys: { gemini: [], groq: [] },
    telegram: { bot_token: '', authorized_users: [] },
    voice: { wake_word: 'jarvis', vad_threshold: 0.5, tts_voice: 'en-US-GuyNeural' },
    system: { port: 8000, environment: 'development' }
  });
  
  // Waveform reference
  const canvasRef = useRef(null);
  const amplitudeRef = useRef(0.0);
  const wsRef = useRef(null);
  const chatEndRef = useRef(null);

  const getBackendPort = () => {
    try {
      const fs = window.require('fs');
      const path = window.require('path');
      const configPath = path.join(window.process.cwd(), 'config.json');
      if (fs.existsSync(configPath)) {
        const configData = JSON.parse(fs.readFileSync(configPath, 'utf8'));
        return configData.system?.port || 8000;
      }
    } catch (e) {
      console.warn("Could not read port from config.json, defaulting to 8000", e);
    }
    return 8000;
  };

  const backendPort = getBackendPort();
  const wsUrl = `ws://127.0.0.1:${backendPort}/ws`;
  const httpUrl = `http://127.0.0.1:${backendPort}`;

  // Connect to WebSocket and load initial details
  useEffect(() => {
    let isMounted = true;
    const connectBackend = () => {
      const ws = new WebSocket(wsUrl);
      wsRef.current = ws;

      ws.onopen = () => {
        if (!isMounted) return;
        setConnected(true);
        loadStatus();
        loadConfig();
        loadLogs();
        loadAudioDevices();
      };

      ws.onmessage = (event) => {
        if (!isMounted) return;
        const data = JSON.parse(event.data);
        if (data.type === 'waveform') {
          // Boost amplitude for visual representation
          amplitudeRef.current = Math.max(amplitudeRef.current, data.amplitude * 1.5);
        } else if (data.type === 'chat_log') {
          setChatLogs(prev => [...prev, data.data]);
          loadStatus(); // refresh agent states when a chat event happens
        } else if (data.type === 'hearing') {
          setHearingText(data.text);
          // Clear the text after 6 seconds
          setTimeout(() => {
            if (isMounted) setHearingText(prev => prev === data.text ? '' : prev);
          }, 6000);
        } else if (data.type === 'vad_state') {
          setVadState(data.state);
        }
      };

      ws.onclose = () => {
        if (!isMounted) return;
        setConnected(false);
        setTimeout(connectBackend, 3000); // retry connection
      };
    };

    connectBackend();

    return () => {
      isMounted = false;
      if (wsRef.current) {
        wsRef.current.close();
      }
    };
  }, []);

  // Canvas animation loop
  useEffect(() => {
    let animationFrame;
    const drawWaveform = () => {
      const canvas = canvasRef.current;
      if (canvas) {
        const ctx = canvas.getContext('2d');
        const width = canvas.width;
        const height = canvas.height;
        ctx.clearRect(0, 0, width, height);
        
        ctx.lineWidth = 2.5;
        ctx.strokeStyle = status.is_speaking 
          ? 'rgba(239, 68, 68, 0.85)' // red when bot speaks
          : 'rgba(0, 240, 255, 0.85)'; // cyan when user speaks/listens
        
        ctx.beginPath();
        const sliceWidth = width / 60;
        let x = 0;
        
        // Draw a modulated center wave
        const amp = amplitudeRef.current * (height / 2.2);
        for (let i = 0; i <= 60; i++) {
          const angle = (i / 60) * Math.PI * 4;
          const y = (height / 2) + Math.sin(angle + Date.now() * 0.015) * amp * (1 - Math.abs(30 - i) / 30);
          
          if (i === 0) {
            ctx.moveTo(x, y);
          } else {
            ctx.lineTo(x, y);
          }
          x += sliceWidth;
        }
        ctx.stroke();

        // Draw shadow glow
        ctx.shadowBlur = 8;
        ctx.shadowColor = status.is_speaking ? 'rgba(239, 68, 68, 0.5)' : 'rgba(0, 240, 255, 0.5)';
        ctx.stroke();
        ctx.shadowBlur = 0; // reset
        
        // Decay amplitude slowly for smoothing
        amplitudeRef.current *= 0.85;
        if (amplitudeRef.current < 0.01) amplitudeRef.current = 0.0;
      }
      animationFrame = requestAnimationFrame(drawWaveform);
    };
    
    drawWaveform();
    return () => {
      cancelAnimationFrame(animationFrame);
    };
  }, [status.is_speaking]);

  // Scroll to bottom of chat
  useEffect(() => {
    chatEndRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [chatLogs]);




  const loadConfig = async () => {
    try {
      const res = await fetch(`${httpUrl}/api/config`);
      const data = await res.json();
      setConfig(data);
    } catch (e) {
      console.error("Failed to load config", e);
    }
  };

  const loadStatus = async () => {
    try {
      const res = await fetch(`${httpUrl}/api/status`);
      const data = await res.json();
      setStatus(data);
    } catch (e) {
      console.error("Failed to load status", e);
    }
  };

  const loadLogs = async () => {
    try {
      const res = await fetch(`${httpUrl}/api/logs`);
      const data = await res.json();
      setChatLogs(data.logs || []);
    } catch (e) {
      console.error("Failed to load logs", e);
    }
  };

  const loadAudioDevices = async () => {
    try {
      const res = await fetch(`${httpUrl}/api/audio_devices`);
      const data = await res.json();
      setAudioDevices(data.devices || []);
    } catch (e) {
      console.error("Failed to load audio devices", e);
    }
  };

  const toggleMic = async () => {
    try {
      const res = await fetch(`${httpUrl}/api/toggle_mic`, { method: 'POST' });
      const data = await res.json();
      setStatus(prev => ({ ...prev, is_listening: data.is_listening }));
    } catch (e) {
      console.error("Failed to toggle mic", e);
    }
  };

  const triggerHall = async () => {
    try {
      await fetch(`${httpUrl}/api/trigger_hall`, { method: 'POST' });
    } catch (e) {
      console.error("Failed to trigger agent hall", e);
    }
  };

  const handleSendMessage = () => {
    if (!textInput.trim() || !connected) return;
    
    // Send message via WebSocket (so backend gets it in background thread)
    wsRef.current.send(JSON.stringify({
      type: 'user_message',
      text: textInput
    }));
    
    // Add local log for instant responsiveness (it will also come back via server event logs)
    setTextInput('');
  };

  const handleSaveConfig = async (updatedConfig) => {
    try {
      const res = await fetch(`${httpUrl}/api/config`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(updatedConfig)
      });
      const data = await res.json();
      if (data.status === 'success') {
        setConfig(data.config);
        alert("Configuration updated successfully!");
        loadStatus();
      }
    } catch (e) {
      alert("Failed to save configuration.");
    }
  };

  const fetchAudioDiagnostic = async () => {
    setDiagLoading(true);
    try {
      const res = await fetch(`${httpUrl}/api/audio_diagnostic`);
      const data = await res.json();
      setAudioDiag(data);
    } catch (e) {
      setAudioDiag({ error: 'Backend unreachable' });
    }
    setDiagLoading(false);
  };


  // Helper to format timestamps
  const formatTime = (ts) => {
    const d = new Date(ts * 1000);
    return d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' });
  };

  // Helper to map agent names to visual styling colors
  const getAgentColor = (name) => {
    switch (name) {
      case 'Supervisor': return 'border-emerald-500/30 bg-emerald-500/5 text-emerald-400';
      case 'MemoryAgent': return 'border-amber-500/30 bg-amber-500/5 text-amber-400';
      case 'CodingAgent': return 'border-purple-500/30 bg-purple-500/5 text-purple-400';
      case 'AssistantAgent': return 'border-sky-500/30 bg-sky-500/5 text-sky-400';
      case 'SocialAgent': return 'border-pink-500/30 bg-pink-500/5 text-pink-400';
      default: return 'border-cyan-500/30 bg-cyan-500/5 text-cyan-400';
    }
  };

  return (
    <div class="h-screen w-screen flex flex-col bg-dark-900 text-slate-100 overflow-hidden relative">
      
      {/* Background Cyber Grid */}
      <div class="absolute inset-0 cyber-grid pulse-grid pointer-events-none z-0"></div>
      
      {/* Main Connection Status Header */}
      {!connected && (
        <div class="absolute inset-0 bg-dark-900/95 flex flex-col items-center justify-center z-50">
          <div class="glow-cyan p-8 rounded-xl bg-dark-800/90 text-center max-w-sm flex flex-col items-center">
            <RefreshCw class="w-12 h-12 text-cyan-accent animate-spin mb-4" />
            <h2 class="text-xl font-bold tracking-widest text-glow-cyan text-cyan-accent mb-2">INITIALIZING BUTLER OS</h2>
            <p class="text-xs text-slate-400">Establishing handshake with background services. Make sure main.py is compiling.</p>
          </div>
        </div>
      )}

      {/* Title Bar / Header */}
      <header class="h-16 border-b border-slate-800/60 bg-dark-800/40 backdrop-blur-md flex items-center justify-between px-6 z-10">
        <div class="flex items-center gap-3">
          <Cpu class="w-6 h-6 text-cyan-accent animate-pulse" />
          <div>
            <h1 class="text-lg font-extrabold tracking-widest text-cyan-accent text-glow-cyan">BUTLER OS</h1>
            <span class="text-[9px] uppercase tracking-widest text-slate-500">Local Multi-Agent Core</span>
          </div>
        </div>

        {/* Tab Selection */}
        <div class="flex bg-dark-900/60 p-1 rounded-lg border border-slate-800/60">
          <button 
            onClick={() => setActiveTab('terminal')}
            class={`flex items-center gap-2 px-4 py-1.5 rounded-md text-xs font-semibold tracking-wider transition-all duration-300 ${activeTab === 'terminal' ? 'bg-cyan-accent/15 text-cyan-accent glow-cyan' : 'text-slate-400 hover:text-slate-200'}`}
          >
            <Terminal class="w-3.5 h-3.5" />
            TERMINAL
          </button>
          <button 
            onClick={() => setActiveTab('memory')}
            class={`flex items-center gap-2 px-4 py-1.5 rounded-md text-xs font-semibold tracking-wider transition-all duration-300 ${activeTab === 'memory' ? 'bg-cyan-accent/15 text-cyan-accent glow-cyan' : 'text-slate-400 hover:text-slate-200'}`}
          >
            <Cpu class="w-3.5 h-3.5" />
            MEMORY GRAPH
          </button>
          <button 
            onClick={() => setActiveTab('personas')}
            class={`flex items-center gap-2 px-4 py-1.5 rounded-md text-xs font-semibold tracking-wider transition-all duration-300 ${activeTab === 'personas' ? 'bg-cyan-accent/15 text-cyan-accent glow-cyan' : 'text-slate-400 hover:text-slate-200'}`}
          >
            <User class="w-3.5 h-3.5" />
            PERSONA STUDIO
          </button>
          <button 
            onClick={() => setActiveTab('config')}
            class={`flex items-center gap-2 px-4 py-1.5 rounded-md text-xs font-semibold tracking-wider transition-all duration-300 ${activeTab === 'config' ? 'bg-cyan-accent/15 text-cyan-accent glow-cyan' : 'text-slate-400 hover:text-slate-200'}`}
          >
            <Settings class="w-3.5 h-3.5" />
            SETTINGS
          </button>
        </div>

        {/* System Mute & Settings Panel */}
        <div class="flex items-center gap-4">
          {/* Speaking indicator */}
          {status.is_speaking && (
            <div class="flex items-center gap-1.5 text-xs text-red-400 bg-red-500/10 px-3 py-1 rounded-full border border-red-500/20">
              <Volume2 class="w-3.5 h-3.5 animate-bounce" />
              <span>SPEAKING</span>
            </div>
          )}
          
          <button 
            onClick={triggerHall}
            class="flex items-center gap-2 px-4 py-1.5 rounded-lg border text-xs font-bold transition-all duration-300 bg-purple-500/15 border-purple-500/40 text-purple-400 hover:bg-purple-500/25 shadow-[0_0_15px_rgba(168,85,247,0.15)]"
          >
            START AGENT HALL
          </button>
          
          <button 
            onClick={toggleMic}
            class={`flex items-center gap-2 px-4 py-1.5 rounded-lg border text-xs font-bold transition-all duration-300 ${status.is_listening ? 'bg-emerald-500/15 border-emerald-500/40 text-emerald-400' : 'bg-red-500/15 border-red-500/40 text-red-400'}`}
          >
            {status.is_listening ? <Mic class="w-4 h-4 animate-pulse" /> : <MicOff class="w-4 h-4" />}
            {status.is_listening ? "MIC ACTIVE" : "MIC MUTED"}
          </button>
        </div>
      </header>

      {/* Main Body Grid */}
      <main class="flex-1 flex overflow-hidden z-10">
        {activeTab === 'terminal' ? (
          <div class="flex-1 flex overflow-hidden">
            


            {/* Center Chat Terminal */}
            <section class="flex-1 flex flex-col bg-dark-900/40">
              
              {/* Waveform Visualization Panel */}
              <div class="h-20 border-b border-slate-800/40 flex items-center justify-between px-6 bg-dark-800/10 relative">
                <canvas ref={canvasRef} width="600" height="70" class="w-full h-full max-w-lg"></canvas>
                <div class="text-right flex flex-col justify-center items-end">
                  <span class="text-[9px] uppercase tracking-widest text-slate-500 block">WAVEFORM MONITOR</span>
                  <span class={`text-[10px] font-mono font-bold tracking-wider ${
                    !status.is_listening 
                      ? 'text-slate-500' 
                      : vadState === 'recording' 
                        ? 'text-red-400 text-glow-red animate-pulse' 
                        : vadState === 'processing' 
                          ? 'text-amber-400 text-glow-amber animate-pulse' 
                          : 'text-cyan-accent text-glow-cyan'
                  }`}>
                    {!status.is_listening 
                      ? '○ MIC STANDBY' 
                      : vadState === 'recording' 
                        ? '● RECORDING VOICE...' 
                        : vadState === 'processing' 
                          ? '⚡ TRANSCRIBING...' 
                          : '● MIC ACTIVE (SPEAK NOW)'}
                  </span>
                </div>
              </div>

              {/* Chat Log Window */}
              <div class="flex-1 overflow-y-auto p-6 space-y-4">
                {chatLogs.map((log, idx) => {
                  const isUser = log.sender === 'User';
                  const isA2A = log.sender !== 'User' && log.recipient !== 'User';
                  
                  if (isA2A) {
                    // Render Agent-To-Agent Communication Logs as centered chat capsules
                    return (
                      <div key={idx} class="flex justify-center my-2">
                        <div class="max-w-2xl w-full rounded-2xl p-4 border flex flex-col gap-1 bg-dark-800/60 border-purple-500/30 text-slate-100 shadow-[0_0_15px_rgba(168,85,247,0.05)]">
                          <div class="flex items-center justify-between gap-12 text-[10px] text-slate-400 font-semibold mb-1 border-b border-purple-500/10 pb-1.5">
                            <span class="text-purple-400">
                              {log.sender} <span class="text-slate-600 font-normal italic mx-1">talking to</span> <span class="text-cyan-400">{log.recipient}</span>
                            </span>
                            <span class="text-[9px] font-mono text-slate-500">
                              {formatTime(log.timestamp)}
                            </span>
                          </div>
                          <p class="text-sm leading-relaxed whitespace-pre-line font-orbit text-purple-100/90 mt-1">{log.content}</p>
                        </div>
                      </div>
                    );
                  }

                  // Render direct user-agent dialog capsules
                  return (
                    <div 
                      key={idx} 
                      class={`flex ${isUser ? 'justify-end' : 'justify-start'}`}
                    >
                      <div class={`max-w-2xl rounded-2xl p-4 border flex flex-col gap-1 ${
                        isUser 
                          ? 'bg-cyan-accent/5 border-cyan-accent/25 text-slate-200 rounded-tr-none' 
                          : 'bg-dark-800/80 border-slate-800/80 text-slate-100 rounded-tl-none'
                      }`}>
                        <div class="flex items-center justify-between gap-12 text-[10px] text-slate-400 font-semibold mb-1">
                          <span class={isUser ? "text-cyan-accent" : "text-purple-400"}>
                            {log.sender}
                          </span>
                          <span class="text-[9px] font-mono text-slate-500">
                            {formatTime(log.timestamp)}
                          </span>
                        </div>
                        <p class="text-sm leading-relaxed whitespace-pre-line font-orbit">{log.content}</p>
                      </div>
                    </div>
                  );
                })}
                <div ref={chatEndRef} />
              </div>

              {/* Live Subtitle for what the system is hearing */}
              <div class="px-6 py-2.5 bg-cyan-950/15 border-t border-cyan-800/20 text-xs text-cyan-400 font-mono flex items-center gap-2 z-10">
                <span class="font-bold uppercase tracking-wider text-[9px] text-cyan-500">System Heard:</span>
                <span class={hearingText ? "animate-pulse" : "text-slate-500 italic"}>
                  {hearingText ? `"${hearingText}"` : "(Listening for speech...)"}
                </span>
              </div>

              {/* Chat Input Console */}
              <div class="p-4 border-t border-slate-800/60 bg-dark-850/60 backdrop-blur-md flex gap-3">
                <input 
                  type="text" 
                  value={textInput}
                  onChange={(e) => setTextInput(e.target.value)}
                  onKeyDown={(e) => e.key === 'Enter' && handleSendMessage()}
                  placeholder="Transmit command to Supervisor Agent..."
                  class="flex-1 bg-dark-900 border border-slate-800/90 rounded-xl px-4 py-3 text-sm focus:outline-none focus:border-cyan-accent/50 focus:ring-1 focus:ring-cyan-accent/30 font-orbit transition-all duration-300"
                />
                <button 
                  onClick={handleSendMessage}
                  disabled={!textInput.trim() || !connected}
                  class="bg-cyan-accent hover:bg-cyan-400 text-dark-900 px-5 py-3 rounded-xl font-bold text-xs tracking-widest flex items-center gap-2 glow-cyan glow-cyan-hover transition-all duration-300 disabled:opacity-50 disabled:pointer-events-none"
                >
                  TRANSMIT
                  <SendHorizontal class="w-4 h-4" />
                </button>
              </div>

            </section>
          </div>
        ) : activeTab === 'memory' ? (
          
          /* Knowledge Graph UI Tab */
          <div class="flex-1 flex flex-col overflow-hidden bg-dark-900/60 relative">
            <div class="absolute top-4 left-6 z-20">
              <h2 class="text-xl font-bold tracking-widest text-cyan-accent text-glow-cyan">KNOWLEDGE GRAPH</h2>
              <p class="text-xs text-slate-400">Interactive Visualization of Passive and Explicit Memory</p>
            </div>
            
            <div class="flex-1 w-full h-full">
              <MemoryManager httpUrl={httpUrl} />
            </div>
          </div>
          
        ) : (
          
          /* Settings and Configuration Tab */
          <div class="flex-1 overflow-y-auto p-8 max-w-4xl mx-auto space-y-6">
            <h2 class="text-xl font-bold tracking-widest text-cyan-accent text-glow-cyan pb-2 border-b border-slate-800">
              OS SYSTEM PREFERENCES
            </h2>

            {/* Audio Diagnostic Panel */}
            <div class="p-6 rounded-xl border border-slate-800/80 bg-dark-800/20 backdrop-blur-sm space-y-4">
              <div class="flex items-center justify-between">
                <div class="flex items-center gap-2">
                  <AlertTriangle class="w-5 h-5 text-amber-400" />
                  <h3 class="font-bold text-sm tracking-wider">LIVE AUDIO PIPELINE DIAGNOSTIC</h3>
                </div>
                <button
                  onClick={fetchAudioDiagnostic}
                  disabled={diagLoading}
                  class="flex items-center gap-1.5 text-xs text-cyan-accent hover:text-cyan-400 font-bold border border-cyan-accent/30 px-3 py-1.5 rounded-lg hover:bg-cyan-accent/10 transition-all disabled:opacity-50"
                >
                  <RefreshCw class={`w-3.5 h-3.5 ${diagLoading ? 'animate-spin' : ''}`} />
                  {diagLoading ? 'SCANNING...' : 'RUN DIAGNOSTIC'}
                </button>
              </div>
              {audioDiag ? (
                audioDiag.error ? (
                  <p class="text-red-400 text-xs font-mono">{audioDiag.error}</p>
                ) : (
                  <div class="grid grid-cols-2 md:grid-cols-3 gap-3">
                    {[
                      { label: 'Stream Active', val: audioDiag.stream_active, bool: true },
                      { label: 'VAD Thread Running', val: audioDiag.processing_thread_alive, bool: true },
                      { label: 'Whisper Loaded', val: audioDiag.whisper_loaded, bool: true },
                      { label: 'Kokoro Loaded', val: audioDiag.kokoro_loaded, bool: true },
                      { label: 'VAD Model Loaded', val: audioDiag.vad_loaded, bool: true },
                      { label: 'Is Listening', val: audioDiag.is_listening, bool: true },
                    ].map(({ label, val, bool }) => (
                      <div key={label} class="bg-dark-900/60 border border-slate-800 rounded-lg p-2.5">
                        <p class="text-[9px] text-slate-500 uppercase tracking-wider font-semibold mb-0.5">{label}</p>
                        <p class={`text-sm font-bold font-mono ${
                          bool ? (val ? 'text-emerald-400' : 'text-red-400') : 'text-cyan-accent'
                        }`}>
                          {bool ? (val ? '✓ YES' : '✗ NO') : val}
                        </p>
                      </div>
                    ))}
                    <div class="bg-dark-900/60 border border-slate-800 rounded-lg p-2.5">
                      <p class="text-[9px] text-slate-500 uppercase tracking-wider font-semibold mb-0.5">Last RMS Level</p>
                      <p class={`text-sm font-bold font-mono ${audioDiag.last_rms < 0.0001 ? 'text-red-400' : audioDiag.last_rms > 0.01 ? 'text-emerald-400' : 'text-amber-400'}`}>
                        {audioDiag.last_rms?.toFixed(5) ?? '—'}
                      </p>
                    </div>
                    <div class="bg-dark-900/60 border border-slate-800 rounded-lg p-2.5">
                      <p class="text-[9px] text-slate-500 uppercase tracking-wider font-semibold mb-0.5">Last VAD Probability</p>
                      <p class={`text-sm font-bold font-mono ${
                        audioDiag.last_vad_prob > audioDiag.config_vad_threshold ? 'text-emerald-400' : 
                        audioDiag.last_vad_prob > 0.1 ? 'text-amber-400' : 'text-red-400'
                      }`}>
                        {audioDiag.last_vad_prob?.toFixed(3) ?? '—'} / {audioDiag.config_vad_threshold}
                      </p>
                    </div>
                    <div class="bg-dark-900/60 border border-slate-800 rounded-lg p-2.5">
                      <p class="text-[9px] text-slate-500 uppercase tracking-wider font-semibold mb-0.5">Mic Gain</p>
                      <p class="text-sm font-bold font-mono text-cyan-accent">{audioDiag.config_mic_gain}x</p>
                    </div>
                  </div>
                )
              ) : (
                <p class="text-xs text-slate-500 italic">Click "RUN DIAGNOSTIC" to inspect the live audio pipeline state. Check if the VAD thread is running and models are loaded after startup.</p>
              )}
              {audioDiag && !audioDiag.error && !audioDiag.stream_active && (
                <div class="mt-2 p-3 bg-red-950/40 border border-red-500/30 rounded-lg text-xs text-red-300">
                  ⚠ Stream is NOT active. Go to Terminal tab and click <b>MIC ACTIVE</b> button to toggle it, or check if audio device index is valid.
                </div>
              )}
              {audioDiag && !audioDiag.error && audioDiag.last_rms < 0.0001 && audioDiag.stream_active && (
                <div class="mt-2 p-3 bg-amber-950/40 border border-amber-500/30 rounded-lg text-xs text-amber-300">
                  ⚠ Absolute silence detected (RMS ≈ 0). The mic hardware isn't sending signal. Check: Windows Privacy Settings → Microphone → Allow desktop apps to access your microphone.
                </div>
              )}
              {audioDiag && !audioDiag.error && !audioDiag.processing_thread_alive && (
                <div class="mt-2 p-3 bg-red-950/40 border border-red-500/30 rounded-lg text-xs text-red-300">
                  ⚠ VAD processing thread is NOT running. The models may still be loading (wait 30-60s after startup), or an error crashed the thread. Check app.log for details.
                </div>
              )}
            </div>

            {/* API Key pools Section */}
            <div class="p-6 rounded-xl border border-slate-800/80 bg-dark-800/20 backdrop-blur-sm space-y-4">
              <div class="flex items-center gap-2">
                <Key class="w-5 h-5 text-cyan-accent" />
                <h3 class="font-bold text-sm tracking-wider">CLOUD API KEY POOLS</h3>
              </div>
              <p class="text-xs text-slate-400 leading-relaxed">
                Add or remove free API keys. The system rotates these dynamically to bypass rate limit constraints (HTTP 429 errors).
              </p>
              
              <div class="grid grid-cols-1 md:grid-cols-2 gap-6">
                
                {/* Gemini Pool */}
                <div class="space-y-2">
                  <label class="text-xs font-bold text-slate-400 tracking-wider">GEMINI DEVELOPER KEYS ({config.api_keys.gemini.length})</label>
                  <div class="space-y-1.5 max-h-40 overflow-y-auto border border-slate-800 p-2 rounded-lg bg-dark-900/60">
                    {config.api_keys.gemini.map((k, i) => (
                      <div key={i} class="flex items-center justify-between text-xs font-mono bg-dark-800 px-2 py-1 rounded border border-slate-800">
                        <span>{k.slice(0, 10)}...{k.slice(-8)}</span>
                        <button 
                          onClick={() => {
                            const newG = [...config.api_keys.gemini];
                            newG.splice(i, 1);
                            setConfig({ ...config, api_keys: { ...config.api_keys, gemini: newG } });
                          }}
                          class="text-red-400 hover:text-red-300"
                        >
                          <Trash2 class="w-3.5 h-3.5" />
                        </button>
                      </div>
                    ))}
                    {config.api_keys.gemini.length === 0 && <span class="text-slate-500 text-xs block py-2 text-center">No keys registered.</span>}
                  </div>
                  <button 
                    onClick={() => {
                      const key = prompt("Enter new Gemini API Key:");
                      if (key) setConfig({ ...config, api_keys: { ...config.api_keys, gemini: [...config.api_keys.gemini, key.strip?.() || key] } });
                    }}
                    class="flex items-center gap-1.5 text-xs text-cyan-accent hover:text-cyan-400 font-semibold"
                  >
                    <Plus class="w-3.5 h-3.5" /> Register Gemini Key
                  </button>
                </div>

                {/* Groq Pool */}
                <div class="space-y-2">
                  <label class="text-xs font-bold text-slate-400 tracking-wider">GROQ API KEYS ({config.api_keys.groq.length})</label>
                  <div class="space-y-1.5 max-h-40 overflow-y-auto border border-slate-800 p-2 rounded-lg bg-dark-900/60">
                    {config.api_keys.groq.map((k, i) => (
                      <div key={i} class="flex items-center justify-between text-xs font-mono bg-dark-800 px-2 py-1 rounded border border-slate-800">
                        <span>{k.slice(0, 10)}...{k.slice(-8)}</span>
                        <button 
                          onClick={() => {
                            const newG = [...config.api_keys.groq];
                            newG.splice(i, 1);
                            setConfig({ ...config, api_keys: { ...config.api_keys, groq: newG } });
                          }}
                          class="text-red-400 hover:text-red-300"
                        >
                          <Trash2 class="w-3.5 h-3.5" />
                        </button>
                      </div>
                    ))}
                    {config.api_keys.groq.length === 0 && <span class="text-slate-500 text-xs block py-2 text-center">No keys registered.</span>}
                  </div>
                  <button 
                    onClick={() => {
                      const key = prompt("Enter new Groq API Key:");
                      if (key) setConfig({ ...config, api_keys: { ...config.api_keys, groq: [...config.api_keys.groq, key.strip?.() || key] } });
                    }}
                    class="flex items-center gap-1.5 text-xs text-cyan-accent hover:text-cyan-400 font-semibold"
                  >
                    <Plus class="w-3.5 h-3.5" /> Register Groq Key
                  </button>
                </div>

              </div>
            </div>

            {/* Telegram & System settings */}
            <div class="p-6 rounded-xl border border-slate-800/80 bg-dark-800/20 backdrop-blur-sm grid grid-cols-1 md:grid-cols-2 gap-6">
              
              {/* Telegram settings */}
              <div class="space-y-4">
                <div class="flex items-center gap-2">
                  <MessageSquare class="w-5 h-5 text-cyan-accent" />
                  <h3 class="font-bold text-sm tracking-wider">TELEGRAM REMOTE PORT</h3>
                </div>
                <div class="space-y-2">
                  <label class="text-xs text-slate-400 block font-semibold">BOT TOKEN (API TOKEN)</label>
                  <input 
                    type="password"
                    value={config.telegram.bot_token}
                    onChange={(e) => setConfig({ ...config, telegram: { ...config.telegram, bot_token: e.target.value } })}
                    placeholder="E.g. 123456789:ABCdefGhI..."
                    class="w-full bg-dark-900 border border-slate-800 rounded-lg px-3 py-2 text-xs focus:outline-none focus:border-cyan-accent/50"
                  />
                </div>
                
                {/* Onboarding Telegram box */}
                <div class="p-3 bg-dark-900/60 border border-slate-800/80 rounded-lg space-y-1.5">
                  <div class="flex items-center gap-1.5 text-cyan-accent text-xs font-bold">
                    <Info class="w-3.5 h-3.5" />
                    <span>Telegram Integration Setup</span>
                  </div>
                  <ol class="text-[10px] text-slate-400 list-decimal pl-4 space-y-1 leading-normal">
                    <li>Open Telegram and search for <b class="text-slate-300">@BotFather</b></li>
                    <li>Send <code class="bg-dark-800 px-1 text-cyan-accent">/newbot</code> command and follow instructions.</li>
                    <li>Copy the provided HTTP API token and paste it in the field above.</li>
                    <li>Start a chat with your new bot and send commands from anywhere.</li>
                  </ol>
                </div>
              </div>

              {/* Voice Wake-Word and General Settings */}
              <div class="space-y-4">
                <div class="flex items-center gap-2">
                  <Volume2 class="w-5 h-5 text-cyan-accent" />
                  <h3 class="font-bold text-sm tracking-wider">ACOUSTICS & WAKE</h3>
                </div>
                
                <div class="space-y-2">
                  <label class="text-xs text-slate-400 block font-semibold">WAKE WORD</label>
                  <input 
                    type="text"
                    value={config.voice.wake_word}
                    onChange={(e) => setConfig({ ...config, voice: { ...config.voice, wake_word: e.target.value } })}
                    placeholder="E.g. jarvis"
                    class="w-full bg-dark-900 border border-slate-800 rounded-lg px-3 py-2 text-xs focus:outline-none focus:border-cyan-accent/50"
                  />
                </div>

                <div class="space-y-2">
                  <label class="text-xs text-slate-400 block font-semibold">EDGE-TTS VOICE PROFILE</label>
                  <select 
                    value={config.voice.tts_voice}
                    onChange={(e) => setConfig({ ...config, voice: { ...config.voice, tts_voice: e.target.value } })}
                    class="w-full bg-dark-900 border border-slate-800 rounded-lg px-3 py-2 text-xs focus:outline-none focus:border-cyan-accent/50 text-slate-200"
                  >
                    <option value="en-US-GuyNeural">English (US) - Guy (Male)</option>
                    <option value="en-US-JennyNeural">English (US) - Jenny (Female)</option>
                    <option value="en-GB-SoniaNeural">English (UK) - Sonia (Female)</option>
                    <option value="en-GB-RyanNeural">English (UK) - Ryan (Male)</option>
                    <option value="en-IN-NeerjaNeural">English (India) - Neerja (Female)</option>
                    <option value="en-IN-PrabhatNeural">English (India) - Prabhat (Male)</option>
                  </select>
                </div>
                
                <div class="space-y-2">
                  <label class="text-xs text-slate-400 block font-semibold">BACKEND PORT</label>
                  <input 
                    type="number"
                    value={config.system.port}
                    onChange={(e) => setConfig({ ...config, system: { ...config.system, port: parseInt(e.target.value) || 8000 } })}
                    class="w-full bg-dark-900 border border-slate-800 rounded-lg px-3 py-2 text-xs focus:outline-none focus:border-cyan-accent/50"
                  />
                </div>

                <div class="space-y-2">
                  <label class="text-xs text-slate-400 block font-semibold">MICROPHONE INPUT DEVICE</label>
                  <p class="text-[10px] text-amber-400">⚡ Use WASAPI devices (green) for best results. MME/DirectSound may be silent.</p>
                  <select 
                    value={config.voice.input_device_index === null || config.voice.input_device_index === undefined ? "" : config.voice.input_device_index}
                    onChange={(e) => {
                      const val = e.target.value;
                      setConfig({ 
                        ...config, 
                        voice: { 
                          ...config.voice, 
                          input_device_index: val === "" ? null : parseInt(val) 
                        } 
                      });
                    }}
                    class="w-full bg-dark-900 border border-slate-800 rounded-lg px-3 py-2 text-xs focus:outline-none focus:border-cyan-accent/50 text-slate-200"
                  >
                    <option value="">System Default Input Device</option>
                    {audioDevices.map((dev) => (
                      <option key={dev.index} value={dev.index} style={{color: dev.is_wasapi ? '#34d399' : '#f59e0b'}}>
                        {dev.is_wasapi ? '✓ ' : '⚠ '}[{dev.index}] {dev.name} ({dev.host_api || 'Unknown'}, {dev.channels}ch, {dev.sample_rate}Hz){dev.is_default ? ' [Default]' : ''}
                      </option>
                    ))}
                  </select>
                </div>


                <div class="space-y-2">
                  <label class="text-xs text-slate-400 block font-semibold">MICROPHONE GAIN MULTIPLIER (E.G. 1.0 - 5.0)</label>
                  <input 
                    type="number"
                    step="0.1"
                    value={config.voice.mic_gain === undefined ? 1.0 : config.voice.mic_gain}
                    onChange={(e) => setConfig({ ...config, voice: { ...config.voice, mic_gain: parseFloat(e.target.value) || 1.0 } })}
                    class="w-full bg-dark-900 border border-slate-800 rounded-lg px-3 py-2 text-xs focus:outline-none focus:border-cyan-accent/50"
                  />
                </div>

                <div class="space-y-2">
                  <label class="text-xs text-slate-400 block font-semibold">VAD SENSITIVITY THRESHOLD (0.1 - 0.9, LOWER IS MORE SENSITIVE)</label>
                  <input 
                    type="number"
                    step="0.05"
                    value={config.voice.vad_threshold === undefined ? 0.5 : config.voice.vad_threshold}
                    onChange={(e) => setConfig({ ...config, voice: { ...config.voice, vad_threshold: parseFloat(e.target.value) || 0.5 } })}
                    class="w-full bg-dark-900 border border-slate-800 rounded-lg px-3 py-2 text-xs focus:outline-none focus:border-cyan-accent/50"
                  />
                </div>
              </div>

            </div>

            {/* Save Buttons */}
            <div class="flex justify-end gap-3">
              <button 
                onClick={loadConfig}
                class="bg-dark-800 hover:bg-dark-700 text-slate-300 border border-slate-850 px-5 py-2.5 rounded-lg text-xs font-bold transition-all duration-300"
              >
                RESET VALUES
              </button>
              <button 
                onClick={() => handleSaveConfig(config)}
                class="bg-cyan-accent hover:bg-cyan-400 text-dark-900 px-6 py-2.5 rounded-lg text-xs font-bold glow-cyan glow-cyan-hover transition-all duration-300"
              >
                SAVE PREFERENCES
              </button>
            </div>
          </div>
        )}

        {activeTab === 'personas' && (
          <PersonaStudio httpUrl={httpUrl} />
        )}
      </main>
    </div>
  );
}

// --- Knowledge Graph & Memory Table Component ---
const MemoryManager = ({ httpUrl }) => {
  const [viewMode, setViewMode] = useState('graph'); // 'graph' or 'table'
  const [graphData, setGraphData] = useState({ nodes: [], links: [] });
  const [semanticMemories, setSemanticMemories] = useState([]);
  const [newMemory, setNewMemory] = useState("");
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [editingId, setEditingId] = useState(null);
  const [editContent, setEditContent] = useState("");
  const containerRef = useRef(null);

  const fetchGraph = async () => {
    try {
      const res = await fetch(`${httpUrl}/api/knowledge-graph`);
      const data = await res.json();
      setGraphData(data);
    } catch (e) {
      console.error("Failed to fetch graph data", e);
    }
  };

  const fetchSemanticMemories = async () => {
    try {
      const res = await fetch(`${httpUrl}/api/memories/semantic`);
      const data = await res.json();
      setSemanticMemories(data);
    } catch (e) {
      console.error("Failed to fetch semantic memories", e);
    }
  };

  useEffect(() => {
    fetchGraph();
    fetchSemanticMemories();
    const interval = setInterval(() => {
      fetchGraph();
      if (viewMode === 'table') fetchSemanticMemories();
    }, 10000);
    return () => clearInterval(interval);
  }, [httpUrl, viewMode]);

  const handleAddMemory = async () => {
    if (!newMemory.trim()) return;
    setIsSubmitting(true);
    try {
      await fetch(`${httpUrl}/api/memories/semantic`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ content: newMemory.trim() })
      });
      setNewMemory("");
      fetchSemanticMemories();
      fetchGraph(); // Trigger a graph update immediately
    } catch (e) {
      console.error("Failed to add memory", e);
    } finally {
      setIsSubmitting(false);
    }
  };

  const handleDeleteSemantic = async (id) => {
    try {
      await fetch(`${httpUrl}/api/memories/semantic/${id}`, { method: 'DELETE' });
      fetchSemanticMemories();
    } catch (e) {
      console.error("Failed to delete memory", e);
    }
  };

  const handleSaveEdit = async (id) => {
    if (!editContent.trim()) return;
    try {
      await fetch(`${httpUrl}/api/memories/semantic/${id}`, {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ content: editContent.trim() })
      });
      setEditingId(null);
      fetchSemanticMemories();
    } catch (e) {
      console.error("Failed to update memory", e);
    }
  };

  const handleDeleteEdge = async (source, target, relation) => {
    try {
      await fetch(`${httpUrl}/api/knowledge-graph/edge`, {
        method: 'DELETE',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ source, target, relation })
      });
      fetchGraph();
    } catch (e) {
      console.error("Failed to delete edge", e);
    }
  };

  return (
    <div className="w-full h-full flex flex-col relative pt-16">
      
      {/* Toggle Controls */}
      <div className="absolute top-4 right-6 z-20 flex bg-dark-800/80 p-1 rounded-lg border border-slate-700/60 shadow-lg backdrop-blur-sm">
        <button 
          onClick={() => setViewMode('graph')}
          className={`px-4 py-1.5 rounded-md text-xs font-bold tracking-wider transition-all ${viewMode === 'graph' ? 'bg-cyan-accent text-dark-900 glow-cyan' : 'text-slate-400 hover:text-slate-200'}`}
        >
          GRAPH VIEW
        </button>
        <button 
          onClick={() => setViewMode('table')}
          className={`px-4 py-1.5 rounded-md text-xs font-bold tracking-wider transition-all ${viewMode === 'table' ? 'bg-cyan-accent text-dark-900 glow-cyan' : 'text-slate-400 hover:text-slate-200'}`}
        >
          TABLE VIEW
        </button>
      </div>

      <div ref={containerRef} className="flex-1 w-full h-full relative">
        {viewMode === 'graph' ? (
          graphData.nodes.length === 0 ? (
            <div className="w-full h-full flex items-center justify-center text-slate-500 font-mono text-sm animate-pulse">
              NO MEMORIES IN KNOWLEDGE GRAPH YET...
            </div>
          ) : (
            <ForceGraph2D
              graphData={graphData}
              width={containerRef.current ? containerRef.current.clientWidth : 800}
              height={containerRef.current ? containerRef.current.clientHeight : 600}
              nodeLabel="name"
              nodeColor={node => node.id === 'USER' ? '#22d3ee' : '#a855f7'}
              linkColor={() => 'rgba(148, 163, 184, 0.4)'}
              nodeRelSize={6}
              linkDirectionalArrowLength={3.5}
              linkDirectionalArrowRelPos={1}
              linkCurvature={0.25}
              linkLabel="name"
              backgroundColor="rgba(15, 23, 42, 0)"
            />
          )
        ) : (
          <div className="w-full h-full p-6 overflow-y-auto space-y-8">
            
            {/* Add Memory Input */}
            <div className="bg-dark-800/40 border border-slate-700/50 rounded-xl p-4 flex gap-3 shadow-lg">
              <input 
                type="text" 
                value={newMemory}
                onChange={(e) => setNewMemory(e.target.value)}
                onKeyDown={(e) => e.key === 'Enter' && handleAddMemory()}
                placeholder="Manually inject a fact into the system's brain..."
                className="flex-1 bg-dark-900/60 border border-slate-700/80 rounded-lg px-4 py-2.5 text-sm text-slate-200 focus:outline-none focus:border-cyan-accent/50 focus:ring-1 focus:ring-cyan-accent/30 font-orbit"
              />
              <button 
                onClick={handleAddMemory}
                disabled={isSubmitting || !newMemory.trim()}
                className="bg-purple-600 hover:bg-purple-500 text-white px-5 py-2.5 rounded-lg font-bold text-xs tracking-widest flex items-center gap-2 transition-all disabled:opacity-50 shadow-[0_0_15px_rgba(147,51,234,0.3)]"
              >
                <Plus className="w-4 h-4" />
                {isSubmitting ? "PROCESSING..." : "INJECT FACT"}
              </button>
            </div>

            <div className="grid grid-cols-1 xl:grid-cols-2 gap-6">
              {/* Semantic Database Table */}
              <div className="bg-dark-800/40 border border-slate-700/50 rounded-xl shadow-lg flex flex-col h-[500px]">
                <div className="p-4 border-b border-slate-700/50 bg-dark-850/80 rounded-t-xl">
                  <h3 className="font-bold text-cyan-accent text-sm tracking-widest flex items-center gap-2">
                    <MessageSquare className="w-4 h-4" />
                    RAW SEMANTIC FACTS
                  </h3>
                  <p className="text-[10px] text-slate-400 mt-0.5">Facts used by agents for contextual search</p>
                </div>
                <div className="flex-1 overflow-y-auto p-2">
                  {semanticMemories.length === 0 ? (
                    <div className="h-full flex items-center justify-center text-xs text-slate-500 italic">No semantic facts stored.</div>
                  ) : (
                    <table className="w-full text-left border-collapse">
                      <thead>
                        <tr className="border-b border-slate-700/50 text-[10px] text-slate-400 uppercase tracking-wider">
                          <th className="p-3 font-semibold w-[20%]">Category</th>
                          <th className="p-3 font-semibold w-[65%]">Content</th>
                          <th className="p-3 font-semibold text-center w-[15%]">Action</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-800/50">
                        {semanticMemories.map(mem => (
                          <tr key={mem.id} className="hover:bg-slate-800/30 transition-colors group">
                            <td className="p-3 text-xs text-purple-300 font-mono">{mem.category}</td>
                            <td className="p-3 text-sm text-slate-200 font-orbit leading-relaxed">
                              {editingId === mem.id ? (
                                <input
                                  type="text"
                                  value={editContent}
                                  onChange={(e) => setEditContent(e.target.value)}
                                  onKeyDown={(e) => e.key === 'Enter' && handleSaveEdit(mem.id)}
                                  className="w-full bg-dark-900 border border-purple-500/50 rounded px-2 py-1 text-xs text-slate-200 focus:outline-none"
                                  autoFocus
                                />
                              ) : (
                                mem.content
                              )}
                            </td>
                            <td className="p-3 text-center flex items-center justify-center gap-1 opacity-0 group-hover:opacity-100 transition-opacity">
                              {editingId === mem.id ? (
                                <>
                                  <button onClick={() => handleSaveEdit(mem.id)} className="text-green-400 hover:text-green-300 p-1 rounded transition-colors" title="Save Edit">
                                    <Check className="w-4 h-4" />
                                  </button>
                                  <button onClick={() => setEditingId(null)} className="text-slate-400 hover:text-slate-200 p-1 rounded transition-colors" title="Cancel Edit">
                                    <X className="w-4 h-4" />
                                  </button>
                                </>
                              ) : (
                                <>
                                  <button 
                                    onClick={() => { setEditingId(mem.id); setEditContent(mem.content); }}
                                    className="text-slate-500 hover:text-purple-400 p-1 rounded transition-colors"
                                    title="Edit Memory"
                                  >
                                    <Edit2 className="w-3.5 h-3.5" />
                                  </button>
                                  <button 
                                    onClick={() => handleDeleteSemantic(mem.id)}
                                    className="text-slate-500 hover:text-red-400 p-1 rounded transition-colors"
                                    title="Delete Semantic Memory"
                                  >
                                    <Trash2 className="w-3.5 h-3.5" />
                                  </button>
                                </>
                              )}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  )}
                </div>
              </div>

              {/* Knowledge Graph Table */}
              <div className="bg-dark-800/40 border border-slate-700/50 rounded-xl shadow-lg flex flex-col h-[500px]">
                <div className="p-4 border-b border-slate-700/50 bg-dark-850/80 rounded-t-xl">
                  <h3 className="font-bold text-purple-400 text-sm tracking-widest flex items-center gap-2">
                    <Cpu className="w-4 h-4" />
                    KNOWLEDGE GRAPH TRIPLES
                  </h3>
                  <p className="text-[10px] text-slate-400 mt-0.5">Relational graph edges passively extracted by the Supervisor</p>
                </div>
                <div className="flex-1 overflow-y-auto p-2">
                  {graphData.links.length === 0 ? (
                    <div className="h-full flex items-center justify-center text-xs text-slate-500 italic">No graph relationships extracted.</div>
                  ) : (
                    <table className="w-full text-left border-collapse">
                      <thead>
                        <tr className="border-b border-slate-700/50 text-[10px] text-slate-400 uppercase tracking-wider">
                          <th className="p-3 font-semibold w-[25%]">Source (Node)</th>
                          <th className="p-3 font-semibold w-[25%] text-cyan-accent">Relation</th>
                          <th className="p-3 font-semibold w-[35%]">Target (Node)</th>
                          <th className="p-3 font-semibold text-center w-[15%]">Action</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-800/50">
                        {graphData.links.map((link, idx) => {
                          const source = typeof link.source === 'object' ? link.source.id : link.source;
                          const target = typeof link.target === 'object' ? link.target.id : link.target;
                          return (
                            <tr key={idx} className="hover:bg-slate-800/30 transition-colors group">
                              <td className="p-3 text-xs font-bold text-slate-300">{source}</td>
                              <td className="p-3 text-[11px] font-mono font-bold text-cyan-accent/80 bg-cyan-900/10 rounded px-2">{link.name}</td>
                              <td className="p-3 text-xs text-slate-300">{target}</td>
                              <td className="p-3 text-center">
                                <button 
                                  onClick={() => handleDeleteEdge(source, target, link.name)}
                                  className="text-slate-600 hover:text-red-400 p-1.5 rounded transition-colors opacity-0 group-hover:opacity-100"
                                  title="Delete Graph Edge"
                                >
                                  <Trash2 className="w-4 h-4" />
                                </button>
                              </td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  )}
                </div>
              </div>

            </div>
          </div>
        )}
      </div>
    </div>
  );
};

// --- Persona Studio Component ---
export const PersonaStudio = ({ httpUrl }) => {
  const [selectedAgent, setSelectedAgent] = React.useState('Supervisor');
  const [personaContent, setPersonaContent] = React.useState("");
  const [isSaving, setIsSaving] = React.useState(false);
  const [saveStatus, setSaveStatus] = React.useState("");

  const agents = ['Supervisor', 'MemoryAgent', 'CodingAgent', 'AssistantAgent', 'SocialAgent'];

  const defaultTemplate = `# Identity & Backstory
[Write a detailed backstory for this agent here. What are their goals? Who are they?]

# Tone & Communication Style
[How do they speak? Are they formal, casual, sarcastic, robotic?]

# Strict Rules (Forbidden Actions)
- [Rule 1]
- [Rule 2]
`;

  React.useEffect(() => {
    fetchPersona(selectedAgent);
  }, [selectedAgent]);

  const fetchPersona = async (agentName) => {
    try {
      setSaveStatus("");
      const res = await fetch(`${httpUrl}/api/personas/${agentName}`);
      const data = await res.json();
      setPersonaContent(data.content || defaultTemplate);
    } catch (e) {
      console.error("Failed to fetch persona", e);
      setPersonaContent(defaultTemplate);
    }
  };

  const handleSave = async () => {
    setIsSaving(true);
    setSaveStatus("");
    try {
      await fetch(`${httpUrl}/api/personas/${selectedAgent}`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ content: personaContent })
      });
      setSaveStatus("Saved successfully!");
    } catch (e) {
      console.error("Failed to save persona", e);
      setSaveStatus("Failed to save.");
    }
    setIsSaving(false);
    setTimeout(() => setSaveStatus(""), 3000);
  };

  return (
    <div className="flex-1 overflow-y-auto p-8 space-y-6">
      <div className="flex items-center justify-between">
        <div>
          <h2 className="text-xl font-bold font-orbit text-cyan-accent glow-cyan">PERSONA STUDIO</h2>
          <p className="text-sm text-slate-400 mt-1">Define the immutable Base Personas for your agents using Markdown.</p>
        </div>
        <div className="flex items-center gap-4">
          <select 
            value={selectedAgent}
            onChange={(e) => setSelectedAgent(e.target.value)}
            className="bg-dark-800 border border-slate-700 rounded-lg px-4 py-2 text-sm text-slate-200 focus:outline-none focus:border-cyan-accent"
          >
            {agents.map(a => <option key={a} value={a}>{a}</option>)}
          </select>
          <button 
            onClick={handleSave}
            disabled={isSaving}
            className="bg-purple-600 hover:bg-purple-500 disabled:opacity-50 text-white px-6 py-2 rounded-lg font-bold text-xs tracking-widest shadow-[0_0_15px_rgba(147,51,234,0.3)] transition-all"
          >
            {isSaving ? "SAVING..." : "SAVE PERSONA"}
          </button>
        </div>
      </div>
      
      {saveStatus && <div className={`text-xs font-bold ${saveStatus.includes('success') ? 'text-green-400' : 'text-red-400'}`}>{saveStatus}</div>}

      <div className="h-[600px] rounded-xl overflow-hidden border border-slate-700/50 shadow-lg">
        <textarea
          value={personaContent}
          onChange={(e) => setPersonaContent(e.target.value)}
          className="w-full h-full bg-dark-900/60 p-6 text-sm text-slate-200 font-mono focus:outline-none resize-none leading-relaxed"
          placeholder="Write your markdown persona here..."
          spellCheck="false"
        />
      </div>
    </div>
  );
};

