import os
import re
import json
import zipfile
import tarfile
import streamlit as st
from dotenv import load_dotenv
from gigachat import GigaChat
from gigachat.models import ChatCompletionRequest, ChatMessage

DOCS_DIR = "my_documents"


# ============================================================
# КЛЮЧИ И КРЕДЕНЦИАЛЫ
# ============================================================
def get_credentials():
    try:
        client_id = st.secrets["GIGACHAT_CLIENT_ID"]
        client_secret = st.secrets["GIGACHAT_CLIENT_SECRET"]
        admin_password_1 = st.secrets.get("ADMIN_PASSWORD_1", "")
        admin_password_2 = st.secrets.get("ADMIN_PASSWORD_2", "")
        return client_id, client_secret, admin_password_1, admin_password_2
    except (KeyError, FileNotFoundError):
        pass

    load_dotenv(dotenv_path="config.env")
    raw_id = os.getenv("GIGACHAT_CLIENT_ID")
    raw_secret = os.getenv("GIGACHAT_CLIENT_SECRET")

    if not raw_id or not raw_secret:
        return None, None, None, None

    client_id = raw_id.strip().strip("'\"")
    client_secret = raw_secret.strip().strip("'\"")
    admin_password_1 = os.getenv("ADMIN_PASSWORD_1", "")
    admin_password_2 = os.getenv("ADMIN_PASSWORD_2", "")

    return client_id, client_secret, admin_password_1, admin_password_2


# ============================================================
# КЛИЕНТ GIGACHAT (КЭШИРОВАННЫЙ)
# ============================================================
# Клиент создаётся при первом вызове, а не при импорте модуля.
# Благодаря этому "import main" ничего не делает: не читает ключи,
# не ходит в сеть и не останавливает приложение. Это важно для тестов
# и для будущего бота в мессенджере, который будет импортировать поиск отсюда.
@st.cache_resource
def get_client():
    _, client_secret, _, _ = get_credentials()
    return GigaChat(credentials=client_secret, verify_ssl_certs=False)


def extract_text(response):
    if hasattr(response, 'messages') and response.messages:
        c = response.messages[0].content
        if c and hasattr(c[0], 'text'):
            return c[0].text
    if hasattr(response, 'choices') and response.choices:
        return response.choices[0].message.content
    return str(response)


def call_gigachat(system_prompt, user_prompt, temperature=0.3):
    msgs = [
        ChatMessage(role="system", content=system_prompt),
        ChatMessage(role="user", content=user_prompt)
    ]
    payload = ChatCompletionRequest(
        model="GigaChat-3-Ultra",
        messages=msgs,
        temperature=temperature
    )
    response = get_client().chat.create(payload)
    return extract_text(response)


# ============================================================
# ВНЕДРЕНИЕ ЗАВИСИМОСТЕЙ
# ============================================================
# Функции ниже получают папку с файлами (docs_dir) и функцию вызова модели (llm)
# через параметры. Значения по умолчанию — «боевые», поэтому приложение
# вызывает функции как раньше: smart_search(q).
#
# Тест же передаёт свои значения явно:
#     smart_search("найди отчет", docs_dir=tmp_folder, llm=fake_llm)
# и сразу видно, с какими данными и с какой «моделью» работает функция.
#
# llm — любая функция с сигнатурой llm(system_prompt, user_prompt, temperature) -> str.


# ============================================================
# НОРМАЛИЗАЦИЯ И ВАРИАНТЫ СЛОВ
# ============================================================
def normalize_text(text):
    return text.lower().strip().replace('ё', 'е')


def get_word_variants(word):
    """
    Умная нормализация: regex русских окончаний + отрезание символов.
    """
    word = normalize_text(word)
    if len(word) < 2:
        return [word] if word else []
    
    variants = {word}
    
    # 1. Отсекаем русские окончания через regex (из твоего кода)
    stem = re.sub(
        r'(ами|ями|ого|его|ому|ему|ыми|ими|ах|ях|ом|ем|ой|ей|ий|ый|ое|ее|ая|яя|ые|ие|ов|ев|ей|ам|ям|у|ю|а|я|ы|и|е|о|ь)$',
        '', word
    )
    if len(stem) >= 3:
        variants.add(stem)
    
    # 2. Дополнительно отрезаем 1-3 символа (страховка)
    for i in range(1, 4):
        if len(word) - i >= 3:
            variants.add(word[:-i])
    
    return list(variants)


