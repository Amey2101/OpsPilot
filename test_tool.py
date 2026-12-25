from app.tools.observability import get_logs


print("Name:", get_logs.name)
print("Description:", get_logs.description)

print("\nSchema:")
print(get_logs.args_schema.model_json_schema())

print("\nExecution:")
print(get_logs.invoke({"service": "payment-api"}))