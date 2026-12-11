"""Pembungkus LLM (LangChain + OpenRouter). Jika gagal/tidak ada API key, hasilnya None."""
from functools import lru_cache
from config import OPENROUTER_API_KEY, OPENROUTER_MODEL


@lru_cache(maxsize=1)
def get_llm():
    if not OPENROUTER_API_KEY:
        return None
    from langchain_openrouter import ChatOpenRouter
    return ChatOpenRouter(model=OPENROUTER_MODEL, api_key=OPENROUTER_API_KEY,
                          temperature=0, max_retries=1, timeout=60_000)


def tanya_llm(skema, prompt):
    """Minta LLM mengisi skema Pydantic. Mengembalikan None jika LLM tidak tersedia/gagal."""
    llm = get_llm()
    if llm is None:
        return None
    try:
        return llm.with_structured_output(skema, method="json_schema").invoke(prompt)
    except Exception as e:
        print(f"[LLM] gagal ({type(e).__name__}), memakai aturan sederhana.")
        return None