# ============================================================
# ПОИСК ПО КЛЮЧЕВОМУ СЛОВУ (с разделением имени и расширения)
# ============================================================
def search_by_keyword(keyword, docs_dir=DOCS_DIR):
    if not os.path.exists(docs_dir):
        return []
    
    keyword = normalize_text(keyword)
    if len(keyword) < 2:
        return []
    
    variants = get_word_variants(keyword)
    matched = []
    
    for root, dirs, files in os.walk(docs_dir):
        for f in files:
            name_no_ext, ext = os.path.splitext(normalize_text(f))
            ext_clean = ext.lstrip('.')
            
            for variant in variants:
                # Ищем либо в имени, либо в расширении
                if variant == ext_clean or variant in name_no_ext:
                    rel_path = os.path.relpath(os.path.join(root, f), docs_dir)
                    if rel_path not in matched:
                        matched.append(rel_path)
                    break
    return matched


def get_all_files_recursive(docs_dir=DOCS_DIR):
    if not os.path.exists(docs_dir):
        return []
    result = []
    for root, dirs, files in os.walk(docs_dir):
        for f in files:
            rel_path = os.path.relpath(os.path.join(root, f), docs_dir)
            result.append(rel_path)
    return result


# ============================================================
# АНАЛИЗ ЗАПРОСА ИИ (парсер ключевых слов)
# ============================================================
def analyze_query_with_ai(query, files_list, llm=call_gigachat):
    files_str = "\n".join(["- " + f for f in files_list]) if files_list else "(архив пуст)"
    
    system_prompt = """Ты — парсер поисковых запросов. Верни СТРОГО JSON-массив из 1-3 ключевых слов для поиска.

ПРАВИЛА:
1. Отбрось служебные слова (привет, найди, покажи, мне, я, хочу, есть, какие, все, и, а, но, в, на, по).
2. Оставь только слова из запроса пользователя в единственном числе.
3. ЕСЛИ ЗАПРОС НА АНГЛИЙСКОМ — ПЕРЕВЕДИ КЛЮЧЕВЫЕ СЛОВА НА РУССКИЙ.
4. ЕСЛИ ПОЛЬЗОВАТЕЛЬ ПРОСИТ ПОКАЗАТЬ ВСЁ ("какие файлы есть", "покажи все"), верни ["все"].
5. МАКСИМУМ 3 фразы. НЕ выдумывай синонимы.
6. Только JSON, без лишнего текста.

ПРИМЕРЫ:
"найди презентации" → ["презентация", "pptx"]
"отчет по продажам" → ["отчет", "продажа"]
"какие файлы есть на сервере?" → ["все"]
"find reports" → ["отчет"]"""

    user_prompt = "Запрос: '" + query + "'\n\nФайлы в архиве:\n" + files_str + "\n\nВерни JSON (1-3 фразы):"
    
    try:
        response_text = llm(system_prompt, user_prompt, temperature=0.2)
        
        json_match = re.search(r'\[.*?\]', response_text, re.DOTALL)
        if json_match:
            keywords = json.loads(json_match.group(0))
            if isinstance(keywords, list) and len(keywords) > 0:
                return [str(k).strip().lower() for k in keywords if isinstance(k, str) and len(str(k).strip()) >= 2][:3]
    except Exception as e:
        print("⚠️ Ошибка парсинга JSON: " + str(e))
    
    # Fallback
    stop_words = {"привет", "помоги", "найди", "найти", "покажи", "мне", "я", "хочу", "чтобы", "ты", "есть", "какие", "все", "и", "а", "но", "в", "на", "по"}
    query_clean = re.sub(r'[^\w\s\-_а-яё]', ' ', normalize_text(query))
    words = [w for w in query_clean.split() if len(w) >= 2 and w not in stop_words]
    return words[:3] if words else [normalize_text(query)]


