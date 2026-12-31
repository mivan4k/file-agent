import os
import re
import json
import zipfile
import tarfile
import hashlib
from collections import defaultdict
import streamlit as st
from dotenv import load_dotenv
from gigachat import GigaChat
from gigachat.models import ChatCompletionRequest, ChatMessage

DOCS_DIR = "my_documents"
DB_PATH = "files_index.db"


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
# КЭШИРОВАНИЕ ОТВЕТОВ ИИ ЧЕРЕЗ ХЕШ ЗАПРОСА
# ============================================================
@st.cache_data(ttl=86400)  # Кэш на 24 часа
def get_cached_llm_response(query_hash, system_prompt, user_prompt):
    """Кэширует ответы ИИ по хешу запроса — экономит токены API."""
    return call_gigachat(system_prompt, user_prompt, temperature=0.5)


# ============================================================
# НОРМАЛИЗАЦИЯ И ВАРИАНТЫ СЛОВ
# ============================================================
KNOWN_EXTENSIONS = {
    "doc", "docx", "xls", "xlsx", "ppt", "pptx", "pdf", "txt", "csv",
    "jpg", "jpeg", "png", "gif", "zip", "tar", "gz", "tgz", "7z", "md", "json"
}


def normalize_text(text):
    return text.lower().strip().replace('ё', 'е')


def get_word_variants(word):
    """Умная нормализация: regex русских окончаний + отрезание символов."""
    word = normalize_text(word)
    if len(word) < 2:
        return [word] if word else []

    if word in KNOWN_EXTENSIONS:
        return [word]

    variants = {word}

    stem = re.sub(
        r'(ами|ями|ого|его|ому|ему|ыми|ими|ах|ях|ом|ем|ой|ей|ий|ый|ое|ее|ая|яя|ые|ие|ов|ев|ей|ам|ям|у|ю|а|я|ы|и|е|о|ь)$',
        '', word
    )
    if len(stem) >= 3:
        variants.add(stem)

    for i in range(1, 4):
        if len(word) - i >= 3:
            variants.add(word[:-i])

    return list(variants)


# ============================================================
# БАЗА ДАННЫХ (SQLite + FTS5)
# ============================================================
@st.cache_resource
def get_database():
    """Инициализировать БД и проиндексировать файлы."""
    from src.database import FileDatabase
    db = FileDatabase(DB_PATH)
    db.connect()
    files_added = db.index_files(DOCS_DIR)
    print(f"📊 Проиндексировано файлов: {files_added}")
    return db


def reindex_database():
    """Переиндексировать БД после загрузки/удаления файлов."""
    from src.database import FileDatabase
    db = FileDatabase(DB_PATH)
    db.connect()
    files_added = db.index_files(DOCS_DIR)
    print(f"🔄 БД переиндексирована: {files_added} файлов")
    return db


# ============================================================
# ХЕШ-ИНДЕКС ФАЙЛОВ (для поиска дубликатов и быстрого поиска)
# ============================================================
class FileHashIndex:
    """
    Хеш-индекс для быстрого поиска файлов.
    Использует хеш-таблицы (словари Python) для O(1) доступа.
    """
    
    def __init__(self):
        self._ext_index = defaultdict(list)
        self._name_index = defaultdict(list)
        self._content_hash_index = defaultdict(list)
    
    def add_file(self, path: str, content: bytes = None):
        filename = os.path.basename(path)
        name_no_ext, ext = os.path.splitext(filename)
        ext_clean = ext.lstrip('.').lower()
        
        self._ext_index[ext_clean].append(path)
        self._name_index[name_no_ext.lower()].append(path)
        
        if content is not None:
            content_hash = hashlib.md5(content).hexdigest()
            self._content_hash_index[content_hash].append(path)
    
    def find_by_extension(self, ext: str) -> list:
        return self._ext_index.get(ext.lower().lstrip('.'), [])
    
    def find_by_name(self, name: str) -> list:
        return self._name_index.get(name.lower(), [])
    
    def find_duplicates(self, path: str, content: bytes) -> list:
        content_hash = hashlib.md5(content).hexdigest()
        return [p for p in self._content_hash_index.get(content_hash, []) if p != path]
    
    def get_stats(self) -> dict:
        """Статистика хеш-индекса."""
        return {
            'extensions': len(self._ext_index),
            'unique_names': len(self._name_index),
            'content_hashes': len(self._content_hash_index),
            'total_files': sum(len(v) for v in self._ext_index.values())
        }


