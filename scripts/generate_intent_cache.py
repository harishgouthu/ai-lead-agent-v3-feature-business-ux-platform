import asyncio
from app.services.intent import initialize_intent_embeddings

asyncio.run(initialize_intent_embeddings())