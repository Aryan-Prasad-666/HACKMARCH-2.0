from typing import TypedDict, Optional, List, Dict
from langgraph.graph import StateGraph, END
from langchain_groq import ChatGroq
from langchain_cohere import ChatCohere
from langchain_community.embeddings import HuggingFaceEmbeddings
from langchain_community.vectorstores import Chroma
from langchain.schema import Document
from sarvamai import SarvamAI
from dotenv import load_dotenv
from flask import Flask, request, render_template, jsonify
import os
import re
import json
import logging
import time
import uuid
from datetime import datetime
from logging.handlers import RotatingFileHandler

# ---------------- SETUP ----------------
load_dotenv()
app = Flask(__name__)
app.secret_key = os.urandom(24)

OUTPUT_DIR = "outputs"
os.makedirs(OUTPUT_DIR, exist_ok=True)

# ---------------- LOGGING ----------------
logger = logging.getLogger("unfoldai")
logger.setLevel(logging.INFO)

log_file_path = os.path.join(
    OUTPUT_DIR,
    f"unfoldai_{datetime.now().strftime('%Y%m%d_%H%M%S')}.log"
)

file_handler = RotatingFileHandler(log_file_path, maxBytes=5 * 1024 * 1024, backupCount=2)
formatter = logging.Formatter("%(asctime)s | %(levelname)s | %(message)s")
file_handler.setFormatter(formatter)
logger.addHandler(file_handler)

console_handler = logging.StreamHandler()
console_handler.setFormatter(formatter)
logger.addHandler(console_handler)

# ---------------- API KEYS ----------------
groq_key = os.getenv("GROQ_KEERTHANA_KEY")
cohere_key = os.getenv("COHERE_API_KEY")
sarvam_key = os.getenv("SARVAM_API_KEY")

if not all([groq_key, cohere_key, sarvam_key]):
    raise ValueError("Missing API keys in .env")

# ---------------- LIMITS ----------------
MAX_PROMPT_CHARS = 6000
MAX_MEMORY_CHARS = 1000
MAX_SUMMARY_CHARS = 1800

# ---------------- MODELS ----------------
generator_llm = ChatGroq(model="openai/gpt-oss-120b", api_key=groq_key, temperature=0.6)
critic_llm = ChatGroq(model="llama-3.3-70b-versatile", api_key=groq_key, temperature=0.3)
teacher_llm = ChatGroq(model="llama-3.3-70b-versatile", api_key=groq_key, temperature=0.4)
validator_llm = ChatGroq(model="qwen/qwen3-32b", api_key=groq_key, temperature=0.1)
summarizer_llm = ChatCohere(api_key=cohere_key, temperature=0.3)

# ---------------- MEMORY ----------------
embedding_model = HuggingFaceEmbeddings(model_name="sentence-transformers/all-MiniLM-L6-v2")
vector_store = Chroma(
    collection_name="unfoldai_memory",
    embedding_function=embedding_model,
    persist_directory="./memory_db"
)

# ---------------- SARVAM ----------------
sarvam_client = SarvamAI(api_subscription_key=sarvam_key)

# ---------------- STORES ----------------
exploration_trees = {}
concept_graphs = {}


# ---------------- UTILITIES ----------------
def safe_invoke(llm, prompt, node_name="LLM", retries=3, base_delay=2):
    for attempt in range(retries):
        try:
            logger.info(f"{node_name} | Attempt {attempt + 1}")
            response = llm.invoke(prompt[:MAX_PROMPT_CHARS]).content
            logger.info(f"{node_name} | Success")
            return response
        except Exception as e:
            logger.warning(f"{node_name} | Fail {attempt + 1} | {e}")
            if attempt < retries - 1:
                time.sleep(base_delay * (2 ** attempt))
            else:
                raise


def sanitize_mermaid_id(text):
    safe = re.sub(r'[^a-zA-Z0-9]', '_', text)
    safe = re.sub(r'_+', '_', safe).strip('_')
    if not safe or safe[0].isdigit():
        safe = 'n_' + safe
    return safe[:30]


def sanitize_mermaid_label(text):
    text = text.replace('"', "'").replace('[', '(').replace(']', ')')
    text = text.replace('{', '(').replace('}', ')').replace('<', '').replace('>', '')
    text = text.replace('|', '-').replace('#', '').replace('&', 'and')
    text = text.replace('\n', ' ').replace('\\', '')
    return text.strip()[:40]


