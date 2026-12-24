from google import genai
from google.genai import types
import fitz

from app.core.config import settings


def extract_pdf_pages(data: bytes, use_gemini: bool = False) -> list[str]:
    """Extract page text locally or ask Gemini to transcribe/structure the PDF."""
    if use_gemini:
        if not settings.GEMINI_API_KEY:
            raise RuntimeError("GEMINI_API_KEY is required for Gemini PDF extraction")
        client = genai.Client(api_key=settings.GEMINI_API_KEY)
        with fitz.open(stream=data, filetype="pdf") as document:
            page_count = len(document)
        response = client.models.generate_content(
            model=settings.LLM_MODEL,
            contents=[types.Part.from_bytes(data=data, mime_type="application/pdf"),
                      "Extract all readable content page by page as clean Markdown. Start each page with exactly `<!-- PAGE n -->` using its 1-based page number. Preserve Khmer Unicode."],
        )
        text = (response.text or "").strip()
        if not text:
            return []
        sections = []
        for page_number in range(1, page_count + 1):
            marker = f"<!-- PAGE {page_number} -->"
            if marker in text:
                body = text.split(marker, 1)[1].split("<!-- PAGE ", 1)[0].strip()
                sections.append(body)
        return sections if sections else [text]

    with fitz.open(stream=data, filetype="pdf") as document:
        return [page.get_text("text").strip() for page in document]
