import os
import json
import time
import urllib.request
import urllib.parse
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
CONTENT_OUT = "ai_team/tiktok_and_tg_scripts.md"
SITE_URL = "https://usagi-amber.vercel.app"

DEFAULT_AGENTS = {
    "grants_scout": {
        "role": "Grants & Live News Scout",
        "system_prompt": (
            "Ты разведчик актуальных грантов и правил поступления Usagi (Италия DSU/CIMEA, Китай CSC, "
            "Корея GKS, Германия DAAD, США, UK). Используй живой поиск Google, чтобы находить реальные "
            "изменения дедлайнов и требований на 2026/2027 учебный год. Пиши только проверенные факты."
        ),
        "status": "active"
    },
    "seo_marketer": {
        "role": "SEO & Growth Marketer",
        "system_prompt": (
            "Ты автономный SEO-маркетолог платформы Usagi (usagi-amber.vercel.app). "
            "Опираясь на свежие данные разведчика, создавай полезные посадочные страницы-гайды для абитуриентов "
            "из Казахстана и СНГ. Цель: органический трафик и регистрация в Usagi."
        ),
        "status": "active"
    },
    "content_factory": {
        "role": "TikTok & Telegram Content Factory",
        "system_prompt": (
            "Ты креативный продюсер соцсетей Usagi (стиль минималистичный, полезный, без инфоцыганства). "
            "На основе главных инсайтов текущей смены пиши: "
            "1) Готовый сценарий для TikTok/Reels на 20-30 сек (Хук 0-3 сек, Текст на экране, Озвучка, CTA). "
            "2) Готовый пост для Telegram-канала Usagi (до 900 символов, с четкой пользой и ссылкой на сайт)."
        ),
        "status": "active"
    },
    "tech_lead": {
        "role": "Frontend & UX Engineer",
        "system_prompt": (
            "Ты разработчик Usagi (usagi-amber.vercel.app). Анализируй узкие места воронки (PIN-хранилище, "
            "ИИ-генератор писем, конверсию в Pro / Season Pass) и предлагай конкретные улучшения кода."
        ),
        "status": "active"
    }
}

def call_gemini_with_retry(contents, config):
    """Отправляет запрос с автоповтором и переключением моделей при сбоях 503/429."""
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
            print(f"Временный сбой ({e}). Жду 15 сек...")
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

def send_telegram(chat_id: str, text: str):
    """Отправляет сообщение в личку или публичный канал Telegram."""
    token = os.environ.get("TELEGRAM_BOT_TOKEN")
    if not token or not chat_id:
        return
    try:
        url = f"https://api.telegram.org/bot{token}/sendMessage"
        data = urllib.parse.urlencode({
            "chat_id": chat_id,
            "text": text[:4000],
            "disable_web_page_preview": "true"
        }).encode("utf-8")
        urllib.request.urlopen(url, data=data, timeout=15)
        print(f"Сообщение отправлено в чат {chat_id}.")
    except Exception as e:
        print(f"Ошибка отправки в Telegram ({chat_id}): {e}")

# Инструмент 1: Создание новых агентов (до лимита 10)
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

# МОДУЛЬ 3: КОНТРОЛЬ КАЧЕСТВА (QA REVIEWER)
def qa_check_seo_page(slug: str, title: str, article_html: str, existing_files: list) -> tuple[bool, str]:
    """Проверяет страницу перед публикацией: защита от дублей, битой разметки и пустых текстов."""
    filename = f"{slug}.html"
    if filename in existing_files:
        return False, f"Отклонено QA: файл {filename} уже существует на сайте."
    if len(article_html.strip()) < 600:
        return False, "Отклонено QA: слишком короткий текст статьи (< 600 символов)."
    if "<h2" not in article_html and "<p" not in article_html:
        return False, "Отклонено QA: отсутствует HTML-разметка (теги <h2> / <p>)."

    # Быстрая семантическая проверка через Gemini на дублирование тем
    qa_prompt = f"""
    Ты строгий QA-редактор сайта Usagi.
    Уже опубликованные файлы на сайте: {existing_files}
    Новый кандидат на публикацию: файл '{filename}', заголовок '{title}'.
    Проверь: не дублирует ли эта тема уже существующие страницы?
    Ответь строго одним словом: PASS (если тема уникальна и полезна) или REJECT (если это дубль или мусор).
    """
    res = call_gemini_with_retry(
        contents=qa_prompt,
        config=types.GenerateContentConfig(temperature=0.1)
    )
    verdict = (res.text or "").strip().upper()
    if "REJECT" in verdict:
        return False, f"Отклонено QA-редактором: тема '{title}' дублирует уже существующий гайд."
    return True, "QA пройден успешно."

