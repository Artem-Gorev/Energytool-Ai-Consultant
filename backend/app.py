import logging
from contextlib import asynccontextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import RedirectResponse
from pydantic import BaseModel

from backend.agent.models import DependencyError, DependencyTimeout, RequestConflict
from backend.agent.orchestrator import Orchestrator
from backend.api.chat_routes import Identifier, api_error, review_allowed, router
from backend.api.db_repository import DBRepository
from backend.core.config import Config
from backend.core.proxy import ModelProxy, model_turn_budget
from backend.core.runtime import ConsultantRuntime


@asynccontextmanager
async def lifespan(app: FastAPI):
    logging.getLogger("uvicorn.error").debug("[API]: lifespan")
    logging.getLogger("uvicorn.error").info("[API]: Starting Energytool backend")
    config = Config()
    logger = logging.getLogger("uvicorn.error")
    proxy = ModelProxy(logger=logger, direct_providers=True)
    proxy.validate_server_configuration()
    with TemporaryDirectory() as directory:
        data_dir = Path(config.DATA_DIR)
        kb_path = data_dir / "knowledge-base.zip"
        if not kb_path.is_file():
            source = data_dir / "raw" / "knowledge-base"
            if not source.is_dir():
                raise RuntimeError(f"Knowledge base not found. Expected {kb_path} or {source}")
            kb_path = source
        logger.info("[API]: Loading knowledge base from %s", kb_path)
        engine = ConsultantRuntime(proxy, kb_path, logger=logger).create_engine(Path(directory))
        repo = DBRepository(config.DB_PATH, logger=logger)
        app.state.repo = repo
        app.state.orchestrator = Orchestrator(engine, repo, config.HISTORY_LIMIT, logger=logger)
        yield


app = FastAPI(title="MTS Energytool AI Consultant", lifespan=lifespan)
app.include_router(router)


@app.get("/", include_in_schema=False)
def home() -> RedirectResponse:
    return RedirectResponse(url=app.docs_url)


@app.get("/health", include_in_schema=False)
def health():
    return {"status": "ok"}


class ChatRequest(BaseModel):
    client_token: str
    session_id: str | None = None
    text: str
    request_id: Identifier | None = None
    conversation_id: Identifier | None = None


class NewDialogRequest(BaseModel):
    session_id: Identifier
    client_token: Identifier


@app.post("/api/chat")
def chat(body: ChatRequest, request: Request):
    logging.getLogger("uvicorn.error").debug("[API]: chat")
    if len(body.text) > 2000:
        return api_error(400, "text_too_long")
    repo = request.app.state.repo
    extended = body.request_id is not None or body.conversation_id is not None
    try:
        conversation_id = None
        if body.session_id:
            user_id = repo.owned_session(body.client_token, body.session_id)
        else:
            user_id = repo.get_or_create_user(body.client_token)
            conversation_id = body.conversation_id or body.request_id
        response = repo.get_chat_response(
            user_id, body.request_id, text=body.text, session_id=body.session_id, conversation_id=conversation_id,
        )
        if response is None:
            session_id = body.session_id or repo.create_session(user_id, conversation_id)
            with model_turn_budget():
                response = request.app.state.orchestrator.chat_turn(body.text, session_id, user_id, body.request_id)
    except RequestConflict:
        return api_error(409, "request_id_conflict")
    except LookupError as error:
        if extended:
            return api_error(410, "session_unavailable")
        raise HTTPException(status_code=404, detail=str(error)) from error
    except DependencyTimeout:
        return api_error(504, "consultant_timeout")
    except DependencyError:
        return api_error(503, "consultant_unavailable")
    if extended:
        return response
    return {"answer": response["answer"], "session_id": response["session_id"]}


@app.post("/api/new-dialog")
def new_dialog(body: NewDialogRequest, request: Request):
    logging.getLogger("uvicorn.error").debug("[API]: new_dialog")
    try:
        session_id = request.app.state.orchestrator.reset_context(body.session_id, body.client_token)
    except LookupError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    return {"session_id": session_id}


@app.get("/api/debug/{session_id}")
def get_debug_info(session_id: str, request: Request):
    logging.getLogger("uvicorn.error").debug("[API]: get_debug_info")
    if not review_allowed(request):
        return api_error(401, "review_locked")
    repo = request.app.state.repo
    owner = repo.get_session_owner(session_id)
    if owner is None:
        raise HTTPException(status_code=404, detail="Session not found")
    return {"session_id": session_id, "user_id": owner["user_id"], "history": repo.get_full_history(session_id)}


@app.get("/api/admin/leads")
def get_leads(request: Request):
    logging.getLogger("uvicorn.error").debug("[API]: get_leads")
    if not review_allowed(request):
        return api_error(401, "review_locked")
    return request.app.state.repo.get_leads()


@app.get("/api/admin/user/{user_id}")
def get_user_info(user_id: str, request: Request):
    logging.getLogger("uvicorn.error").debug("[API]: get_user_info")
    if not review_allowed(request):
        return api_error(401, "review_locked")
    user = request.app.state.repo.get_user(user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="User not found")
    user.pop("client_token")
    return {"user": user}
