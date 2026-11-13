import logging
from config import Config
from api import DBRepository
from services.llm import LLMClient
from services.rag import RAGService
from core.dispatcher import CommandDispatcher

# Настройка логов
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("EnergyBot")


def main():
    # 1. Инициализация компонентов
    repo = DBRepository(Config.DB_PATH)
    llm = LLMClient()
    rag = RAGService()
    dispatcher = CommandDispatcher(llm, rag, repo, logger)

    # 2. Симуляция работы пользователя
    print("--- Бот МТС Energytool запущен (введите 'exit' для выхода) ---")

    client_token = "browser_token_123"
    user_id = repo.get_or_create_user(client_token)
    session_id = repo.create_session(user_id)

    print(f"[Система]: Создан диалог {session_id} для пользователя {user_id}")

    while True:
        user_input = input("\nВы: ")
        if user_input.lower() in ["exit", "quit"]:
            break

        answer = dispatcher.process_user_message(user_input, session_id, user_id)
        print(f"Бот: {answer}")


if __name__ == "__main__":
    main()