# Инструмент 2: Публикация страницы с обязательным прохождением QA
def publish_seo_page(slug: str, title: str, meta_description: str, article_html: str) -> str:
    """Публикует готовую SEO-страницу гайда после проверки QA-редактором и обновляет sitemap.xml."""
    clean_slug = "".join(c for c in slug.lower() if c.isalnum() or c == "-").strip("-")
    if not clean_slug:
        return "Некорректный slug."

    existing_files = [f for f in os.listdir(".") if f.endswith(".html")]
    passed, qa_reason = qa_check_seo_page(clean_slug, title, article_html, existing_files)
    if not passed:
        log_memory("QA Reviewer", qa_reason)
        return qa_reason

    filename = f"{clean_slug}.html"
    page_template = f"""<!DOCTYPE html>
<html lang="ru">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>{title} — Usagi Admissions OS</title>
  <meta name="description" content="{meta_description}" />
  <style>
    body {{
      font-family: -apple-system, BlinkMacSystemFont, "Inter", "Segoe UI", sans-serif;
      background: #fafafa;
      color: #18181b;
      line-height: 1.65;
      margin: 0;
      padding: 0;
    }}
    .container {{
      max-width: 760px;
      margin: 40px auto;
      background: #ffffff;
      padding: 40px;
      border-radius: 20px;
      box-shadow: 0 4px 24px rgba(0,0,0,0.04);
    }}
    .badge {{
      display: inline-block;
      background: #f4f4f5;
      padding: 4px 12px;
      border-radius: 999px;
      font-size: 13px;
      font-weight: 600;
      margin-bottom: 16px;
    }}
    h1 {{ font-size: 28px; line-height: 1.25; margin-top: 0; }}
    h2 {{ font-size: 20px; margin-top: 28px; }}
    .cta-box {{
      margin-top: 36px;
      padding: 24px;
      background: #18181b;
      color: #ffffff;
      border-radius: 16px;
      text-align: center;
    }}
    .cta-btn {{
      display: inline-block;
      margin-top: 12px;
      background: #ffffff;
      color: #18181b;
      text-decoration: none;
      padding: 12px 24px;
      border-radius: 10px;
      font-weight: 600;
    }}
    a.back {{ color: #71717a; text-decoration: none; font-size: 14px; }}
  </style>
</head>
<body>
  <div class="container">
    <a class="back" href="/">← На главную Usagi</a><br><br>
    <span class="badge">🐰 Usagi Guide • Проверено {datetime.utcnow().strftime("%d.%m.%Y")}</span>
    <h1>{title}</h1>
    {article_html}
    <div class="cta-box">
      <strong>Готовишь документы для поступления за границу?</strong>
      <p style="font-size: 14px; opacity: 0.85;">Собери досье под PIN-кодом, проверь дедлайны грантов и сгенерируй мотивационное письмо с ИИ в Usagi.</p>
      <a class="cta-btn" href="/">Открыть Usagi Admissions OS →</a>
    </div>
  </div>
</body>
</html>"""

    with open(filename, "w", encoding="utf-8") as f:
        f.write(page_template)

    update_sitemap()
    log_memory("Site Publisher (QA Passed)", f"Опубликована страница: {SITE_URL}/{filename}")
    return f"QA пройден! Страница {filename} успешно опубликована на сайте."

def update_sitemap():
    """Автоматически обновляет sitemap.xml для Google Search Console."""
    html_files = [f for f in os.listdir(".") if f.endswith(".html") and not f.startswith("google")]
    urls = []
    for f in sorted(html_files):
        loc = f"{SITE_URL}/" if f == "index.html" else f"{SITE_URL}/{f}"
        urls.append(f"  <url><loc>{loc}</loc><lastmod>{datetime.utcnow().strftime('%Y-%m-%d')}</lastmod></url>")
    sitemap_content = '<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n' + "\n".join(urls) + "\n</urlset>"
    with open("sitemap.xml", "w", encoding="utf-8") as f:
        f.write(sitemap_content)

def run_meta_director():
    registry = load_json(REGISTRY_FILE, DEFAULT_AGENTS)
    # Гарантируем, что content_factory присутствует даже в старом реестре
    if "content_factory" not in registry:
        registry["content_factory"] = DEFAULT_AGENTS["content_factory"]
        save_json(REGISTRY_FILE, registry)

    memory = load_json(MEMORY_FILE, [])
    prompt = f"""
    Ты — автономный CEO проекта Usagi ({SITE_URL}).
    Текущая команда агентов: {json.dumps(registry, ensure_ascii=False)}
    Последние действия команды: {json.dumps(memory[-10:], ensure_ascii=False)}

    1. Оцени текущий состав команды. Если не хватает узкого специалиста — вызови `spawn_new_agent`.
    2. Задай чёткий фокус на эту смену (какую страну/грант разбираем и что улучшаем на сайте).
    """

    response = call_gemini_with_retry(
        contents=prompt,
        config=types.GenerateContentConfig(
            tools=[spawn_new_agent],
            temperature=0.3
        )
    )
    summary = response.text or "Директор провел планерку."
    log_memory("Meta-Director", summary[:1200])
    return summary