def fix_llm_json(raw_text):
    """
    Attempt to fix common JSON issues from LLM output.
    LLMs often produce broken JSON with:
    - Unescaped quotes inside strings
    - Trailing commas
    - Missing commas
    - Single quotes instead of double
    - Unquoted keys
    """
    # Extract the JSON array portion
    match = re.search(r'\[', raw_text)
    if not match:
        return None

    # Find matching closing bracket
    start = match.start()
    depth = 0
    end = start
    for i in range(start, len(raw_text)):
        if raw_text[i] == '[':
            depth += 1
        elif raw_text[i] == ']':
            depth -= 1
            if depth == 0:
                end = i + 1
                break

    if depth != 0:
        # No matching bracket found, try adding one
        json_str = raw_text[start:] + ']'
    else:
        json_str = raw_text[start:end]

    # Fix common issues
    # 1. Replace single quotes with double quotes (but not inside strings)
    # 2. Remove trailing commas before ] or }
    json_str = re.sub(r',\s*([}\]])', r'\1', json_str)

    # 3. Try to fix unescaped quotes in values
    # Replace ": "value with "quotes" inside" with properly escaped version
    def escape_inner_quotes(m):
        key_part = m.group(1)
        value = m.group(2)
        # Escape any unescaped double quotes inside the value
        fixed_value = value.replace('\\"', '##ESCAPED##')
        fixed_value = fixed_value.replace('"', '\\"')
        fixed_value = fixed_value.replace('##ESCAPED##', '\\"')
        return f'{key_part}"{fixed_value}"'

    # Try to parse as-is first
    try:
        return json.loads(json_str)
    except json.JSONDecodeError:
        pass

    # Fix: remove control characters
    json_str = re.sub(r'[\x00-\x1f\x7f]', ' ', json_str)

    try:
        return json.loads(json_str)
    except json.JSONDecodeError:
        pass

    # Fix: try replacing problematic characters in string values
    # Find all string values and escape internal quotes
    fixed = []
    in_string = False
    escape_next = False
    string_start = -1

    for i, ch in enumerate(json_str):
        if escape_next:
            fixed.append(ch)
            escape_next = False
            continue
        if ch == '\\':
            fixed.append(ch)
            escape_next = True
            continue
        if ch == '"':
            if not in_string:
                in_string = True
                string_start = i
                fixed.append(ch)
            else:
                # Check if this quote ends the string or is internal
                # Look ahead for : , ] }
                rest = json_str[i + 1:].lstrip()
                if rest and rest[0] in ':,]}\n':
                    in_string = False
                    fixed.append(ch)
                else:
                    # Internal quote - escape it
                    fixed.append('\\"')
        else:
            fixed.append(ch)

    fixed_str = ''.join(fixed)

    try:
        return json.loads(fixed_str)
    except json.JSONDecodeError:
        pass

    # Last resort: extract individual objects with regex
    objects = []
    # Match patterns like {"term": "...", ...}
    obj_pattern = r'\{[^{}]*"term"\s*:\s*"([^"]*)"[^{}]*\}'
    for m in re.finditer(obj_pattern, json_str):
        obj_str = m.group(0)
        try:
            obj = json.loads(obj_str)
            objects.append(obj)
        except json.JSONDecodeError:
            # Extract just the term
            term = m.group(1)
            if term:
                objects.append({"term": term})

    if objects:
        return objects

    return None


