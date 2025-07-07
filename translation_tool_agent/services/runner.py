from google.adk.memory.in_memory_memory_service import InMemoryMemoryService
from google.adk.runners import Runner

def create_runner(app_name, agent, session_service):
    memory_service = InMemoryMemoryService()
    runner = Runner(
        app_name=app_name,
        agent=agent,
        session_service=session_service,
        memory_service=memory_service
    )
    return runner