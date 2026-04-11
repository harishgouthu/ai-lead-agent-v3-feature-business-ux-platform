import asyncio
from app.rag.vector_store import vector_store

async def main():
    client_id = "d7ae8450-e1ef-43c0-b5e9-235b22d7e6db"   # 👈 replace this
    await vector_store.reset_client(client_id)
    print("✅ Vector store reset complete")

asyncio.run(main())