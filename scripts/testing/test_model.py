import time
from sentence_transformers import SentenceTransformer

start = time.time()

print("Loading small model...")

model = SentenceTransformer(
    "intfloat/multilingual-e5-small"
)

print("✅ Model loaded")

embeddings = model.encode([
    "hello",
    "how are you"
])

print("✅ Embeddings generated")
print(embeddings.shape)

end = time.time()

print(f"Total Time: {end - start:.2f} seconds")