@st.cache_data(ttl=3600)
def build_file_index(docs_dir=DOCS_DIR) -> FileHashIndex:
    """Построить хеш-индекс всех файлов в архиве."""
    index = FileHashIndex()
    
    if not os.path.exists(docs_dir):
        return index
    
    for root, dirs, files in os.walk(docs_dir):
        for f in files:
            path = os.path.join(root, f)
            try:
                with open(path, 'rb') as file:
                    content = file.read(1024)
                index.add_file(path, content)
            except (IOError, OSError):
                index.add_file(path)
    
    return index


def find_duplicate_files(docs_dir=DOCS_DIR) -> list:
    """Найти дубликаты файлов через MD5-хеширование содержимого."""
    index = build_file_index(docs_dir)
    duplicates = []
    
    for ext, paths in index._ext_index.items():
        for path in paths:
            try:
                with open(path, 'rb') as f:
                    content = f.read()
                dups = index.find_duplicates(path, content)
                if dups:
                    duplicates.append({
                        'file': path,
                        'duplicates': dups,
                        'hash': hashlib.md5(content).hexdigest()
                    })
            except (IOError, OSError):
                continue
    
    return duplicates


# ============================================================
# ПОИСК ПО КЛЮЧЕВОМУ СЛОВУ
# ============================================================
def search_by_keyword(keyword, docs_dir=DOCS_DIR, file_index=None):
    if not os.path.exists(docs_dir):
        return []

    keyword = normalize_text(keyword)
    if len(keyword) < 2:
        return []

    if file_index is not None:
        exact_matches = file_index.find_by_name(keyword)
        if exact_matches:
            return exact_matches
        
        ext_matches = file_index.find_by_extension(keyword)
        if ext_matches:
            return ext_matches

    variants = get_word_variants(keyword)
    matched = []

    for root, dirs, files in os.walk(docs_dir):
        for f in files:
            name_no_ext, ext = os.path.splitext(normalize_text(f))
            ext_clean = ext.lstrip('.')

            for variant in variants:
                if variant == ext_clean or variant in name_no_ext:
                    rel_path = os.path.relpath(os.path.join(root, f), docs_dir)
                    if rel_path not in matched:
                        matched.append(rel_path)
                    break
    return matched


def get_all_files_recursive(docs_dir=DOCS_DIR):
    """Получить все файлы (fallback, если БД недоступна)."""
    if not os.path.exists(docs_dir):
        return []
    result = []
    for root, dirs, files in os.walk(docs_dir):
        for f in files:
            rel_path = os.path.relpath(os.path.join(root, f), docs_dir)
            result.append(rel_path)
    return result