# ============================================================
# ДЕТЕРМИНИРОВАННЫЙ ФИЛЬТР (regex, без ИИ) — ИЗ ТВОЕГО КОДА + УЛУЧШЕНИЯ
# ============================================================
def filter_files_deterministic(query, files_list):
    """
    Точный фильтр через регулярные выражения. Возвращает список файлов или None,
    если не понял запрос (тогда используем ИИ-фильтр).
    """
    q = normalize_text(query)
    matched = []
    
    ordinals = {
        "первая": 0, "1": 0, "вторая": 1, "2": 1,
        "третья": 2, "3": 2, "четвертая": 3, "4": 3, "пятая": 4, "5": 4,
        "шестая": 5, "6": 5, "седьмая": 6, "7": 6, "восьмая": 7, "8": 7
    }
    
    # Паттерны
    pos_match = re.search(r'(первая|вторая|третья|четвертая|пятая|шестая|седьмая|восьмая|\d+)\s+букв[аы]\s+([a-zа-яё0-9])', q)
    start_match = re.search(r'начинает(ся|ся)\s+на\s+([a-zа-яё0-9]+)', q)
    end_match = re.search(r'заканчивает(ся|ся)\s+на\s+([a-zа-яё0-9]+)', q)
    last_match = re.search(r'последняя\s+букв[аы]\s+([a-zа-яё0-9])', q)
    longer_match = re.search(r'(длиннее|больше)\s+(\d+)\s*(символ|знак|букв)', q)
    shorter_match = re.search(r'(короче|меньше)\s+(\d+)\s*(символ|знак|букв)', q)
    contains_letter_match = re.search(r'содержит\s+букву?\s+([a-zа-яё])', q)
    not_contains_letter_match = re.search(r'не\s+содержит\s+букву?\s+([a-zа-яё])', q)
    
    # Если ни один паттерн не сработал — возвращаем None (используем ИИ)
    if not any([pos_match, start_match, end_match, last_match, longer_match, 
                shorter_match, contains_letter_match, not_contains_letter_match,
                "с цифр" in q, "без цифр" in q]):
        return None
    
    for f in files_list:
        name_no_ext = normalize_text(os.path.splitext(os.path.basename(f))[0])
        if not name_no_ext:
            continue
        
        if pos_match:
            idx = ordinals.get(pos_match.group(1))
            char = normalize_text(pos_match.group(2))
            if idx is not None and len(name_no_ext) > idx and name_no_ext[idx] == char:
                matched.append(f)
        elif start_match:
            if name_no_ext.startswith(normalize_text(start_match.group(2))):
                matched.append(f)
        elif end_match:
            if name_no_ext.endswith(normalize_text(end_match.group(2))):
                matched.append(f)
        elif last_match:
            if name_no_ext and name_no_ext[-1] == normalize_text(last_match.group(1)):
                matched.append(f)
        elif longer_match:
            min_len = int(longer_match.group(2))
            if len(name_no_ext) > min_len:
                matched.append(f)
        elif shorter_match:
            max_len = int(shorter_match.group(2))
            if len(name_no_ext) < max_len:
                matched.append(f)
        elif contains_letter_match:
            char = normalize_text(contains_letter_match.group(1))
            if char in name_no_ext:
                matched.append(f)
        elif not_contains_letter_match:
            char = normalize_text(not_contains_letter_match.group(1))
            if char not in name_no_ext:
                matched.append(f)
        elif "с цифр" in q or "содержит цифр" in q:
            if any(c.isdigit() for c in name_no_ext):
                matched.append(f)
        elif "без цифр" in q:
            if not any(c.isdigit() for c in name_no_ext):
                matched.append(f)
    
    return matched


