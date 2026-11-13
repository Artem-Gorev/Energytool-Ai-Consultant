import os
import zipfile
import json
import logging
from typing import List, Dict, Any
import numpy as np


# Для примера используем библиотеку BM25 (нужно будет добавить в requirements.txt)
# from rank_bm25 import BM25Okapi

class KWLDBRepository:
    """
    Репозиторий для работы с Базой Знаний (Knowledge Base).
    Отвечает за загрузку документов, нарезку на чанки и поиск.
    """

    def __init__(self, kb_path: str, llm_client, logger: logging.Logger):
        self.kb_path = kb_path
        self.llm_client = llm_client  # Нужен для эмбеддингов (bge-m3)
        self.logger = logger

        self.chunks: List[Dict[str, Any]] = []
        self.bm25_index = None
        # self.vector_index = None  # Здесь будет FAISS/Chroma

        self._load_and_index()

    def _load_and_index(self):
        """Распаковка архива и создание индексов"""
        self.logger.info(f"Загрузка базы знаний из {self.kb_path}...")

        # 1. Чтение документов (пример для JSON/CSV/TXT внутри ZIP)
        raw_documents = self._extract_and_read_zip()

        # 2. Чанкинг (разбиение на логические фрагменты)
        self.chunks = self._chunk_documents(raw_documents)

        # 3. Построение BM25 индекса (поиск по ключевым словам)
        self._build_bm25_index()

        # 4. Построение Векторного индекса (в реальности — через bge-m3)
        # self._build_vector_index()

        self.logger.info(f"База знаний загружена. Всего чанков: {len(self.chunks)}")

    def _extract_and_read_zip(self) -> List[Dict[str, str]]:
        """Вспомогательный метод: распаковка и чтение файлов"""
        documents = []
        # Псевдокод: проверяем наличие файла, распаковываем, читаем
        # if os.path.exists(self.kb_path):
        #     with zipfile.ZipFile(self.kb_path, 'r') as z:
        #         for filename in z.namelist():
        #             if filename.endswith('.json'):
        #                 data = json.loads(z.read(filename))
        #                 documents.extend(data)

        # Заглушка для локальной разработки
        documents = [
            {"text": "Тариф 'Бизнес Энерго' подходит для МСП. Стоимость зависит от объема потребления.",
             "source": "tariffs.json"},
            {"text": "Для СНТ мы предлагаем установку умных счетчиков с удаленным отключением.",
             "source": "snt_solutions.json"},
            {"text": "Компания МТС Energytool помогает найти потери электроэнергии и наладить учет.",
             "source": "about.json"}
        ]
        return documents

    def _chunk_documents(self, documents: List[Dict[str, str]]) -> List[Dict[str, Any]]:
        """Нарезка на чанки (упрощенно: берем текст как есть)"""
        chunks = []
        for doc in documents:
            # В реальности тут должен быть семантический чанкер по 500-800 токенов
            chunks.append({
                "id": len(chunks),
                "text": doc.get("text", ""),
                "source": doc.get("source", "unknown"),
                "metadata": doc.get("metadata", {})
            })
        return chunks

    def _build_bm25_index(self):
        """Построение индекса BM25 для поиска по ключевым словам"""
        # Псевдокод:
        # tokenized_corpus = [doc["text"].lower().split() for doc in self.chunks]
        # self.bm25_index = BM25Okapi(tokenized_corpus)
        pass

    def _get_embeddings(self, texts: List[str]) -> List[List[float]]:
        """Получение эмбеддингов через прокси (модель bge-m3)"""
        # В реальности: запрос к {LLM_BASE_URL}/embeddings
        # Возвращаем случайный вектор для заглушки
        return [np.random.rand(1024).tolist() for _ in texts]

    def search_bm25(self, query: str, top_k: int = 10) -> List[Dict[str, Any]]:
        """Поиск по ключевым словам"""
        # Псевдокод:
        # tokenized_query = query.lower().split()
        # scores = self.bm25_index.get_scores(tokenized_query)
        # top_indices = np.argsort(scores)[-top_k:][::-1]
        # return [self.chunks[i] for i in top_indices if scores[i] > 0]

        # Заглушка для теста:
        return [c for c in self.chunks if any(word in c["text"].lower() for word in query.lower().split())][:top_k]

    def search_vector(self, query: str, top_k: int = 10) -> List[Dict[str, Any]]:
        """Векторный поиск по эмбеддингам"""
        # 1. Получаем эмбеддинг запроса
        query_emb = self._get_embeddings([query])[0]

        # 2. Ищем косинусное расстояние с чанками (если бы был FAISS)
        # ...

        # Заглушка для теста (просто возвращаем все, что есть)
        return self.chunks[:top_k]

    def get_chunk_by_id(self, chunk_id: int) -> Dict[str, Any]:
        """Для отладки: получить конкретный чанк по ID"""
        for chunk in self.chunks:
            if chunk["id"] == chunk_id:
                return chunk
        return {}