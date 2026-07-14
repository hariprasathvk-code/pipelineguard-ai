import os
from dotenv import load_dotenv

load_dotenv()

gemini = os.getenv("GEMINI_API_KEY")
groq = os.getenv("GROQ_API_KEY")

print("Gemini Key:", (gemini[:10] + "...") if gemini else "NOT FOUND")
print("Groq Key:  ", (groq[:10] + "...") if groq else "NOT FOUND")
print(".env loaded successfully!")