def parse_concepts_from_response(response_text):
    """Extract concepts from critic output with robust parsing."""
    concepts = []

    # ---- Strategy 1: Fix and parse JSON ----
    json_result = fix_llm_json(response_text)
    if json_result and isinstance(json_result, list):
        for item in json_result:
            if isinstance(item, dict) and item.get("term"):
                term = str(item["term"]).strip()
                if len(term) < 2 or len(term) > 60:
                    continue

                related = item.get("related_to", [])
                if isinstance(related, str):
                    related = [r.strip() for r in related.split(",") if r.strip()]
                if not isinstance(related, list):
                    related = []

                concepts.append({
                    "term": term,
                    "difficulty": str(item.get("difficulty", "medium")).lower().strip(),
                    "context": str(item.get("context", ""))[:200],
                    "why_confusing": str(item.get("why_confusing", ""))[:200],
                    "category": str(item.get("category", "general")).lower().strip(),
                    "related_to": [str(r).strip() for r in related[:5]]
                })
            elif isinstance(item, str) and 2 < len(item.strip()) < 60:
                concepts.append({
                    "term": item.strip(),
                    "difficulty": "medium",
                    "context": "", "why_confusing": "",
                    "category": "general", "related_to": []
                })

        if concepts:
            logger.info(f"PARSE | JSON strategy: {len(concepts)} concepts")
            return concepts[:12]

    # ---- Strategy 2: Line-by-line extraction ----
    # Look for numbered lists, bullet points, bold terms
    seen_terms = set()
    patterns = [
        # 1. **Term** (difficulty) - description
        r'(?:\d+[\.\)]\s*)\*\*(.+?)\*\*',
        # - **Term**: description
        r'[-•*]\s*\*\*(.+?)\*\*',
        # Term: "something" or Term - something
        r'(?:^|\n)\s*[-•*\d.]*\s*["\']?([A-Z][a-zA-Z\s/\-]{2,40})["\']?\s*(?:[\(:\-])',
        # `term` backtick
        r'`([^`]{2,40})`',
        # "term" in quotes after Concept/Term keyword
        r'(?:concept|term|key term|topic)\s*(?:\d+)?[:\-]\s*["\']?(.+?)["\']?\s*(?:\n|$|\()',
    ]

    for pattern in patterns:
        matches = re.findall(pattern, response_text, re.IGNORECASE | re.MULTILINE)
        for m in matches:
            term = m.strip().rstrip('.:,;')
            if 2 < len(term) < 50 and term.lower() not in seen_terms:
                # Skip common false positives
                skip_words = {'the', 'and', 'for', 'that', 'this', 'with', 'from', 'are', 'was',
                              'has', 'have', 'been', 'will', 'can', 'may', 'not', 'but',
                              'strengths', 'weaknesses', 'missing', 'suggestions', 'critique',
                              'confusion points', 'concepts', 'part 1', 'part 2', 'part 3',
                              'improvement suggestions', 'overall assessment'}
                if term.lower() in skip_words:
                    continue

                seen_terms.add(term.lower())
                concepts.append({
                    "term": term,
                    "difficulty": "medium",
                    "context": "", "why_confusing": "",
                    "category": "general", "related_to": []
                })

    # ---- Strategy 3: Extract from structured sections ----
    if not concepts:
        # Look for CONCEPTS section
        concepts_section = re.search(
            r'(?:CONCEPTS|KEY CONCEPTS|EXTRACTED CONCEPTS|IMPORTANT TERMS).*?(?:===|\n\n|\Z)',
            response_text, re.DOTALL | re.IGNORECASE
        )
        if concepts_section:
            section_text = concepts_section.group(0)
            # Extract any capitalized multi-word phrases
            phrases = re.findall(r'(?:^|\n)\s*[-•*\d.]*\s*([A-Z][a-zA-Z\s/\-]{2,35})', section_text)
            for phrase in phrases:
                term = phrase.strip()
                if term.lower() not in seen_terms and len(term) > 2:
                    seen_terms.add(term.lower())
                    concepts.append({
                        "term": term,
                        "difficulty": "medium",
                        "context": "", "why_confusing": "",
                        "category": "general", "related_to": []
                    })

    # Normalize difficulty values
    valid_difficulties = {"easy", "medium", "hard"}
    for c in concepts:
        if c["difficulty"] not in valid_difficulties:
            c["difficulty"] = "medium"

    logger.info(f"PARSE | Total extracted: {len(concepts)} concepts")
    return concepts[:12]


def parse_confusion_points(response_text):
    confusions = []

    # Try multiple section header patterns
    for header_pattern in [
        r'(?:CONFUSION|HARD TO UNDERSTAND|UNCLEAR|CONFUSING).*?:(.*?)(?:===|\n\n[A-Z]|\Z)',
        r'PART\s*2.*?:(.*?)(?:===|PART\s*3|\Z)',
    ]:
        section = re.search(header_pattern, response_text, re.DOTALL | re.IGNORECASE)
        if section:
            items = re.findall(r'[-•*]\s*(.+?)(?:\n|$)', section.group(1))
            confusions = [i.strip() for i in items if len(i.strip()) > 5]
            if confusions:
                break

    return confusions[:5]


