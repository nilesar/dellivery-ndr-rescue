# scripts/test_keys.py
import os
from dotenv import load_dotenv
from google import genai
from openai import OpenAI

load_dotenv()

print("--- Testing Gemini Key ---")
try:
    gclient = genai.Client(api_key=os.environ["GEMINI_API_KEY"])
    resp = gclient.models.generate_content(
        model=os.environ.get("GEMINI_MODEL", "gemini-3.5-flash-lite"),
        contents="Reply with exactly one word: NAMASTE",
    )
    print("Gemini OK:", resp.text.strip())
except Exception as e:
    print("Gemini ERROR:", e)

print("\n--- Testing Groq Key ---")
try:
    qclient = OpenAI(
        api_key=os.environ["GROQ_API_KEY"],
        base_url="https://api.groq.com/openai/v1",
    )
    first_model = os.environ.get("GROQ_MODELS", "openai/gpt-oss-20b").split(",")[0].strip()
    resp = qclient.chat.completions.create(
        model=first_model,
        messages=[{"role": "user", "content": "Reply with exactly one word: VANAKKAM"}],
        max_tokens=16,
    )
    print(f"Groq ({first_model}) OK:", resp.choices[0].message.content.strip())
except Exception as e:
    print("Groq ERROR:", e)