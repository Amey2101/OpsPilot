from langchain.agents import create_agent
from langchain_ollama import ChatOllama

from app.tools.observability import get_logs


model = ChatOllama(
    model="llama3.2:latest",
    base_url="http://localhost:11434",
)

agent = create_agent(
    model=model,
    tools=[get_logs],
)

result = agent.invoke(
    {
        "messages": [
            {
                "role": "user",
                "content": "Check the recent logs for the payment-api service."
            }
        ]
    }
)

for message in result["messages"]:
    print("\n---", type(message).__name__, "---")
    print(message)