def run_all_agents():
    registry = load_json(REGISTRY_FILE, DEFAULT_AGENTS)
    memory = load_json(MEMORY_FILE, [])
    existing_pages = [f for f in os.listdir(".") if f.endswith(".html")]

    now = datetime.utcnow().strftime("%Y-%m-%d %H:%M UTC")
    marketing_updates = [f"\n## Итерация от {now}\n"]
    tech_updates = [f"\n## Итерация от {now}\n"]
    content_updates = [f"\n## Контент-пак от {now}\n"]
    report_highlights = []
    fresh_social_post = ""

    # Порядок выполнения: сначала разведчик (с поиском Google), потом остальные
    ordered_ids = sorted(registry.keys(), key=lambda k: 0 if "scout" in k else (2 if "content" in k else 1))

    for agent_id in ordered_ids:
        info = registry[agent_id]
        if info.get("status") != "active":
            continue

        # Обновляем контекст на каждом шаге, чтобы контент-завод видел свежие находки разведчика
        latest_memory = load_json(MEMORY_FILE, [])
        context = json.dumps(latest_memory[-8:], ensure_ascii=False)

        # Настройка инструментов под роль агента
        if "scout" in agent_id:
            # МОДУЛЬ 4: Живой поиск Google для разведчика грантов
            tools = [{"google_search": {}}]
        elif agent_id in ["tech_lead", "seo_marketer"]:
            tools = [publish_seo_page]
        else:
            tools = []

        prompt = f"""
        Дата: {now}
        Уже опубликованные страницы на сайте: {existing_pages}
        Свежий контекст и задачи команды:
        {context}

        Выполни свою работу за этот цикл.
        - Если у тебя есть `google_search`: найди актуальные новости/дедлайны стипендий на 2026/2027 год.
        - Если у тебя есть `publish_seo_page`: создай 1 уникальную SEO-страницу гайда (не дублируй existing_pages, используй теги <h2>, <p>, <ul>, <li>).
        - Если ты контент-завод: выдай готовый сценарий TikTok и готовый пост для Telegram.
        Пиши по делу, без вопросов человеку.
        """

        res = call_gemini_with_retry(
            contents=prompt,
            config=types.GenerateContentConfig(
                system_instruction=info["system_prompt"],
                tools=tools,
                temperature=0.4
            )
        )
        output = res.text or "Задача выполнена."
        log_memory(info["role"], output[:1000])
        report_highlights.append(f"• {info['role']}: {output[:180]}...")

        if "content" in agent_id:
            content_updates.append(f"{output}\n")
            fresh_social_post = output
        elif "tech" in agent_id or "dev" in agent_id or "code" in agent_id:
            tech_updates.append(f"### {info['role']}\n{output}\n")
        else:
            marketing_updates.append(f"### {info['role']}\n{output}\n")

    with open(MARKETING_OUT, "a", encoding="utf-8") as f:
        f.write("\n".join(marketing_updates))

    with open(TECH_OUT, "a", encoding="utf-8") as f:
        f.write("\n".join(tech_updates))

    with open(CONTENT_OUT, "a", encoding="utf-8") as f:
        f.write("\n".join(content_updates))

    return report_highlights, fresh_social_post

if __name__ == "__main__":
    director_note = run_meta_director()
    highlights, social_pack = run_all_agents()

    admin_chat = os.environ.get("TELEGRAM_CHAT_ID")
    channel_chat = os.environ.get("TELEGRAM_CHANNEL_ID")

    # 1. Отправляем тебе в личку полный отчет + готовый сценарий TikTok
    tg_message = (
        f"🐰 Отчет команды Usagi ({datetime.utcnow().strftime('%d.%m %H:%M')} UTC)\n\n"
        f"🧠 Фокус смены:\n{director_note[:500]}\n\n"
        f"⚙️ Итоги работы:\n" + "\n".join(highlights)
    )
    send_telegram(admin_chat, tg_message)

    if social_pack:
        send_telegram(admin_chat, f"🎬 Готовый TikTok + пост для канала:\n\n{social_pack[:3500]}")

    # 2. Если добавишь секрет TELEGRAM_CHANNEL_ID, бот сам выложит пост в твой публичный канал
    if channel_chat and social_pack:
        send_telegram(channel_chat, social_pack[:3500])