# ============================================================
# ИИ-ФИЛЬТР (FALLBACK для сложных критериев)
# ============================================================
def filter_files_with_ai(query, files_list, llm=call_gigachat):
    """
    ИИ-фильтр как fallback. Используется только если детерминированный не понял запрос.
    """
    if not files_list:
        return []
    
    files_with_info = []
    for f in files_list:
        filename_only = os.path.basename(f)
        name_without_ext = os.path.splitext(filename_only)[0]
        files_with_info.append({
            "path": f,
            "name_no_ext": name_without_ext,
            "length": len(name_without_ext),
            "letters": list(name_without_ext.lower().replace('ё', 'е'))
        })
    
    files_description = ""
    for item in files_with_info:
        letters_str = ", ".join([f"{i+1}='{l}'" for i, l in enumerate(item["letters"])])
        files_description += f"- Путь: {item['path']} | Имя: '{item['name_no_ext']}' | Буквы: [{letters_str}] | Длина: {item['length']}\n"
    
    system_prompt = """Ты — ТОЧНЫЙ фильтр файлов. Тебе дан список файлов с РАЗЛОЖЕННЫМИ ПО ПОЗИЦИЯМ буквами.
Верни СТРОГО JSON-массив с ПОЛНЫМИ ПУТЯМИ файлов, которые СООТВЕТСТВУЮТ критерию.

КРИТИЧЕСКИ ВАЖНЫЕ ПРАВИЛА:
1. Проверяй критерий СТРОГО для каждого файла.
2. Верни ТОЛЬКО файлы из предоставленного списка. НЕ выдумывай новые.
3. ЕСЛИ НИ ОДИН ФАЙЛ НЕ СООТВЕТСТВУЕТ — ВЕРНИ ПУСТОЙ МАССИВ [].
4. ЕСЛИ ТЫ НЕ УВЕРЕН — ВЕРНИ []. ЛУЧШЕ НИЧЕГО, ЧЕМ НЕПРАВИЛЬНО.
5. Только JSON, без лишнего текста.

ПРИМЕР:
Критерий: "третья буква е"
Файл: "test.txt" → буквы: [1='t', 2='e', 3='s', 4='t'] → третья 's' → НЕ ПОДХОДИТ
Файл: "абед.txt" → буквы: [1='а', 2='б', 3='е', 4='д'] → третья 'е' → ПОДХОДИТ"""

    user_prompt = "Критерий: '" + query + "'\n\nФайлы:\n" + files_description + "\nВерни JSON-массив путей:"
    
    try:
        response_text = llm(system_prompt, user_prompt, temperature=0.2)
        
        json_match = re.search(r'\[.*?\]', response_text, re.DOTALL)
        if json_match:
            filtered_files = json.loads(json_match.group(0))
            if isinstance(filtered_files, list):
                result = [f for f in filtered_files if f in files_list]
                
                # Защита от галлюцинаций: если >50% файлов — ошибка
                if len(result) > len(files_list) * 0.5:
                    print("⚠️ ИИ вернул " + str(len(result)) + "/" + str(len(files_list)) + " — вероятно ошибка")
                    return []
                
                return result
    except Exception as e:
        print("⚠️ Ошибка ИИ-фильтра: " + str(e))
    
    return []


def is_complex_query(query):
    query_lower = normalize_text(query)
    complex_patterns = [
        "вторая буква", "третья буква", "первая буква", "последняя буква",
        "четвертая буква", "пятая буква",
        "начинается на", "заканчивается на",
        "длиннее", "короче", "больше символов", "меньше символов",
        "без цифры", "с цифрой", "только буквы", "только цифры",
        "содержит букву", "не содержит"
    ]
    return any(pattern in query_lower for pattern in complex_patterns)


# ============================================================
# ПРОВЕРКА ОБЩЕГО ЗАПРОСА (ТОЧНАЯ, БЕЗ ЛОЖНЫХ СРАБАТЫВАНИЙ)
# ============================================================
def check_is_general_request(query):
    """
    Проверяет, является ли запрос общим ("покажи все файлы").
    Важно: "все файлы про отчет" НЕ должен считаться общим.
    """
    q = normalize_text(query)
    
    # Точные фразы
    exact_general = [
        "покажи все", "показать все", "выведи все", "список файлов",
        "какие файлы есть", "что есть в архиве", "все файлы",
        "полный список", "перечень", "что у тебя есть",
        "какие файлы", "файлы есть", "на сервере", "список файлов"
    ]
    
    # Если запрос короткий и содержит только общие слова
    if q in ["все", "список", "файлы", "покажи все файлы", "выведи все файлы"]:
        return True
    
    # Проверяем точные фразы
    if any(phrase in q for phrase in exact_general):
        # Но исключаем случаи типа "все файлы про отчет"
        # Если после "все файлы" идёт ещё что-то содержательное — не общий
        stop_after_general = {"файл", "файлы", "документ", "документы", "архив"}
        words_after = q.split()
        found_general = False
        for i, word in enumerate(words_after):
            if word in stop_after_general:
                found_general = True
                # Проверяем, есть ли после этого ещё содержательные слова
                remaining = words_after[i+1:]
                meaningful = [w for w in remaining if w not in {"есть", "на", "в", "архиве", "сервере", "папке"}]
                if not meaningful:
                    return True
                break
        if found_general:
            return False
    
    return False