# ============================================================
# АНАЛИЗ ЗАПРОСА ИИ
# ============================================================
def analyze_query_with_ai(query, files_list, llm=call_gigachat):
    files_str = "\n".join(["- " + f for f in files_list]) if files_list else "(архив пуст)"

    system_prompt = """Ты — парсер поисковых запросов. Верни СТРОГО JSON-объект:
{
  "keywords": ["слово1", "слово2"],
  "extension": "pdf"
}

ПРАВИЛА:
1. keywords — 1-3 ключевых слова для поиска (без расширений).
2. extension — расширение файла, если оно явно упоминается (pdf, docx, txt, pptx, xlsx).
3. Если расширения нет — верни null.
4. Отбрось служебные слова (привет, найди, покажи, мне, я, хочу, есть, какие, все, и, а, но, в, на, по).
5. ЕСЛИ ЗАПРОС НА АНГЛИЙСКОМ — ПЕРЕВЕДИ КЛЮЧЕВЫЕ СЛОВА НА РУССКИЙ.
6. Только JSON, без лишнего текста.

ПРИМЕРЫ:
"найди презентации" → {"keywords": ["презентация"], "extension": "pptx"}
"отчет по продажам" → {"keywords": ["отчет", "продажа"], "extension": null}
"все pdf файлы" → {"keywords": [], "extension": "pdf"}
"find reports" → {"keywords": ["отчет"], "extension": null}"""

    user_prompt = "Запрос: '" + query + "'\n\nФайлы в архиве:\n" + files_str + "\n\nВерни JSON:"

    try:
        response_text = llm(system_prompt, user_prompt, temperature=0.2)

        json_match = re.search(r'\{.*?\}', response_text, re.DOTALL)
        if json_match:
            result = json.loads(json_match.group(0))
            keywords = result.get('keywords', [])
            extension = result.get('extension')
            
            cleaned_keywords = [
                normalize_text(k) for k in keywords
                if isinstance(k, str) and len(normalize_text(k)) >= 2
            ][:3]
            
            if extension and isinstance(extension, str):
                cleaned_keywords.append(normalize_text(extension))
            
            if cleaned_keywords:
                return cleaned_keywords
    except Exception as e:
        print("⚠️ Ошибка парсинга JSON: " + str(e))

    stop_words = {"привет", "помоги", "найди", "найти", "покажи", "мне", "я", "хочу", "чтобы", "ты", "есть", "какие",
                  "все", "и", "а", "но", "в", "на", "по"}
    query_clean = re.sub(r'[^\w\s\-_а-яё]', ' ', normalize_text(query))
    words = [w for w in query_clean.split() if len(w) >= 2 and w not in stop_words]
    return words[:3] if words else [normalize_text(query)]


# ============================================================
# ДЕТЕРМИНИРОВАННЫЙ ФИЛЬТР (regex)
# ============================================================
def filter_files_deterministic(query, files_list):
    """Точный фильтр через регулярные выражения."""
    q = normalize_text(query)
    matched = []

    ordinals = {
        "первая": 0, "1": 0, "вторая": 1, "2": 1,
        "третья": 2, "3": 2, "четвертая": 3, "4": 3, "пятая": 4, "5": 4,
        "шестая": 5, "6": 5, "седьмая": 6, "7": 6, "восьмая": 7, "8": 7,
        "девятая": 8, "9": 8, "десятая": 9, "10": 9
    }

    pos_match = re.search(
        r'(первая|вторая|третья|четвертая|пятая|шестая|седьмая|восьмая|девятая|десятая|\d+)\s+буква\s+([a-zа-яё0-9])', q)
    start_match = re.search(r'начинает(?:ся|ся)\s+на\s+([a-zа-яё0-9]+)', q)
    end_match = re.search(r'заканчивает(?:ся|ся)\s+на\s+([a-zа-яё0-9]+)', q)
    last_match = re.search(r'последняя\s+буква\s+([a-zа-яё0-9])', q)
    longer_match = re.search(r'(длиннее|больше)\s+(\d+)\s*(символ|знак|букв)', q)
    shorter_match = re.search(r'(короче|меньше)\s+(\d+)\s*(символ|знак|букв)', q)
    not_contains_letter_match = re.search(r'не\s+содержит\s+букву?\s+([a-zа-яё])', q)
    contains_letter_match = re.search(r'содержит\s+букву?\s+([a-zа-яё])', q)

    if not any([pos_match, start_match, end_match, last_match, longer_match,
                shorter_match, not_contains_letter_match, contains_letter_match,
                "с цифр" in q, "без цифр" in q]):
        return None

    for f in files_list:
        name_no_ext = normalize_text(os.path.splitext(os.path.basename(f))[0])

        if pos_match:
            pos_word = pos_match.group(1)
            idx = ordinals.get(pos_word)
            if idx is None and pos_word.isdigit():
                idx = int(pos_word) - 1
            char = normalize_text(pos_match.group(2))
            if idx is not None and 0 <= idx < len(name_no_ext) and name_no_ext[idx] == char:
                matched.append(f)
        elif start_match:
            if name_no_ext.startswith(normalize_text(start_match.group(1))):
                matched.append(f)
        elif end_match:
            if name_no_ext.endswith(normalize_text(end_match.group(1))):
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
        elif not_contains_letter_match:
            char = normalize_text(not_contains_letter_match.group(1))
            if char not in name_no_ext:
                matched.append(f)
        elif contains_letter_match:
            char = normalize_text(contains_letter_match.group(1))
            if char in name_no_ext:
                matched.append(f)
        elif "с цифр" in q or "содержит цифр" in q:
            if any(c.isdigit() for c in name_no_ext):
                matched.append(f)
        elif "без цифр" in q:
            if not any(c.isdigit() for c in name_no_ext):
                matched.append(f)

    return matched


