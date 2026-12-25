from langchain_ollama import ChatOllama
from langchain_core.messages import HumanMessage,ToolMessage
from app.tools.observability import get_logs

llm = ChatOllama(
    model="llama3.2:latest",
    base_url="http://localhost:11434",
)

llm_with_tools = llm.bind_tools([get_logs])  #provides the llm with tools

messages = [
    HumanMessage(
        content="Check the recent logs for the payment-api service."
    )
]

response = llm_with_tools.invoke(messages)   #tells the llm what you want

print("Content:", response.content)
print("Tool calls:", response.tool_calls)    # Shows the tools requests from the llm

if response.tool_calls:
    tool_call = response.tool_calls[0]

    result = get_logs.invoke(tool_call["args"])       #tool is invoked

    messages.append(response)

    tool_message = ToolMessage(
        content=result,
        tool_call_id=tool_call["id"],
    )

    messages.append(tool_message)

    final_response = llm_with_tools.invoke(messages)   #tool response and previous responses sent to llm

    print("Tool result:")
    print(result)

    print("Final answer:")
    print(final_response.content)