def build_mermaid_graph(concepts, query):
    """Build mermaid flowchart code from concepts."""
    if not concepts:
        root_label = sanitize_mermaid_label(query[:35])
        return f'graph TD\n    ROOT["{root_label}"]\n    style ROOT fill:#6366f1,stroke:#818cf8,color:#fff,stroke-width:2px'

    lines = ["graph TD"]
    lines.append("    classDef root fill:#6366f1,stroke:#818cf8,color:#fff,stroke-width:2px")
    lines.append("    classDef easy fill:#065f46,stroke:#10b981,color:#d1fae5,stroke-width:1.5px")
    lines.append("    classDef medium fill:#78350f,stroke:#f59e0b,color:#fef3c7,stroke-width:1.5px")
    lines.append("    classDef hard fill:#7f1d1d,stroke:#f43f5e,color:#ffe4e6,stroke-width:1.5px")
    lines.append("    classDef explored fill:#5b21b6,stroke:#a78bfa,color:#ede9fe,stroke-width:2.5px")

    root_label = sanitize_mermaid_label(query[:35])
    lines.append(f'    ROOT["{root_label}"]')
    lines.append("    class ROOT root")

    term_to_id = {}

    for i, concept in enumerate(concepts):
        term = concept.get("term", f"Concept {i}")
        difficulty = concept.get("difficulty", "medium")
        category = concept.get("category", "")

        node_id = sanitize_mermaid_id(term) + f"_{i}"
        term_to_id[term.lower().strip()] = node_id

        label = sanitize_mermaid_label(term)

        if difficulty == "easy":
            lines.append(f'    {node_id}["{label}"]')
        elif difficulty == "hard":
            lines.append(f'    {node_id}{{{{"{label}"}}}}')
        else:
            lines.append(f'    {node_id}("{label}")')

        lines.append(f"    class {node_id} {difficulty}")

        if category and category not in ("general", ""):
            edge_label = sanitize_mermaid_label(category)
            lines.append(f"    ROOT -->|{edge_label}| {node_id}")
        else:
            lines.append(f"    ROOT --> {node_id}")

    # Inter-concept relationships
    added_edges = set()
    for concept in concepts:
        term = concept.get("term", "")
        related = concept.get("related_to", [])
        source_id = term_to_id.get(term.lower().strip())
        if not source_id:
            continue

        for rel in related:
            if not isinstance(rel, str):
                continue
            target_id = term_to_id.get(rel.lower().strip())
            if target_id and source_id != target_id:
                edge_key = tuple(sorted([source_id, target_id]))
                if edge_key not in added_edges:
                    lines.append(f"    {source_id} -.-> {target_id}")
                    added_edges.add(edge_key)

    # Category subgraphs
    categories = {}
    for i, concept in enumerate(concepts):
        cat = concept.get("category", "general")
        if cat and cat not in ("general", ""):
            if cat not in categories:
                categories[cat] = []
            node_id = term_to_id.get(concept["term"].lower().strip())
            if node_id:
                categories[cat].append(node_id)

    for cat, members in categories.items():
        if len(members) >= 2:
            sub_id = sanitize_mermaid_id(cat) + "_grp"
            cat_label = sanitize_mermaid_label(cat)
            lines.append(f"    subgraph {sub_id}[{cat_label}]")
            for m in members:
                lines.append(f"        {m}")
            lines.append("    end")
            lines.append(f"    style {sub_id} fill:transparent,stroke:#4b5563,stroke-width:1px,stroke-dasharray:5 5")

    mermaid_code = "\n".join(lines)
    logger.info(f"MERMAID GRAPH | {len(concepts)} concepts | {len(lines)} lines")
    return mermaid_code


