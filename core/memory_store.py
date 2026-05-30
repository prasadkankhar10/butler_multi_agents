import sqlite3
import json
import time
import numpy as np
import logging

logger = logging.getLogger("MemoryStore")

class MemoryStore:
    def __init__(self, db_path="butler_memory.db"):
        self.db_path = db_path
        self.init_db()

    def get_connection(self):
        return sqlite3.connect(self.db_path)

    def init_db(self):
        with self.get_connection() as conn:
            cursor = conn.cursor()
            
            # Table for key-value user profile information
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS user_profile (
                    key TEXT PRIMARY KEY,
                    value TEXT,
                    updated_at REAL
                )
            """)
            
            # Table for evolving agent personas
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS agent_personas (
                    agent_name TEXT PRIMARY KEY,
                    traits TEXT,
                    updated_at REAL
                )
            """)
            
            # Knowledge Graph: Nodes
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS kg_nodes (
                    id TEXT PRIMARY KEY,
                    label TEXT,
                    type TEXT
                )
            """)
            
            # Knowledge Graph: Edges
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS kg_edges (
                    source TEXT,
                    target TEXT,
                    relation TEXT,
                    UNIQUE(source, target, relation)
                )
            """)
            
            # Table for semantic memories (conversations, facts, preferences)
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS memories (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    category TEXT,
                    content TEXT,
                    created_at REAL,
                    embedding BLOB
                )
            """)
            
            conn.commit()
        logger.info("Database initialized successfully.")

    # --- Knowledge Graph Management ---
    def add_kg_triple(self, source, relation, target):
        """Add a Node-Edge-Node triple to the Knowledge Graph."""
        source_id = source.upper().replace(" ", "_")
        target_id = target.upper().replace(" ", "_")
        
        with self.get_connection() as conn:
            cursor = conn.cursor()
            # Insert Source Node
            cursor.execute("INSERT OR IGNORE INTO kg_nodes (id, label, type) VALUES (?, ?, ?)", 
                           (source_id, source, "entity"))
            # Insert Target Node
            cursor.execute("INSERT OR IGNORE INTO kg_nodes (id, label, type) VALUES (?, ?, ?)", 
                           (target_id, target, "entity"))
            # Insert Edge
            cursor.execute("INSERT OR IGNORE INTO kg_edges (source, target, relation) VALUES (?, ?, ?)",
                           (source_id, target_id, relation.upper()))
            conn.commit()

    def get_full_graph(self):
        """Returns the full KG as a JSON dict format suited for react-force-graph."""
        with self.get_connection() as conn:
            cursor = conn.cursor()
            nodes = [{"id": row[0], "name": row[1], "val": 1} for row in cursor.execute("SELECT id, label FROM kg_nodes").fetchall()]
            links = [{"source": row[0], "target": row[1], "name": row[2]} for row in cursor.execute("SELECT source, target, relation FROM kg_edges").fetchall()]
            
            # Add a central "User" node if nodes exist but User doesn't
            if nodes and not any(n["id"] == "USER" for n in nodes):
                nodes.append({"id": "USER", "name": "You", "val": 2})
                
            return {"nodes": nodes, "links": links}

    # --- Agent Personas Management ---
    def get_agent_persona(self, agent_name):
        with self.get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT traits FROM agent_personas WHERE agent_name = ?", (agent_name,))
            row = cursor.fetchone()
            return row[0] if row else ""

    def append_agent_trait(self, agent_name, new_trait):
        current_traits = self.get_agent_persona(agent_name)
        updated_traits = f"{current_traits}\n- {new_trait}".strip() if current_traits else f"- {new_trait}"
        with self.get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute(
                "INSERT OR REPLACE INTO agent_personas (agent_name, traits, updated_at) VALUES (?, ?, ?)",
                (agent_name, updated_traits, time.time())
            )
            conn.commit()
            
    def clear_agent_persona(self, agent_name):
        with self.get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("DELETE FROM agent_personas WHERE agent_name = ?", (agent_name,))
            conn.commit()

    # --- Profile Key-Value Management ---
    def set_profile_value(self, key, value):
        with self.get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute(
                "INSERT OR REPLACE INTO user_profile (key, value, updated_at) VALUES (?, ?, ?)",
                (key, str(value), time.time())
            )
            conn.commit()

    def get_profile_value(self, key, default=None):
        with self.get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT value FROM user_profile WHERE key = ?", (key,))
            row = cursor.fetchone()
            return row[0] if row else default

    def get_all_profile(self):
        with self.get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT key, value FROM user_profile")
            return dict(cursor.fetchall())

    def clear_all_memory(self):
        """Wipes all semantic memories, profile data, and the Knowledge Graph."""
        with self.get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("DELETE FROM memories")
            cursor.execute("DELETE FROM user_profile")
            cursor.execute("DELETE FROM kg_nodes")
            cursor.execute("DELETE FROM kg_edges")
            conn.commit()

    # --- Semantic Memory Storage ---
    def save_memory(self, category, content, embedding_vector):
        """
        Save a semantic memory.
        embedding_vector is a list/array of floats.
        """
        # Convert embedding to binary BLOB (float32 array)
        emb_array = np.array(embedding_vector, dtype=np.float32)
        emb_blob = emb_array.tobytes()
        
        with self.get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute(
                "INSERT INTO memories (category, content, created_at, embedding) VALUES (?, ?, ?, ?)",
                (category, content, time.time(), emb_blob)
            )
            conn.commit()
        logger.info(f"Saved memory of category '{category}'")

    # --- Semantic Memory Retrieval ---
    def search_memories(self, query_embedding, category=None, top_n=5):
        """
        Perform cosine similarity search on stored embeddings.
        """
        query_vector = np.array(query_embedding, dtype=np.float32)
        norm_query = np.linalg.norm(query_vector)
        if norm_query == 0:
            return []

        with self.get_connection() as conn:
            cursor = conn.cursor()
            if category:
                cursor.execute("SELECT id, category, content, created_at, embedding FROM memories WHERE category = ?", (category,))
            else:
                cursor.execute("SELECT id, category, content, created_at, embedding FROM memories")
            
            rows = cursor.fetchall()
            
        results = []
        for row_id, cat, content, created, emb_blob in rows:
            if not emb_blob:
                continue
            # Convert binary back to float32 array
            emb_vector = np.frombuffer(emb_blob, dtype=np.float32)
            
            # Compute cosine similarity
            norm_emb = np.linalg.norm(emb_vector)
            if norm_emb == 0:
                continue
            
            similarity = np.dot(query_vector, emb_vector) / (norm_query * norm_emb)
            results.append({
                "id": row_id,
                "category": cat,
                "content": content,
                "created_at": created,
                "similarity": float(similarity)
            })

        # Sort by similarity descending
        results.sort(key=lambda x: x["similarity"], reverse=True)
        return results[:top_n]

    def get_all_semantic_memories(self):
        """Retrieve all semantic memories for UI display, excluding the raw binary embedding."""
        with self.get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT id, category, content, created_at FROM memories ORDER BY created_at DESC")
            rows = cursor.fetchall()
            return [{"id": r[0], "category": r[1], "content": r[2], "created_at": r[3]} for r in rows]

    def delete_semantic_memory(self, mem_id):
        """Delete a specific semantic memory by ID."""
        with self.get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("DELETE FROM memories WHERE id = ?", (mem_id,))
            conn.commit()

    def update_semantic_memory(self, mem_id, new_content, new_embedding):
        """Update a semantic memory's content and embedding vector."""
        emb_array = np.array(new_embedding, dtype=np.float32)
        emb_blob = emb_array.tobytes()
        with self.get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("UPDATE memories SET content = ?, embedding = ? WHERE id = ?", (new_content, emb_blob, mem_id))
            conn.commit()

    def delete_kg_edge(self, source, target, relation):
        """Delete a specific edge (and potentially orphaned nodes) from the Knowledge Graph."""
        with self.get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute(
                "DELETE FROM kg_edges WHERE source = ? AND target = ? AND relation = ?", 
                (source, target, relation)
            )
            
            # Clean up orphaned nodes (nodes that have no edges connecting to/from them)
            cursor.execute("""
                DELETE FROM kg_nodes 
                WHERE id NOT IN (SELECT source FROM kg_edges) 
                  AND id NOT IN (SELECT target FROM kg_edges)
                  AND id != 'USER'
            """)
            conn.commit()
