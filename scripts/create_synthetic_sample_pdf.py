"""Create a synthetic, privacy-safe PDF for exercising the upload and RAG flow."""

from pathlib import Path


OUT = Path(__file__).resolve().parents[1] / "output" / "pdf" / "synthetic-rag-demo.pdf"
PAGE_W, PAGE_H = 612, 792


def escape(value: str) -> str:
    return value.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def text(x: int, y: int, size: int, value: str, font: str = "F1", color=(0.12, 0.18, 0.25)) -> str:
    r, g, b = color
    return f"BT /{font} {size} Tf {r} {g} {b} rg 1 0 0 1 {x} {y} Tm ({escape(value)}) Tj ET\n"


def page_content(page_number: int, title: str, subtitle: str, sections: list[tuple[str, list[str]]]) -> bytes:
    parts = ["0.04 0.38 0.40 rg 0 730 612 62 re f\n",
             text(48, 774, 9, "FICTIONAL CASE STUDY  |  SYNTHETIC DATA", color=(1, 1, 1)),
             text(48, 742, 25, title, color=(1, 1, 1)),
             text(48, 715, 10, subtitle, color=(0.82, 0.94, 0.93))]
    y = 665
    for heading, lines in sections:
        parts.append(text(48, y, 15, heading, "F2", (0.04, 0.38, 0.40)))
        y -= 24
        for line in lines:
            parts.append(text(52, y, 10, line))
            y -= 16
        y -= 18
    parts.extend(["0.80 0.85 0.87 RG 48 42 m 564 42 l S\n",
                  text(48, 25, 8, "All people, companies, figures, and events in this sample are invented."),
                  text(540, 25, 8, str(page_number))])
    return "".join(parts).encode("ascii")


pages = [
    page_content(1, "Northstar Garden Supply", "Sample organization profile for testing PDF text retrieval", [
        ("Overview", [
            "Northstar Garden Supply is a fictional neighborhood shop founded in 2021 in Cedar Bay.",
            "It sells seeds, tools, planters, and beginner kits to home gardeners and schools.",
            "The store has 8 fictional staff members and serves customers through a shop and website.",
        ]),
        ("Customer problem", [
            "Customers often need help choosing plants that fit small balconies and local weather.",
            "The shop created short care guides and a question desk to make gardening easier.",
        ]),
        ("Made-up operating facts", [
            "The fictional shop carries about 240 products and packs online orders each weekday.",
            "Its imaginary 2025 customer survey reported that 4 in 5 respondents liked the care guides.",
        ]),
    ]),
    page_content(2, "Services and next steps", "Continuation of the Northstar Garden Supply fictional case study", [
        ("Main services", [
            "A starter kit contains a pot, soil, three seed packets, and a printed growing calendar.",
            "The website lets customers reserve products for pickup and read plant care instructions.",
            "Monthly workshops teach composting, herb growing, and container gardening basics.",
        ]),
        ("Technology and goals", [
            "The fictional website uses a small catalog, a pickup calendar, and an email newsletter.",
            "The shop wants to reduce packing mistakes and publish more beginner-friendly guides.",
            "A proposed project is a searchable help center based on approved care articles.",
        ]),
        ("Sample questions", [
            "What customer problem does Northstar Garden Supply address?",
            "What is included in the starter kit?",
            "Which improvements does the fictional shop want to make next?",
        ]),
    ]),
]


def build_pdf() -> None:
    OUT.parent.mkdir(parents=True, exist_ok=True)
    objects: list[bytes] = []

    def add(data: bytes) -> int:
        objects.append(data)
        return len(objects)

    catalog_id = add(b"")
    pages_id = add(b"")
    font_regular = add(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    font_bold = add(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold >>")
    page_ids = []
    for content in pages:
        stream_id = add(f"<< /Length {len(content)} >>\nstream\n".encode() + content + b"endstream")
        page_id = add(
            f"<< /Type /Page /Parent {pages_id} 0 R /MediaBox [0 0 {PAGE_W} {PAGE_H}] "
            f"/Resources << /Font << /F1 {font_regular} 0 R /F2 {font_bold} 0 R >> >> "
            f"/Contents {stream_id} 0 R >>".encode()
        )
        page_ids.append(page_id)
    objects[catalog_id - 1] = f"<< /Type /Catalog /Pages {pages_id} 0 R >>".encode()
    objects[pages_id - 1] = f"<< /Type /Pages /Kids [{' '.join(f'{pid} 0 R' for pid in page_ids)}] /Count {len(page_ids)} >>".encode()

    result = bytearray(b"%PDF-1.4\n% Synthetic sample document\n")
    offsets = [0]
    for index, obj in enumerate(objects, start=1):
        offsets.append(len(result))
        result.extend(f"{index} 0 obj\n".encode() + obj + b"\nendobj\n")
    xref = len(result)
    result.extend(f"xref\n0 {len(offsets)}\n0000000000 65535 f \n".encode())
    for offset in offsets[1:]:
        result.extend(f"{offset:010d} 00000 n \n".encode())
    result.extend(f"trailer\n<< /Size {len(offsets)} /Root {catalog_id} 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode())
    OUT.write_bytes(result)
    print(OUT)


if __name__ == "__main__":
    build_pdf()