def expand_mermaid_graph(existing_mermaid, parent_concept, new_concepts, depth):
    """Add new nodes and edges to existing mermaid code."""
    if not new_concepts:
        return existing_mermaid

    lines = existing_mermaid.split("\n")

    parent_clean = sanitize_mermaid_label(parent_concept)
    parent_id = None

    # Find parent node ID
    for line in lines:
        if parent_clean.lower() in line.lower() and any(c in line for c in ['["', '("', '{{"']):
            match = re.match(r'\s+(\w+)[\[\(\{]', line)
            if match:
                parent_id = match.group(1)
                break

    if not parent_id:
        parent_id = sanitize_mermaid_id(parent_concept) + "_exp"
        lines.append(f'    {parent_id}("{parent_clean}")')
        lines.append(f"    class {parent_id} explored")

    # Mark parent as explored
    new_lines = []
    found_class = False
    for line in lines:
        if f"class {parent_id} " in line and "explored" not in line:
            new_lines.append(f"    class {parent_id} explored")
            found_class = True
        else:
            new_lines.append(line)

    if not found_class:
        new_lines.append(f"    class {parent_id} explored")

    lines = new_lines

    for i, concept in enumerate(new_concepts):
        term = concept.get("term", "") if isinstance(concept, dict) else str(concept)
        if not term or len(term) < 2:
            continue

        difficulty = concept.get("difficulty", "medium") if isinstance(concept, dict) else "medium"
        label = sanitize_mermaid_label(term)
        node_id = sanitize_mermaid_id(term) + f"_d{depth}_{i}"

        # Check if already exists
        already_exists = False
        for line in lines:
            if f'"{label}"' in line and any(c in line for c in ['["', '("', '{{"']):
                already_exists = True
                m = re.match(r'\s+(\w+)[\[\(\{]', line)
                if m:
                    existing_id = m.group(1)
                    edge = f"    {parent_id} ==>|depth {depth}| {existing_id}"
                    if edge not in '\n'.join(lines):
                        lines.append(edge)
                break

        if not already_exists:
            if difficulty == "easy":
                lines.append(f'    {node_id}["{label}"]')
            elif difficulty == "hard":
                lines.append(f'    {node_id}{{{{"{label}"}}}}')
            else:
                lines.append(f'    {node_id}("{label}")')

            lines.append(f"    class {node_id} {difficulty}")
            lines.append(f"    {parent_id} ==>|depth {depth}| {node_id}")

    result = "\n".join(lines)
    logger.info(f"MERMAID EXPANDED | depth {depth} | +{len(new_concepts)} concepts")
    return result