# ============================================================
# УМНЫЙ ПОИСК (ГИБРИД: детерминированный + ИИ-fallback)
# ============================================================
def smart_search(query, docs_dir=DOCS_DIR, llm=call_gigachat):
    files_list = get_all_files_recursive(docs_dir)
    
    if not files_list:
        return [], [], "Архив пуст"
    
    debug_info = ["📁 Всего файлов в архиве: " + str(len(files_list))]
    
    # 1. Проверка на общий запрос
    if check_is_general_request(query):
        debug_info.append("🌐 Общий запрос — возвращаем ВСЕ файлы")
        return ["все"], files_list, "\n".join(debug_info)
    
    # 2. Проверка на сложный критерий
    if is_complex_query(query):
        debug_info.append("🧠 Сложный критерий — пробуем точный фильтр")
        
        # Сначала детерминированный (быстро и точно)
        filtered = filter_files_deterministic(query, files_list)
        
        if filtered is not None:
            # Детерминированный понял запрос
            debug_info.append("✅ Детерминированный фильтр: " + str(len(filtered)) + " файлов")
            if filtered:
                debug_info.append("   → " + ", ".join(filtered[:5]) + ("..." if len(filtered) > 5 else ""))
            return ["фильтр"], filtered, "\n".join(debug_info)
        else:
            # Детерминированный не понял — используем ИИ
            debug_info.append("⚠️ Детерминированный не понял — используем ИИ-фильтр")
            filtered = filter_files_with_ai(query, files_list, llm=llm)
            debug_info.append("🤖 ИИ-фильтр вернул: " + str(len(filtered)) + " файлов")
            if filtered:
                debug_info.append("   → " + ", ".join(filtered[:5]) + ("..." if len(filtered) > 5 else ""))
            return ["фильтр"], filtered, "\n".join(debug_info)
    
    # 3. Обычный поиск через ИИ-парсер
    search_phrases = analyze_query_with_ai(query, files_list, llm=llm)
    debug_info.append("🤖 ИИ предложил фразы: " + ", ".join(search_phrases))
    
    all_found = []
    for phrase in search_phrases:
        variants = get_word_variants(phrase)
        debug_info.append("🔍 '" + phrase + "' → варианты: " + ", ".join(variants))
        
        found = search_by_keyword(phrase, docs_dir)
        if found:
            debug_info.append("   ✅ Найдено: " + ", ".join(found))
        else:
            debug_info.append("   ❌ Не найдено")
        
        for f in found:
            if f not in all_found:
                all_found.append(f)
    
    # 4. Fallback-поиск
    if not all_found:
        debug_info.append("⚠️ Ничего не нашли, делаем fallback-поиск...")
        stop_words = {"привет", "помоги", "найди", "найти", "покажи", "мне", "я", "хочу", "чтобы", "ты", "есть", "какие", "все", "и", "а", "но", "в", "на", "по", "с", "из", "от", "до", "за", "к", "у"}
        query_clean = re.sub(r'[^\w\s\-_а-яё]', ' ', normalize_text(query))
        fallback_words = [w for w in query_clean.split() if len(w) >= 2 and w not in stop_words]
        
        for word in fallback_words:
            variants = get_word_variants(word)
            debug_info.append("  Fallback: '" + word + "' → варианты: " + ", ".join(variants))
            
            found = search_by_keyword(word, docs_dir)
            if found:
                debug_info.append("   ✅ Найдено: " + ", ".join(found))
            
            for f in found:
                if f not in all_found:
                    all_found.append(f)
    
    debug_text = "\n".join(debug_info)
    return search_phrases, all_found, debug_text


# ============================================================
# ГЕНЕРАЦИЯ ОТВЕТА
# ============================================================
def generate_final_answer(query, search_phrases, found_files, llm=call_gigachat):
    is_general = (search_phrases == ["все"])
    is_filtered = (search_phrases == ["фильтр"])
    
    if is_general:
        files_str = "\n".join(["- " + f for f in found_files])
        system_prompt = """Ты — дружелюбный ассистент файлового архива.
Отвечай живо, по-человечески, можешь использовать эмодзи.
Пользователь попросил показать ВСЕ файлы. Перечисли их и скажи общее количество."""
        user_prompt = "В архиве " + str(len(found_files)) + " файл(ов):\n" + files_str + "\n\nКратко и дружелюбно перечисли все файлы."
    elif is_filtered:
        files_str = "\n".join(["- " + f for f in found_files])
        system_prompt = """Ты — дружелюбный ассистент файлового архива.
Отвечай живо, по-человечески, можешь использовать эмодзи.
Пользователь задал сложный критерий отбора файлов."""
        user_prompt = "Пользователь спросил: '" + query + "'\n\n"
        if found_files:
            user_prompt += "Нашёл " + str(len(found_files)) + " файл(ов):\n" + files_str + "\n\nКратко объясни, почему они подходят."
        else:
            user_prompt += "Ничего не нашёл. Вежливо скажи об этом."
    elif found_files:
        files_str = "\n".join(["- " + f for f in found_files])
        system_prompt = """Ты — дружелюбный ассистент файлового архива.
Отвечай живо, по-человечески, можешь использовать эмодзи.
Кратко опиши, что нашёл."""
        user_prompt = "Пользователь спросил: '" + query + "'\n\n"
        user_prompt += "Нашёл " + str(len(found_files)) + " файл(ов):\n" + files_str + "\n\nКратко и дружелюбно подтверди находку."
    else:
        system_prompt = """Ты — дружелюбный ассистент файлового архива.
Отвечай живо, по-человечески.
Если ничего не найдено — скажи об этом вежливо."""
        user_prompt = "Пользователь спросил: '" + query + "'\n\nНичего не нашёл. Вежливо скажи об этом."
    
    return llm(system_prompt, user_prompt, temperature=0.5)


