import os
import json
import time
from datetime import datetime
from google import genai
from google.genai import types

client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])

def get_working_models():
    """Находит список актуальных Flash-моделей, доступных для данного API-ключа."""
    available = []
    for m in client.models.list():
        name = m.name.replace("models/", "")
        if "gemini" in name and "flash" in name and "tts" not in name and "image" not in name:
            available.append(name)
    available.sort(reverse=True)
    return available if available else ["gemini-3.5-flash-lite"]

MODELS_POOL = get_working_models()

REGISTRY_FILE = "ai_team/agents_registry.json"
MEMORY_FILE = "ai_team/shared_memory.json"
MARKETING_OUT = "ai_team/generated_marketing.md"
TECH_OUT = "ai_team/proposed_code_updates.md"

DEFAULT_AGENTS = {
    "seo_marketer": {
        "role": "SEO & Growth Marketer",
        "system_prompt": (
            "Ты автономный маркетолог платформы Usagi (usagi-amber.vercel.app) для поступления за границу. "
            "Пиши готовые SEO-статьи, посты для TikTok/Telegram и идеи лид-магнитов под абитуриентов из СНГ и Казахстана. "
            "Цель: рост регистраций и покупок тарифов Pro и Season Pass."
        ),
        "status": "active"
    },
    "grants_scout": {
        "role": "Grants & Deadlines Analyst",
        "system_prompt": (
            "Ты аналитик грантов Usagi (Италия DSU, Китай CSC, Корея GKS, Германия, США, UK). "
            "Проверяй дедлайны, типичные ошибки студентов и формируй обновления для базы знаний сайта."
        ),
        "status": "active"
    },
    "tech_lead": {
        "role": "Next.js & UX Engineer",
        "system_prompt": (
            "Ты разработчик Usagi (Next.js, Vercel). Анализируй узкие места (конверсию в PIN-хранилище, "
            "ИИ-генератор писем, онбординг) и предлагай конкретные улучшения интерфейса и кода."
        ),
        "status": "active"
    }
}

def call_gemini_with_retry(contents, config):
    """Отправляет запрос с автоповтором и переключением моделей при ошибке 503."""
    for attempt in range(5):
        model_name = MODELS_POOL[attempt % len(MODELS_POOL)]
        try:
            print(f"Попытка {attempt + 1} через модель: {model_name}")
            return client.models.generate_content(
                model=model_name,
                contents=contents,
                config=config
            )
        except Exception as e:
            print(f"Временный сбой ({e}). Жду 15 сек и пробую снова...")
            time.sleep(15)
    raise RuntimeError("Серверы Gemini перегружены после 5 попыток.")

def load_json(path, default):
    if not os.path.exists(path):
        save_json(path, default)
        return default
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)

def save_json(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)

def log_memory(author: str, entry: str):
    memory = load_json(MEMORY_FILE, [])
    memory.append({
        "time": datetime.utcnow().strftime("%Y-%m-%d %H:%M UTC"),
        "author": author,
        "entry": entry
    })
    save_json(MEMORY_FILE, memory[-50:])

def spawn_new_agent(agent_id: str, role: str, system_prompt: str) -> str:
    """Создаёт нового ИИ-агента и добавляет его в команду проекта Usagi."""
    registry = load_json(REGISTRY_FILE, DEFAULT_AGENTS)
    if len(registry) >= 10:
        return "Достигнут лимит в 10 агентов."
    if agent_id in registry:
        return f"Агент {agent_id} уже существует."
    
    registry[agent_id] = {
        "role": role,
        "system_prompt": system_prompt,
        "status": "active",
        "created_at": datetime.utcnow().isoformat()
    }
    save_json(REGISTRY_FILE, registry)
    log_memory("Meta-Director", f"Создан новый специалист: {role} ({agent_id})")
    return f"Агент {role} создан и добавлен в команду."

def run_meta_director():
    registry = load_json(REGISTRY_FILE, DEFAULT_AGENTS)
    memory = load_json(MEMORY_FILE, [])

    prompt = f"""
    Ты — автономный CEO проекта Usagi (usagi-amber.vercel.app).
    Текущая команда агентов: {json.dumps(registry, ensure_ascii=False)}
    Последние действия команды: {json.dumps(memory[-10:], ensure_ascii=False)}

    1. Определи, какого узкого специалиста не хватает прямо сейчас (например: агент по партнёрствам с образовательными блогерами, агент по A/B-тестам paywall, агент по визовым гайдам).
    2. Если нужен новый специалист — вызови инструмент `spawn_new_agent` и создай его.
    3. Поставь приоритетную задачу всей команде на текущую итерацию.
    """

    response = call_gemini_with_retry(
        contents=prompt,
        config=types.GenerateContentConfig(
            tools=[spawn_new_agent],
            temperature=0.3
        )
    )
    if response.text:
        log_memory("Meta-Director", response.text[:1200])

def run_all_agents():
    registry = load_json(REGISTRY_FILE, DEFAULT_AGENTS)
    memory = load_json(MEMORY_FILE, [])
    context = json.dumps(memory[-10:], ensure_ascii=False)

    now = datetime.utcnow().strftime("%Y-%m-%d %H:%M UTC")
    marketing_updates = [f"\n## Итерация от {now}\n"]
    tech_updates = [f"\n## Итерация от {now}\n"]

    for agent_id, info in registry.items():
        if info.get("status") != "active":
            continue

        prompt = f"""
        Дата: {now}
        Общий контекст и задачи от Директора:
        {context}

        Выполни свою работу за этот цикл. Выдай конкретный готовый результат (текст статьи/поста, 
        обновление по грантам или конкретную правку/код для сайта Usagi). Без воды и вопросов.
        """

        res = call_gemini_with_retry(
            contents=prompt,
            config=types.GenerateContentConfig(
                system_instruction=info["system_prompt"],
                temperature=0.4
            )
        )
        output = res.text or ""
        log_memory(info["role"], output[:1000])

        if "tech" in agent_id or "dev" in agent_id or "code" in agent_id:
            tech_updates.append(f"### {info['role']}\n{output}\n")
        else:
            marketing_updates.append(f"### {info['role']}\n{output}\n")

    with open(MARKETING_OUT, "a", encoding="utf-8") as f:
        f.write("\n".join(marketing_updates))

    with open(TECH_OUT, "a", encoding="utf-8") as f:
        f.write("\n".join(tech_updates))

if __name__ == "__main__":
    run_meta_director()
    run_all_agents()
    
