import logging
import os
from contextlib import asynccontextmanager
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel
from typing import Optional

# Наши импорты
from core.config import Config
from api.db_repository import DBRepository
from api.qwen_client import QwenClient
from api.kwl_db_repository import KWLDBRepository
from rag.rag import RAGService
from agent.orchestrator import Orchestrator

# Глобальные переменные для доступа к сервисам
services = {}

# Настройка логирования
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("EnergyBot")


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Инициализация при старте сервера и очистка при выключении"""
    logger.info("Запуск сервисов ИИ-консультанта...")

    config = Config()

    # 1. БД
    repo = DBRepository(config.DB_PATH)

    # 2. Нейросеть
    llm = QwenClient()

    # 3. База знаний и RAG
    kb_path = os.path.join(config.DATA_DIR, "knowledge-base.zip")
    kwl_repo = KWLDBRepository(kb_path, llm, logger)
    rag = RAGService(kwl_repo, llm, logger)

    # 4. Оркестратор
    orchestrator = Orchestrator(
        llm_client=llm,
        rag_service=rag,
        repo=repo,
        config=config,
        logger=logger
    )

    # Сохраняем в глобальный контекст
    services["repo"] = repo
    services["orchestrator"] = orchestrator

    yield  # Сервер работает...

    logger.info("Остановка сервисов...")


app = FastAPI(title="MTS Energytool AI Consultant", lifespan=lifespan)


# === МОДЕЛИ ДАННЫХ ДЛЯ ЗАПРОСОВ ===

class ChatRequest(BaseModel):
    client_token: str  # Токен браузера (из localStorage)
    session_id: Optional[str] = None  # Если None, создадим новую
    text: str


class NewDialogRequest(BaseModel):
    session_id: str


# === ЭНДПОИНТЫ ===

@app.post("/api/chat")
async def chat(request: ChatRequest):
    repo: DBRepository = services["repo"]
    orchestrator: Orchestrator = services["orchestrator"]

    # 1. Узнаем или создаем пользователя
    user_id = repo.get_or_create_user(request.client_token)

    # 2. Если сессии нет, создаем новую
    session_id = request.session_id
    if not session_id:
        session_id = repo.create_session(user_id)

    # 3. Передаем сообщение в Оркестратор
    try:
        answer = orchestrator.process_user_message(
            user_text=request.text,
            session_id=session_id,
            user_id=user_id
        )
        return {"answer": answer, "session_id": session_id}
    except Exception as e:
        logger.error(f"Ошибка в чате: {e}")
        raise HTTPException(status_code=500, detail="Internal Server Error")


@app.post("/api/new-dialog")
async def new_dialog(request: NewDialogRequest):
    orchestrator: Orchestrator = services["orchestrator"]
    try:
        new_session_id = orchestrator.reset_context(request.session_id)
        return {"session_id": new_session_id}
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))


# === ЭНДПОИНТЫ ДЛЯ АДМИНКИ И ЖЮРИ ===

@app.get("/api/debug/{session_id}")
async def get_debug_info(session_id: str):
    """Режим отладки: отдаем всю историю с latency и выжимку"""
    repo: DBRepository = services["repo"]
    history = repo.get_full_history(session_id)
    owner = repo.get_session_owner(session_id)
    if not owner:
        raise HTTPException(status_code=404, detail="Session not found")
    return {
        "session_id": session_id,
        "user_id": owner["user_id"],
        "history": history
    }


@app.get("/api/admin/leads")
async def get_leads():
    """Список заявок для менеджера"""
    repo: DBRepository = services["repo"]
    return repo.get_leads()


@app.get("/api/admin/user/{user_id}")
async def get_user_info(user_id: str):
    """Карточка клиента со всеми его сессиями"""
    repo: DBRepository = services["repo"]
    user = repo.get_user(user_id)
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    # В нашем репозитории должен быть метод get_sessions_by_user (мы его обсуждали)
    # sessions = repo.get_sessions_by_user(user_id)
    return {"user": user} 