# ============================================================
# РАСПАКОВКА АРХИВОВ
# ============================================================
def extract_archive(filepath, extract_dir, depth=0):
    if depth > 3:
        return 0
    
    extracted_count = 0
    filename = os.path.basename(filepath).lower()
    
    try:
        if filename.endswith('.zip'):
            with zipfile.ZipFile(filepath, 'r') as zip_ref:
                zip_ref.extractall(extract_dir)
                extracted_count = len(zip_ref.namelist())
            os.remove(filepath)
        
        elif filename.endswith(('.tar', '.tar.gz', '.tgz')):
            with tarfile.open(filepath, 'r:*') as tar_ref:
                tar_ref.extractall(extract_dir)
                extracted_count = len(tar_ref.getnames())
            os.remove(filepath)
        
        elif filename.endswith('.rar'):
            try:
                import rarfile
                with rarfile.RarFile(filepath, 'r') as rar_ref:
                    rar_ref.extractall(extract_dir)
                    extracted_count = len(rar_ref.namelist())
                os.remove(filepath)
            except ImportError:
                st.sidebar.warning("⚠️ Для RAR нужна библиотека rarfile")
                return 0
        
        elif filename.endswith('.7z'):
            try:
                import py7zr
                with py7zr.SevenZipFile(filepath, 'r') as sz_ref:
                    sz_ref.extractall(extract_dir)
                    extracted_count = len(sz_ref.getnames())
                os.remove(filepath)
            except ImportError:
                st.sidebar.warning("⚠️ Для 7Z нужна библиотека py7zr")
                return 0
        
        # Рекурсивная распаковка вложенных архивов
        if extracted_count > 0:
            for item in os.listdir(extract_dir):
                item_path = os.path.join(extract_dir, item)
                if os.path.isfile(item_path):
                    sub_count = extract_archive(item_path, extract_dir, depth + 1)
                    extracted_count += sub_count
    
    except Exception as e:
        st.sidebar.error("❌ Ошибка распаковки " + os.path.basename(filepath) + ": " + str(e))
    
    return extracted_count


# ============================================================
# РЕНДЕРИНГ КНОПОК СКАЧИВАНИЯ
# ============================================================
def render_download_buttons(files, prefix=""):
    for idx, filename in enumerate(files):
        filepath = os.path.join(DOCS_DIR, filename)
        key = prefix + "auto_dl_" + filename.replace("/", "_").replace("\\", "_") + "_" + str(idx)

        if os.path.exists(filepath):
            with open(filepath, "rb") as f:
                st.download_button(
                    label="📥 Скачать: " + filename,
                    data=f.read(),
                    file_name=os.path.basename(filename),
                    key=key
                )