# ---------------- RUE WORKFLOW ----------------
def create_rue_workflow(query, max_iterations=5, depth=0, parent_context=""):

    class GraphState(TypedDict):
        query: str
        parent_context: str
        depth: int
        draft: Optional[str]
        critique: Optional[str]
        concepts: Optional[List[Dict]]
        best_concepts: Optional[List[Dict]]
        confusion_points: Optional[List[str]]
        teacher_explanations: Optional[Dict]
        validation: Optional[str]
        confidence: float
        iteration: int
        final_answer: Optional[str]
        summary: Optional[str]
        generator_output: Optional[str]
        critic_output: Optional[str]
        teacher_output: Optional[str]
        validator_output: Optional[str]
        refinement_outputs: List[str]
        exploration_id: Optional[str]

    workflow = StateGraph(GraphState)

    def generator_node(state):
        logger.info(f"GENERATOR | Depth {state.get('depth', 0)} | {state['query'][:60]}")
        memories = vector_store.similarity_search(state["query"], k=2)
        mem_ctx = "\n".join([d.page_content[:500] for d in memories])[:MAX_MEMORY_CHARS]
        parent_ctx = state.get("parent_context", "")
        d = state.get("depth", 0)

        if d > 0 and parent_ctx:
            prompt = f"""Explain this concept from a larger explanation.

PARENT CONTEXT:
{parent_ctx[:1500]}

CONCEPT: {state['query']}
DEPTH: {d} (deeper = simpler language needed)

1. Explain clearly and simply
2. Use analogies and real-world examples
3. Connect back to parent context
4. Depth 2+ = explain like talking to a 12-year-old

Avoid past mistakes:
{mem_ctx}"""
        else:
            prompt = f"""Answer clearly with structured reasoning.

Question: {state['query']}

1. Comprehensive, well-structured answer
2. Clear headings and sections
3. Examples where helpful
4. Define technical terms when first used

Avoid past failure patterns:
{mem_ctx}"""

        draft = safe_invoke(generator_llm, prompt, "GENERATOR")
        return {
            "draft": draft,
            "generator_output": draft,
            "iteration": 0,
            "refinement_outputs": [],
            "best_concepts": [],
            "exploration_id": str(uuid.uuid4())[:8]
        }

    def critic_node(state):
        logger.info(f"CRITIC | Depth {state.get('depth', 0)}")

        # IMPORTANT: Simplified prompt that produces cleaner JSON
        prompt = f"""Analyze this answer. Extract key concepts as a JSON array.

Question: {state['query']}

Answer:
{state['draft'][:3000]}

Return concepts in this EXACT JSON format (no extra text before the array):

[
  {{"term": "Concept Name", "difficulty": "easy", "category": "category", "context": "how its used", "why_confusing": "why it might confuse", "related_to": ["Other Concept"]}},
  {{"term": "Another Concept", "difficulty": "hard", "category": "category", "context": "usage", "why_confusing": "reason", "related_to": []}}
]

Rules for the JSON:
- difficulty must be exactly "easy", "medium", or "hard"
- Do NOT use special characters in values (no quotes within quotes, no backslashes)
- Keep each value short (under 100 characters)
- Extract 5-10 important concepts
- related_to should reference other concept terms from the same list

After the JSON array, add:

CONFUSION POINTS:
- List confusing parts here

CRITIQUE:
- Strengths and weaknesses here
"""

        response = safe_invoke(critic_llm, prompt, "CRITIC")
        concepts = parse_concepts_from_response(response)
        confusion_points = parse_confusion_points(response)

        # CRITICAL FIX: Preserve best concepts across iterations
        # If this iteration found fewer concepts than previous best, keep the previous best
        previous_best = state.get("best_concepts", [])
        if len(concepts) >= len(previous_best):
            best = concepts
        else:
            best = previous_best
            logger.info(f"CRITIC | Keeping previous best ({len(best)} concepts) over current ({len(concepts)})")

        logger.info(f"CRITIC | This pass: {len(concepts)} | Best: {len(best)}")

        return {
            "critique": response,
            "critic_output": response,
            "concepts": best,
            "best_concepts": best,
            "confusion_points": confusion_points
        }

    def teacher_node(state):
        concepts = state.get("concepts", [])
        confusion_points = state.get("confusion_points", [])
        d = state.get("depth", 0)

        to_explain = [c for c in concepts if c.get("difficulty") in ("medium", "hard")]
        if not to_explain and confusion_points:
            for cp in confusion_points[:3]:
                to_explain.append({"term": cp[:50], "difficulty": "hard",
                                   "context": cp, "why_confusing": cp})
        if not to_explain:
            return {"teacher_explanations": {}, "teacher_output": "All concepts clear."}

        level = "a 10-year-old" if d >= 2 else ("a high school student" if d >= 1 else "a college freshman")
        concept_list = "\n".join([
            f"- {c['term']} ({c['difficulty']}): {c.get('why_confusing', '')}"
            for c in to_explain[:6]
        ])

        prompt = f"""You are the TEACHER agent. Make concepts crystal clear.

Question: {state['query']}
Answer: {state['draft'][:2000]}

Concepts needing explanation:
{concept_list}

For EACH concept:
### [Concept Name]
**Simple Definition**: explain for {level}
**Analogy**: real-world analogy
**Example**: concrete example
**Why It Matters**: importance in context
---"""

        response = safe_invoke(teacher_llm, prompt, "TEACHER")
        explanations = {}
        current = None
        text = []
        for line in response.split("\n"):
            m = re.match(r'###\s*\[?(.+?)\]?\s*$', line)
            if m:
                if current:
                    explanations[current] = "\n".join(text)
                current = m.group(1).strip()
                text = []
            elif current:
                text.append(line)
        if current:
            explanations[current] = "\n".join(text)
        if not explanations:
            explanations["_full"] = response
        return {"teacher_explanations": explanations, "teacher_output": response}

    def validator_node(state):
        d = state.get("depth", 0)
        prompt = f"""Evaluate explanation quality.

Question: {state['query']}
Answer: {state['draft'][:1500]}
Critique: {state['critique'][:800]}
Teacher: {state.get('teacher_output', '')[:1000]}
Depth: {d}

Score strictly (each score must be a decimal between 0.0 and 1.0):
Simplicity: <0.0-1.0>
Correctness: <0.0-1.0>
Completeness: <0.0-1.0>
Non-Repetitiveness: <0.0-1.0>
Concept Coverage: <0.0-1.0>
Confidence: <overall 0.0-1.0>
Reason: <brief one-line reason>"""

        response = safe_invoke(validator_llm, prompt, "VALIDATOR")

        # More robust confidence extraction
        confidence = 0.5
        # Try multiple patterns
        for pattern in [
            r"Confidence:\s*([0-9]+\.?[0-9]*)",
            r"confidence.*?([0-9]+\.?[0-9]*)",
            r"overall.*?([0-9]+\.?[0-9]*)",
        ]:
            match = re.search(pattern, response, re.IGNORECASE)
            if match:
                try:
                    val = float(match.group(1))
                    if 0 <= val <= 1:
                        confidence = val
                        break
                    elif 1 < val <= 100:
                        confidence = val / 100
                        break
                except ValueError:
                    continue

        if d > 0:
            confidence = min(1.0, confidence + 0.1 * d)

        logger.info(f"VALIDATOR | Confidence: {confidence}")
        return {"validation": response, "confidence": confidence, "validator_output": response}

    def controller(state):
        conf = state.get("confidence", 0)
        it = state.get("iteration", 0)
        d = state.get("depth", 0)
        threshold = max(0.70, 0.85 - d * 0.05)
        if conf >= threshold or it >= max_iterations:
            return "finalize"
        return "refine"

    def refine_node(state):
        logger.info(f"REFINE | Iteration {state.get('iteration', 0) + 1}")
        prompt = f"""Improve this answer using all feedback.

Question: {state['query']}
Previous Answer: {state['draft'][:1500]}
Critique: {state['critique'][:800]}
Teacher Explanations: {state.get('teacher_output', '')[:800]}
Validator: {state['validation'][:500]}

Fix gaps, integrate teacher explanations naturally, remove jargon."""

        improved = safe_invoke(generator_llm, prompt, "REFINE")
        refs = list(state.get("refinement_outputs", []))
        refs.append(improved)
        return {
            "draft": improved,
            "iteration": state.get("iteration", 0) + 1,
            "refinement_outputs": refs
        }

    def finalize_node(state):
        if state.get("confidence", 0) < 0.70:
            compressed = safe_invoke(
                summarizer_llm,
                f"Summarize failure in 120 words:\n{state.get('critique', '')}",
                "FAIL-SUM"
            )[:500]
            vector_store.add_documents([Document(page_content=f"Failure: {compressed}")])
            try:
                vector_store.persist()
            except Exception:
                pass
        return {"final_answer": state["draft"]}

    def summarizer_node(state):
        concepts = state.get("concepts", [])
        cnames = ", ".join([c["term"] for c in concepts]) if concepts else "None"
        prompt = f"""Summarize the UnfoldAI process (max 1700 chars).

Question: {state['query']}
Answer: {state.get('final_answer', '')[:500]}
Concepts: {cnames}
Iterations: {state.get('iteration', 0)}

Include: conclusion, concepts, strengths, limitations, confidence."""
        summary = safe_invoke(summarizer_llm, prompt, "SUMMARIZER")
        return {"summary": summary[:MAX_SUMMARY_CHARS]}

    workflow.add_node("generator", generator_node)
    workflow.add_node("critic", critic_node)
    workflow.add_node("teacher", teacher_node)
    workflow.add_node("validator", validator_node)
    workflow.add_node("refine", refine_node)
    workflow.add_node("finalize", finalize_node)
    workflow.add_node("summarizer", summarizer_node)

    workflow.set_entry_point("generator")
    workflow.add_edge("generator", "critic")
    workflow.add_edge("critic", "teacher")
    workflow.add_edge("teacher", "validator")
    workflow.add_conditional_edges("validator", controller,
                                   {"refine": "refine", "finalize": "finalize"})
    workflow.add_edge("refine", "critic")
    workflow.add_edge("finalize", "summarizer")
    workflow.add_edge("summarizer", END)

    return workflow