# ============================================================
# ИИ-ФИЛЬТР (FALLBACK)
# ============================================================
def filter_files_with_ai(query, files_list, llm=call_gigachat):
    """ИИ-фильтр как fallback."""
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
        letters_str = ", ".join([f"{i + 1}='{l}'" for i, l in enumerate(item["letters"])])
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
                return [f for f in filtered_files if isinstance(f, str) and f in files_list]
    except Exception as e:
        print("⚠️ Ошибка ИИ-фильтра: " + str(e))

    return []


def is_complex_query(query):
    query_lower = normalize_text(query)
    complex_patterns = [
        r'(первая|вторая|третья|четвертая|пятая|шестая|седьмая|восьмая|девятая|десятая|\d+)\s+букв[аы]',
        r'букв[аы]\s+с\s+\S+\s+по\s+\S+',
        r'последняя\s+букв[аы]',
        r'начинается\s+на',
        r'заканчивается\s+на',
        r'(длиннее|больше|короче|меньше)\s+\d+\s*(символ|знак|букв)',
        r'(?:не\s+)?содержит\s+букв',
        r'без\s+цифр', r'с\s+цифр', r'только\s+буквы', r'только\s+цифры',
        r'похожие\s+на',
    ]
    return any(re.search(pattern, query_lower) for pattern in complex_patterns)


# ============================================================
# ПРОВЕРКА ОБЩЕГО ЗАПРОСА
# ============================================================
def check_is_general_request(query):
    """Проверяет, является ли запрос общим ("покажи все файлы")."""
    q = re.sub(r'[^\w\sа-яё]', '', normalize_text(query)).strip()

    exact_general = [
        "покажи все", "показать все", "выведи все", "список файлов",
        "какие файлы есть", "что есть в архиве", "все файлы",
        "полный список", "перечень", "что у тебя есть",
        "какие файлы", "файлы есть", "какие файлы есть на сервере"
    ]

    if q in ["все", "список", "файлы", "покажи все файлы", "выведи все файлы", "покажи все", "список файлов"]:
        return True

    if any(phrase in q for phrase in exact_general):
        stop_after_general = {"файл", "файлы", "документ", "документы", "архив"}
        words_after = q.split()
        found_general = False
        for i, word in enumerate(words_after):
            if word in stop_after_general:
                found_general = True
                remaining = words_after[i + 1:]
                meaningful = [w for w in remaining if w not in {"есть", "на", "в", "архиве", "сервере", "папке"}]
                if not meaningful:
                    return True
                break
        if found_general:
            return False
        if q in exact_general:
            return True

    return False


