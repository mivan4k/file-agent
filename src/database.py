import sqlite3
import os
from pathlib import Path


class FileDatabase:
    """
    База данных для индексации файлов.
    Использует SQLite с полнотекстовым поиском (FTS5).
    """
    
    def __init__(self, db_path="files_index.db"):
        self.db_path = db_path
        self.conn = None
    
    def connect(self):
        """Подключиться к БД и создать таблицы."""
        self.conn = sqlite3.connect(self.db_path)
        self.conn.row_factory = sqlite3.Row  # Возвращает строки как словари
        self._create_tables()
    
    def _create_tables(self):
        """Создать таблицы для файлов и полнотекстовый индекс."""
        cursor = self.conn.cursor()
        
        # Основная таблица файлов
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS files (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                extension TEXT NOT NULL,
                path TEXT UNIQUE NOT NULL,
                size INTEGER DEFAULT 0
            )
        ''')
        
        # Полнотекстовый индекс (FTS5)
        cursor.execute('''
            CREATE VIRTUAL TABLE IF NOT EXISTS files_fts USING fts5(
                name,
                extension,
                content=files,
                content_rowid=id
            )
        ''')
        
        # Триггеры для автоматического обновления FTS
        cursor.execute('''
            CREATE TRIGGER IF NOT EXISTS files_ai AFTER INSERT ON files BEGIN
                INSERT INTO files_fts(rowid, name, extension) 
                VALUES (new.id, new.name, new.extension);
            END
        ''')
        
        cursor.execute('''
            CREATE TRIGGER IF NOT EXISTS files_ad AFTER DELETE ON files BEGIN
                INSERT INTO files_fts(files_fts, rowid, name, extension) 
                VALUES ('delete', old.id, old.name, old.extension);
            END
        ''')
        
        self.conn.commit()
    
    def index_files(self, docs_dir):
        """Проиндексировать все файлы в директории."""
        cursor = self.conn.cursor()
        
        # Очищаем старую базу
        cursor.execute("DELETE FROM files")
        cursor.execute("DELETE FROM files_fts")
        self.conn.commit()
        
        # Индексируем файлы
        files_added = 0
        for root, dirs, files in os.walk(docs_dir):
            for f in files:
                path = os.path.join(root, f)
                name, ext = os.path.splitext(f)
                size = os.path.getsize(path)
                
                try:
                    cursor.execute(
                        "INSERT OR IGNORE INTO files (name, extension, path, size) VALUES (?, ?, ?, ?)",
                        (name.lower(), ext.lower().lstrip('.'), path, size)
                    )
                    files_added += 1
                except sqlite3.IntegrityError:
                    pass  # Файл уже есть
        
        self.conn.commit()
        return files_added
    
    def search_by_keywords(self, keywords, extension=None, limit=100):
        """
        Безопасный поиск по ключевым словам.
        ИИ НЕ пишет SQL — только передаёт параметры.
        """
        cursor = self.conn.cursor()
        
        # Базовый запрос с FTS5
        query = """
            SELECT f.path, f.name, f.extension, f.size
            FROM files f
            JOIN files_fts ON f.id = files_fts.rowid
            WHERE files_fts MATCH ?
        """
        params = []
        
        # Формируем поисковый запрос для FTS5
        if len(keywords) == 1:
            search_term = f"{keywords[0]}*"  # Префиксный поиск
        else:
            search_term = " OR ".join([f"{kw}*" for kw in keywords])
        
        params.append(search_term)
        
        # Фильтр по расширению (если есть)
        if extension:
            query += " AND f.extension = ?"
            params.append(extension.lower().lstrip('.'))
        
        query += f" LIMIT {limit}"
        
        cursor.execute(query, params)
        return [dict(row) for row in cursor.fetchall()]
    
    def search_by_extension(self, extension):
        """Поиск всех файлов с заданным расширением."""
        cursor = self.conn.cursor()
        cursor.execute(
            "SELECT path, name, extension, size FROM files WHERE extension = ?",
            (extension.lower().lstrip('.'),)
        )
        return [dict(row) for row in cursor.fetchall()]
    
    def get_all_files(self):
        """Получить все файлы из базы."""
        cursor = self.conn.cursor()
        cursor.execute("SELECT path, name, extension, size FROM files")
        return [dict(row) for row in cursor.fetchall()]
    
    def close(self):
        """Закрыть соединение."""
        if self.conn:
            self.conn.close()