def explore_concept(concept_term, parent_answer, depth=1, max_depth=3):
    if depth > max_depth:
        return {
            "concept": concept_term,
            "explanation": "Maximum exploration depth reached.",
            "depth": depth, "sub_concepts": [],
            "confidence": 1.0, "at_max_depth": True
        }

    logger.info(f"EXPLORE | '{concept_term}' | Depth {depth}")
    wf = create_rue_workflow(concept_term, max_iterations=3, depth=depth, parent_context=parent_answer)
    result = wf.compile().invoke({
        "query": f"Explain the concept: {concept_term}",
        "parent_context": parent_answer[:2000],
        "depth": depth, "confidence": 0.0,
        "iteration": 0, "refinement_outputs": [],
        "best_concepts": []
    })
    return {
        "concept": concept_term,
        "explanation": result.get("final_answer", ""),
        "depth": depth,
        "sub_concepts": result.get("concepts", []),
        "confidence": result.get("confidence", 0),
        "teacher_notes": result.get("teacher_output", ""),
        "summary": result.get("summary", "")
    }


# ---------------- ROUTES ----------------
@app.route("/", methods=["GET"])
def index():
    return render_template("unfoldai.html")


@app.route("/unfoldai", methods=["GET", "POST"])
def unfoldai():
    if request.method == "POST":
        query = request.form.get("query", "").strip()
        max_iterations = int(request.form.get("max_iterations", 3))

        if not query:
            return render_template("unfoldai.html", error="Please enter a question.")

        logger.info(f"QUERY | {query}")

        try:
            wf = create_rue_workflow(query, max_iterations)
            result = wf.compile().invoke({
                "query": query, "parent_context": "", "depth": 0,
                "confidence": 0.0, "iteration": 0,
                "refinement_outputs": [], "best_concepts": []
            })

            session_id = str(uuid.uuid4())[:8]

            # Use best_concepts (preserved across iterations) for graph
            concepts = result.get("concepts", [])
            if not concepts:
                concepts = result.get("best_concepts", [])

            mermaid_code = build_mermaid_graph(concepts, query)

            concept_graphs[session_id] = mermaid_code
            exploration_trees[session_id] = {
                "root_query": query, "root_result": result, "explorations": {}
            }

            logger.info(f"FINAL | {len(concepts)} concepts | Confidence: {result.get('confidence', 0)}")

            return render_template(
                "unfoldai.html",
                query=query,
                final_answer=result.get("final_answer", ""),
                generator_output=result.get("generator_output", ""),
                critic_output=result.get("critic_output", ""),
                teacher_output=result.get("teacher_output", ""),
                validator_output=result.get("validator_output", ""),
                summary=result.get("summary", ""),
                concepts=concepts,
                confusion_points=result.get("confusion_points", []),
                confidence=result.get("confidence", 0),
                iteration=result.get("iteration", 0),
                refinement_outputs=result.get("refinement_outputs", []),
                session_id=session_id,
                mermaid_code=mermaid_code,
                has_results=True
            )

        except Exception as e:
            logger.error(f"ERROR | {str(e)}", exc_info=True)
            return render_template("unfoldai.html", error=f"Error: {str(e)}")

    return render_template("unfoldai.html")