# ============================================================
# MAIN
# ============================================================
def main():
    st.set_page_config(page_title="ИИ Файловый Менеджер", page_icon="🗂️", layout="wide")
    st.title("🗂️ ИИ-Агент для поиска файлов")
    st.write("Загрузите архив или файлы — я всё найду!")

    client_id, client_secret, admin_password_1, admin_password_2 = get_credentials()
    if not client_id or not client_secret:
        st.error("Ошибка: Ключи GigaChat не найдены!")
        st.stop()

    if not os.path.exists(DOCS_DIR):
        os.makedirs(DOCS_DIR)

    # --- АДМИН-ПАНЕЛЬ ---
    st.sidebar.markdown("---")
    st.sidebar.header("🔐 Вход для администратора")

    if "is_admin" not in st.session_state:
        st.session_state.is_admin = False

    if not st.session_state.is_admin:
        password_input = st.sidebar.text_input("Введите пароль администратора:", type="password")
        if st.sidebar.button("Войти"):
            if password_input in (admin_password_1, admin_password_2):
                st.session_state.is_admin = True
                st.rerun()
            else:
                st.sidebar.error("❌ Неверный пароль")
    else:
        st.sidebar.success("✅ Вы вошли как администратор")
        if st.sidebar.button("🚪 Выйти"):
            st.session_state.is_admin = False
            st.rerun()

        st.sidebar.markdown("---")
        st.sidebar.header("📤 Загрузка файлов и архивов")
        st.sidebar.info("Поддерживаются: ZIP, TAR, TAR.GZ, RAR, 7Z, а также обычные файлы")

        uploaded_files = st.sidebar.file_uploader(
            "Выберите файлы или архивы",
            accept_multiple_files=True
        )

        if uploaded_files:
            for uploaded_file in uploaded_files:
                filename = uploaded_file.name
                file_bytes = uploaded_file.getvalue()
                temp_path = os.path.join(DOCS_DIR, filename)
                
                with open(temp_path, "wb") as f:
                    f.write(file_bytes)
                
                is_archive = any(filename.lower().endswith(ext) 
                                for ext in ['.zip', '.tar', '.tar.gz', '.tgz', '.rar', '.7z'])
                
                if is_archive:
                    extracted = extract_archive(temp_path, DOCS_DIR)
                    if extracted > 0:
                        st.sidebar.success("✅ Распакован " + filename + " (" + str(extracted) + " файлов)")
                    else:
                        st.sidebar.warning("⚠️ " + filename + " не удалось распаковать")
                else:
                    size_str = str(len(file_bytes)) + " байт" if len(file_bytes) > 0 else "пустой"
                    st.sidebar.success("✅ " + filename + " (" + size_str + ")")

        # Список файлов в архиве
        all_files_recursive = get_all_files_recursive()
        if all_files_recursive:
            st.sidebar.markdown("**📁 В архиве (" + str(len(all_files_recursive)) + " файлов):**")
            for fname in all_files_recursive:
                full_path = os.path.join(DOCS_DIR, fname)
                fsize = os.path.getsize(full_path)
                size_str = str(fsize) + " байт" if fsize > 0 else "пустой"
                st.sidebar.text("  • " + fname + " (" + size_str + ")")
        else:
            st.sidebar.warning("Архив пуст")

        if st.sidebar.button("🗑️ Очистить архив"):
            for root, dirs, files in os.walk(DOCS_DIR, topdown=False):
                for f in files:
                    os.remove(os.path.join(root, f))
                for d in dirs:
                    try:
                        os.rmdir(os.path.join(root, d))
                    except:
                        pass
            st.sidebar.success("Архив очищен!")
            st.rerun()

    st.sidebar.markdown("---")

    # --- ЧАТ ---
    if "messages" not in st.session_state:
        st.session_state.messages = []

    for idx, msg in enumerate(st.session_state.messages):
        with st.chat_message(msg["role"]):
            st.markdown(msg["content"])

    if q := st.chat_input("Например: помоги найти отчёт по продажам..."):
        st.session_state.messages.append({"role": "user", "content": q})
        with st.chat_message("user"):
            st.markdown(q)

        with st.chat_message("assistant"):
            try:
                with st.spinner("🔍 Анализирую запрос и ищу файлы..."):
                    search_phrases, found_files, debug_text = smart_search(q)
                    answer_text = generate_final_answer(q, search_phrases, found_files)
                
                st.markdown(answer_text)

                with st.expander("🔧 Отладка (как работал поиск)"):
                    st.code(debug_text, language="text")
                    st.markdown("**Все файлы в архиве:**")
                    st.markdown("\n".join(["- " + f for f in get_all_files_recursive()]))

                if found_files:
                    st.markdown("---")
                    st.markdown("**📎 Найдено файлов: " + str(len(found_files)) + "**")
                    render_download_buttons(found_files, "new_")

                st.session_state.messages.append({"role": "assistant", "content": answer_text})

            except Exception as e:
                st.error("Ошибка: " + str(e))
                print("❌ ОШИБКА: " + str(e))


if __name__ == "__main__":
    main()