# ============================================================
# УМНЫЙ ПОИСК (с БД и хеш-индексом)
# ============================================================
def smart_search(query, db=None, docs_dir=DOCS_DIR, llm=call_gigachat):
    if db is not None:
        files_list = [f['path'] for f in db.get_all_files()]
    else:
        files_list = get_all_files_recursive(docs_dir)

    if not files_list:
        return [], [], "Архив пуст"

    debug_info = ["📁 Всего файлов в архиве: " + str(len(files_list))]

    if check_is_general_request(query):
        debug_info.append("🌐 Общий запрос — возвращаем ВСЕ файлы")
        return ["все"], files_list, "\n".join(debug_info)

    if is_complex_query(query):
        debug_info.append("🧠 Сложный критерий — пробуем точный фильтр")

        filtered = filter_files_deterministic(query, files_list)

        if filtered is not None:
            debug_info.append("✅ Детерминированный фильтр: " + str(len(filtered)) + " файлов")
            if filtered:
                debug_info.append("   → " + ", ".join(filtered[:5]) + ("..." if len(filtered) > 5 else ""))
            return ["фильтр"], filtered, "\n".join(debug_info)
        else:
            debug_info.append("⚠️ Детерминированный не понял — используем ИИ-фильтр")
            filtered = filter_files_with_ai(query, files_list, llm=llm)
            debug_info.append("🤖 ИИ-фильтр вернул: " + str(len(filtered)) + " файлов")
            if filtered:
                debug_info.append("   → " + ", ".join(filtered[:5]) + ("..." if len(filtered) > 5 else ""))
            return ["фильтр"], filtered, "\n".join(debug_info)

    search_phrases = analyze_query_with_ai(query, files_list, llm=llm)
    debug_info.append("🤖 ИИ предложил фразы: " + ", ".join(search_phrases))

    keywords = []
    extension = None
    
    for phrase in search_phrases:
        if phrase in KNOWN_EXTENSIONS:
            extension = phrase
        else:
            keywords.append(phrase)
    
    debug_info.append(f"🔑 Ключевые слова: {keywords}")
    if extension:
        debug_info.append(f"📎 Расширение: {extension}")

    all_found = []
    
    if db is not None and keywords:
        try:
            results = db.search_by_keywords(keywords, extension=extension)
            all_found = [r['path'] for r in results]
            debug_info.append(f"✅ БД нашла: {len(all_found)} файлов")
        except Exception as e:
            debug_info.append(f"⚠️ Ошибка БД: {e}")
            all_found = []
    
    if not all_found and keywords:
        file_index = build_file_index(docs_dir)
        for phrase in keywords:
            variants = get_word_variants(phrase)
            debug_info.append("🔍 '" + phrase + "' → варианты: " + ", ".join(variants))

            found = search_by_keyword(phrase, docs_dir, file_index=file_index)
            if found:
                debug_info.append("   ✅ Найдено: " + ", ".join(found))
            else:
                debug_info.append("   ❌ Не найдено")

            for f in found:
                if f not in all_found:
                    all_found.append(f)
    
    if not all_found and extension and db is not None:
        try:
            results = db.search_by_extension(extension)
            all_found = [r['path'] for r in results]
            debug_info.append(f"📎 БД нашла по расширению: {len(all_found)} файлов")
        except Exception as e:
            debug_info.append(f"⚠️ Ошибка БД: {e}")

    if not all_found:
        debug_info.append("⚠️ Ничего не нашли, делаем fallback-поиск...")
        stop_words = {"привет", "помоги", "найди", "найти", "покажи", "мне", "я", "хочу", "чтобы", "ты", "есть",
                      "какие", "все", "и", "а", "но", "в", "на", "по", "с", "из", "от", "до", "за", "к", "у"}
        query_clean = re.sub(r'[^\w\s\-_а-яё]', ' ', normalize_text(query))
        fallback_words = [w for w in query_clean.split() if len(w) >= 2 and w not in stop_words]

        file_index = build_file_index(docs_dir)
        for word in fallback_words:
            variants = get_word_variants(word)
            debug_info.append("  Fallback: '" + word + "' → варианты: " + ", ".join(variants))

            found = search_by_keyword(word, docs_dir, file_index=file_index)
            if found:
                debug_info.append("   ✅ Найдено: " + ", ".join(found))

            for f in found:
                if f not in all_found:
                    all_found.append(f)

    debug_text = "\n".join(debug_info)
    return search_phrases, all_found, debug_text