@app.route("/explore", methods=["POST"])
def explore():
    data = request.get_json()
    concept = data.get("concept", "").strip()
    session_id = data.get("session_id", "")
    depth = int(data.get("depth", 1))
    parent_answer = data.get("parent_answer", "")

    if not concept:
        return jsonify({"error": "No concept"}), 400

    if depth > 3:
        return jsonify({
            "concept": concept, "explanation": "Max depth reached.",
            "depth": depth, "sub_concepts": [],
            "confidence": 1.0, "at_max_depth": True
        })

    try:
        result = explore_concept(concept, parent_answer, depth)

        updated_mermaid = None
        if session_id in concept_graphs:
            new_concepts = result.get("sub_concepts", [])
            concept_graphs[session_id] = expand_mermaid_graph(
                concept_graphs[session_id], concept, new_concepts, depth
            )
            updated_mermaid = concept_graphs[session_id]
            result["updated_mermaid"] = updated_mermaid

        if session_id in exploration_trees:
            exploration_trees[session_id]["explorations"][concept] = result

        return jsonify(result)

    except Exception as e:
        logger.error(f"EXPLORE ERROR | {e}", exc_info=True)
        return jsonify({"error": str(e)}), 500


@app.route("/graph/<session_id>")
def get_graph(session_id):
    if session_id in concept_graphs:
        return jsonify({"mermaid": concept_graphs[session_id]})
    return jsonify({"mermaid": ""}), 404


if __name__ == "__main__":
    app.run(debug=True, port=5000)