# ============================================================
# ГЕНЕРАЦИЯ ОТВЕТА (с кэшированием через хеш)
# ============================================================
def generate_final_answer(query, search_phrases, found_files, llm=call_gigachat):
    is_general = (search_phrases == ["все"])
    is_filtered = (search_phrases == ["фильтр"])

    if is_general:
        files_str = "\n".join(["- " + f for f in found_files])
        system_prompt = """Ты — дружелюбный ассистент файлового архива.
Отвечай живо, по-человечески, можешь использовать эмодзи.
Пользователь попросил показать ВСЕ файлы. Перечисли их и скажи общее количество."""
        user_prompt = "В архиве " + str(
            len(found_files)) + " файл(ов):\n" + files_str + "\n\nКратко и дружелюбно перечисли все файлы."
    elif is_filtered:
        files_str = "\n".join(["- " + f for f in found_files])
        system_prompt = """Ты — дружелюбный ассистент файлового архива.
Отвечай живо, по-человечески, можешь использовать эмодзи.
Пользователь задал сложный критерий отбора файлов."""
        user_prompt = "Пользователь спросил: '" + query + "'\n\n"
        if found_files:
            user_prompt += "Нашёл " + str(
                len(found_files)) + " файл(ов):\n" + files_str + "\n\nКратко объясни, почему они подходят."
        else:
            user_prompt += "Ничего не нашёл. Вежливо скажи об этом."
    elif found_files:
        files_str = "\n".join(["- " + f for f in found_files])
        system_prompt = """Ты — дружелюбный ассистент файлового архива.
Отвечай живо, по-человечески, можешь использовать эмодзи.
Кратко опиши, что нашёл."""
        user_prompt = "Пользователь спросил: '" + query + "'\n\n"
        user_prompt += "Нашёл " + str(
            len(found_files)) + " файл(ов):\n" + files_str + "\n\nКратко и дружелюбно подтверди находку."
    else:
        system_prompt = """Ты — дружелюбный ассистент файлового архива.
Отвечай живо, по-человечески.
Если ничего не найдено — скажи об этом вежливо."""
        user_prompt = "Пользователь спросил: '" + query + "'\n\nНичего не нашёл. Вежливо скажи об этом."

    # Хешируем запрос для кэширования ответа ИИ
    query_hash = hashlib.md5(f"{query}:{search_phrases}:{len(found_files)}".encode()).hexdigest()
    
    return get_cached_llm_response(query_hash, system_prompt, user_prompt)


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
                base_abs = os.path.abspath(extract_dir)
                for member in zip_ref.namelist():
                    target_path = os.path.abspath(os.path.join(extract_dir, member))
                    if not target_path.startswith(base_abs + os.sep) and target_path != base_abs:
                        continue
                    zip_ref.extract(member, extract_dir)
                    if not member.endswith('/'):
                        extracted_count += 1
            os.remove(filepath)

        elif filename.endswith(('.tar', '.tar.gz', '.tgz')):
            with tarfile.open(filepath, 'r:*') as tar_ref:
                tar_ref.extractall(extract_dir, filter="data")
                extracted_count = sum(1 for m in tar_ref.getmembers() if m.isfile())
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

        if extracted_count > 0:
            for item in os.listdir(extract_dir):
                item_path = os.path.join(extract_dir, item)
                if os.path.isfile(item_path) and item.lower().endswith(
                    ('.zip', '.tar', '.tar.gz', '.tgz', '.rar', '.7z')
                ):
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

    # Инициализация БД
    try:
        db = get_database()
        st.sidebar.success("✅ База данных инициализирована")
    except Exception as e:
        st.sidebar.warning(f"⚠️ БД недоступна: {e}. Используем fallback.")
        db = None

    # --- АДМИН-ПАНЕЛЬ ---
    st.sidebar.markdown("---")
    st.sidebar.header("🔐 Вход для администратора")

    valid_passwords = [p for p in (admin_password_1, admin_password_2) if p and p.strip()]

    if "is_admin" not in st.session_state:
        st.session_state.is_admin = False

    if not valid_passwords:
        st.sidebar.info("Вход в админ-панель отключён (пароли не заданы).")
    elif not st.session_state.is_admin:
        password_input = st.sidebar.text_input("Введите пароль администратора:", type="password")
        if st.sidebar.button("Войти"):
            if password_input and password_input in valid_passwords:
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

        files_changed = False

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
                        files_changed = True
                    else:
                        st.sidebar.warning("⚠️ " + filename + " не удалось распаковать")
                else:
                    size_str = str(len(file_bytes)) + " байт" if len(file_bytes) > 0 else "пустой"
                    st.sidebar.success("✅ " + filename + " (" + size_str + ")")
                    files_changed = True

        if files_changed and db is not None:
            db = reindex_database()
            st.sidebar.info("🔄 База данных обновлена")

        if db is not None:
            all_files_recursive = [f['path'] for f in db.get_all_files()]
        else:
            all_files_recursive = get_all_files_recursive()

        if all_files_recursive:
            st.sidebar.markdown("**📁 В архиве (" + str(len(all_files_recursive)) + " файлов):**")
            for fname in all_files_recursive[:20]:
                full_path = os.path.join(DOCS_DIR, fname)
                fsize = os.path.getsize(full_path) if os.path.exists(full_path) else 0
                size_str = str(fsize) + " байт" if fsize > 0 else "пустой"
                st.sidebar.text("  • " + fname + " (" + size_str + ")")
            if len(all_files_recursive) > 20:
                st.sidebar.text(f"  ... и ещё {len(all_files_recursive) - 20} файлов")
        else:
            st.sidebar.warning("Архив пуст")

        # Кнопка поиска дубликатов
        if st.sidebar.button("🔍 Найти дубликаты"):
            with st.spinner("Анализирую файлы..."):
                dups = find_duplicate_files()
            if dups:
                st.sidebar.warning(f"Найдено {len(dups)} групп дубликатов")
                for dup in dups[:5]:
                    st.sidebar.text(f"  Файл: {dup['file']}")
                    st.sidebar.text(f"  Хеш MD5: {dup['hash'][:16]}...")
                    for d in dup['duplicates']:
                        st.sidebar.text(f"    → {d}")
            else:
                st.sidebar.success("Дубликатов не найдено")

        # Кнопка статистики хеш-индекса
        if st.sidebar.button("📊 Статистика индекса"):
            index = build_file_index()
            stats = index.get_stats()
            st.sidebar.info(f"""
**📊 Хеш-индекс файлов:**

- Уникальных расширений: {stats['extensions']}
- Уникальных имён: {stats['unique_names']}
- Уникальных хешей содержимого: {stats['content_hashes']}
- Всего файлов: {stats['total_files']}
            """)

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
            
            if db is not None:
                db = reindex_database()
            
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
                    search_phrases, found_files, debug_text = smart_search(q, db=db)
                    answer_text = generate_final_answer(q, search_phrases, found_files)

                st.markdown(answer_text)

                with st.expander("🔧 Отладка (как работал поиск)"):
                    st.code(debug_text, language="text")
                    st.markdown("**Все файлы в архиве:**")
                    st.markdown("\n".join(["- " + f for f in all_files_recursive[:50]]))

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
